import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from supabase import create_client

from auth import get_current_user_id
from schemas import IngestUrlRequest, RecipeCreate
from schemas_adapt import AdaptRecipeRequest, PostCookRequest, SaveAdaptationRequest, UnifiedChatRequest
from schemas_pantry import BulkConfirmRequest, PantryItemUpdate, PantryMatchRequest, StaplesSyncRequest
from services.identity import identity, is_non_purchasable, same_identity
from services.inventory import restock, visible_to
from services.quantity import QuantityError, parse_item_input, stock_fields_from_input
from routes_inventory import router as inventory_router
from routes_shopping import router as shopping_router
from services.adapter import adapt_recipe_with_pantry, get_model_id, suggest_dishes_from_pantry
from services.extractor import (
    extract_recipe_from_fallback,
    extract_recipe_from_reel,
    normalize_instagram_url,
)
from services.pantry_parser import parse_grocery_input
from services.recipe_time import reconcile_recipe_times
from services.recommender import rank_recipes_for_tonight
from routes_profile import DEFAULT_CATEGORIES, router as profile_router
from routes_health import router as health_router

load_dotenv(override=True)

logger = logging.getLogger("pantry.api")

_IS_PRODUCTION = (os.environ.get("ENV") or "").strip().lower() == "production"
_MAX_BODY_BYTES = 12_000_000
_PRODUCTION_WEB_ORIGIN = "https://food-pantry-chi.vercel.app"


def _log_missing_production_config() -> None:
    if (os.environ.get("ENV") or "").strip().lower() != "production":
        return
    missing = []
    if not (os.environ.get("SUPABASE_URL") or "").strip():
        missing.append("SUPABASE_URL")
    if not (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY") or "").strip():
        missing.append("SUPABASE_SERVICE_ROLE_KEY")
    if not (os.environ.get("SUPABASE_JWT_SECRET") or "").strip():
        missing.append("SUPABASE_JWT_SECRET")
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip():
        missing.append("GEMINI_API_KEY")
    if missing:
        logger.error("missing_configuration names=%s", ",".join(missing))


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _log_missing_production_config()
    yield


app = FastAPI(
    title="Pantry API",
    version="0.1.0",
    docs_url=None if _IS_PRODUCTION else "/docs",
    redoc_url=None if _IS_PRODUCTION else "/redoc",
    openapi_url=None if _IS_PRODUCTION else "/openapi.json",
    lifespan=_lifespan,
)
app.include_router(health_router)

app.include_router(profile_router, prefix="/api")
app.include_router(shopping_router, prefix="/api")
app.include_router(inventory_router, prefix="/api")


def _resolve_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if existing:
        return str(existing)
    incoming = (request.headers.get("X-Request-Id") or "").strip()
    request_id = incoming[:64] if incoming else str(uuid4())
    request.state.request_id = request_id
    return request_id


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    request_id = _resolve_request_id(request)
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > _MAX_BODY_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request is too large.", "request_id": request_id},
                    headers={"X-Request-Id": request_id},
                )
        except ValueError:
            pass
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    request_id = _resolve_request_id(request)
    if exc.status_code >= 500:
        logger.error("request_id=%s path=%s error=%s", request_id, request.url.path, exc.detail)
    headers = dict(exc.headers or {})
    headers["X-Request-Id"] = request_id
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": request_id},
        headers=headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = _resolve_request_id(request)
    logger.error("request_id=%s path=%s error=%r", request_id, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Something went wrong on our end. Please try again in a moment.",
            "request_id": request_id,
        },
        headers={"X-Request-Id": request_id},
    )


def _cors_origins() -> list[str]:
    """Exact browser origins. Preview deploys are not trusted unless listed."""
    production = (os.environ.get("ENV") or "").strip().lower() == "production"
    raw = (os.environ.get("ALLOWED_ORIGINS") or "").strip()
    configured = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    if not configured and production:
        configured = [_PRODUCTION_WEB_ORIGIN]
    local = [] if production else ["http://localhost:3000", "http://127.0.0.1:3000"]
    return list(dict.fromkeys([*configured, *local]))


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-Id", "Idempotency-Key", "X-User-Id"],
    expose_headers=["X-Request-Id", "Retry-After"],
)


@app.get("/")
def root():
    return {"status": "ok", "app": "Pantry API"}


def get_supabase():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise HTTPException(
            status_code=503,
            detail="Supabase is not configured. Set SUPABASE_URL and SUPABASE_KEY in backend/.env.",
        )
    return create_client(url, key)


def _categories_from_form(raw: Optional[str]) -> list[str]:
    if not raw:
        return DEFAULT_CATEGORIES
    parsed = [part.strip() for part in raw.split(",") if part.strip()]
    return parsed or DEFAULT_CATEGORIES


def _normalize_source_url(url: str) -> str:
    return normalize_instagram_url(url)


def _require_instagram_url(url: str) -> str:
    from services.url_safety import UnsafeURL, canonicalize_instagram_url

    try:
        return canonicalize_instagram_url(url)
    except UnsafeURL as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _reserve_paid_action(user_id: Optional[str], bucket: str) -> None:
    from services.quotas import FeaturesDisabled, QuotaExceeded, QuotaStoreUnavailable, reserve

    try:
        reserve(user_id or "", bucket)
    except QuotaExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": "86400"},
        ) from exc
    except FeaturesDisabled as exc:
        raise HTTPException(status_code=503, detail="Recipe extraction and chat are temporarily paused.") from exc
    except QuotaStoreUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Usage limits are temporarily unavailable, so this action was not started.",
        ) from exc


_IDEMPOTENCY: dict[tuple[str, str], tuple[str, dict]] = {}


def _idempotent_result(user_id: Optional[str], key: Optional[str], fingerprint: str, producer):
    token = (key or "").strip()
    if not token:
        return producer()
    if len(token) > 80 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise HTTPException(status_code=400, detail="Idempotency-Key must be 1-80 letters, numbers, _ or -.")
    cache_key = ((user_id or "anonymous"), token)
    cached = _IDEMPOTENCY.get(cache_key)
    if cached:
        if cached[0] != fingerprint:
            raise HTTPException(status_code=409, detail="This idempotency key was already used for a different import.")
        return cached[1]
    result = producer()
    if isinstance(result, dict):
        _IDEMPOTENCY[cache_key] = (fingerprint, result)
    return result


@app.post("/api/recipes/ingest-url")
def ingest_url(
    body: IngestUrlRequest,
    request: Request,
    user_id: Optional[str] = Depends(get_current_user_id),
    idempotency_key: Optional[str] = Header(default=None),
):
    norm_url = _require_instagram_url(body.url)

    def produce():
        try:
            supabase = get_supabase()
            existing = (
                supabase.table("recipes")
                .select("*")
                .eq("source_url", norm_url)
                .execute()
                .data
                or []
            )
            user_existing = [r for r in existing if visible_to(r, user_id)]
            if user_existing:
                enriched_existing = _enrich_recipe_times(user_existing[0])
                return {
                    "status": "duplicate",
                    "message": "This recipe is already in your collection.",
                    "recipe": enriched_existing,
                    "recipe_id": enriched_existing.get("id"),
                }
        except Exception:
            pass

        from services.quotas import IMPORT_BUCKET

        _reserve_paid_action(user_id, IMPORT_BUCKET)
        categories = body.user_categories or DEFAULT_CATEGORIES
        result = extract_recipe_from_reel(norm_url, categories, body.fallback_caption)
        if isinstance(result, dict) and result.get("status") == "needs_fallback":
            result = {**result, "request_id": _resolve_request_id(request)}
        return result

    return _idempotent_result(user_id, idempotency_key, norm_url, produce)


@app.post("/api/recipes/ingest-fallback")
async def ingest_fallback(
    request: Request,
    caption: Optional[str] = Form(None),
    user_categories: Optional[str] = Form(None),
    images: Optional[list[UploadFile]] = File(None),
    user_id: Optional[str] = Depends(get_current_user_id),
):
    from services.uploads import MAX_IMAGES, UploadRejected, validate_image

    if caption and len(caption) > 20_000:
        raise HTTPException(status_code=422, detail="Caption is too long.")
    uploads = images or []
    if len(uploads) > MAX_IMAGES:
        raise HTTPException(status_code=422, detail="Upload at most 4 images.")
    payloads: list[tuple[bytes, str]] = []
    for image in uploads:
        data = await image.read()
        if not data:
            continue
        try:
            mime = validate_image(data, image.content_type)
        except UploadRejected as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        payloads.append((data, mime))

    from services.quotas import IMPORT_BUCKET

    _reserve_paid_action(user_id, IMPORT_BUCKET)
    result = extract_recipe_from_fallback(caption, payloads, _categories_from_form(user_categories))
    if isinstance(result, dict) and result.get("status") == "needs_fallback":
        result = {**result, "request_id": _resolve_request_id(request)}
    return result


_META_RE = re.compile(r"^<!--pantry_meta:(\{.*?\})-->\n?", re.DOTALL)
_VALID_SOURCE_TYPES = {"ai_suggestion", "instagram", "manual", "sample"}


def _decode_pantry_meta(raw_caption: Optional[str]) -> tuple[Optional[str], dict]:
    if not raw_caption or not isinstance(raw_caption, str):
        return raw_caption, {}
    match = _META_RE.match(raw_caption)
    if not match:
        return raw_caption, {}
    meta: dict = {}
    try:
        parsed = json.loads(match.group(1))
        if isinstance(parsed, dict):
            meta = parsed
    except Exception:
        meta = {}
    cleaned = raw_caption[match.end() :]
    return (cleaned if cleaned != "" else None), meta


def _encode_pantry_meta(
    raw_caption: Optional[str],
    cook: Optional[int],
    total: Optional[int],
    source_type: Optional[str],
) -> Optional[str]:
    cleaned, _ = _decode_pantry_meta(raw_caption)
    meta: dict = {}
    if cook is not None:
        meta["cook"] = int(cook)
    if total is not None:
        meta["total"] = int(total)
    if source_type in _VALID_SOURCE_TYPES:
        meta["source"] = source_type
    if not meta:
        return cleaned
    header = f"<!--pantry_meta:{json.dumps(meta, separators=(',', ':'))}-->"
    return f"{header}\n{cleaned}" if cleaned else header


def _infer_source_type(row: dict, explicit: Optional[str] = None) -> str:
    if explicit in _VALID_SOURCE_TYPES:
        return str(explicit)
    row_source = row.get("source_type")
    if row_source in _VALID_SOURCE_TYPES:
        return str(row_source)
    source_url = str(row.get("source_url") or "").lower()
    if "instagram.com" in source_url or "instagr.am" in source_url:
        return "instagram"
    caption = str(row.get("raw_caption") or "").strip()
    if caption.startswith("AI Suggestion"):
        return "ai_suggestion"
    if row.get("is_sample") or (not source_url and "sample" in str(row.get("title") or "").lower()):
        return "sample"
    return "manual"


def _is_missing_column_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "pgrst204" in text
        or "schema cache" in text
        or "does not exist" in text
        or "could not find" in text
    )


def _enrich_recipe_times(
    row: dict,
    cook_hint: Optional[int] = None,
    total_hint: Optional[int] = None,
    source_hint: Optional[str] = None,
) -> dict:
    clean_caption, meta = _decode_pantry_meta(row.get("raw_caption"))
    enriched = dict(row)
    enriched["raw_caption"] = clean_caption

    resolved_cook = (
        cook_hint
        if cook_hint is not None
        else (row.get("cook_time_minutes") if row.get("cook_time_minutes") is not None else meta.get("cook"))
    )
    resolved_total = (
        total_hint
        if total_hint is not None
        else (row.get("total_time_minutes") if row.get("total_time_minutes") is not None else meta.get("total"))
    )
    resolved_source = _infer_source_type(
        enriched,
        source_hint or row.get("source_type") or meta.get("source"),
    )

    prep, cook, total = reconcile_recipe_times(
        row.get("prep_time_minutes"),
        resolved_cook,
        row.get("steps") or [],
        total_time_minutes=resolved_total,
    )
    enriched["prep_time_minutes"] = prep
    enriched["cook_time_minutes"] = cook
    enriched["total_time_minutes"] = total
    enriched["source_type"] = resolved_source
    return enriched


def _persist_recipe_write(supabase, table_op, payload: dict, raw_caption: Optional[str], cook: Optional[int], total: Optional[int], source_type: str):
    native_payload = dict(payload)
    native_payload["cook_time_minutes"] = cook
    native_payload["total_time_minutes"] = total
    native_payload["source_type"] = source_type
    try:
        return table_op(supabase.table("recipes"), native_payload).execute()
    except Exception as exc:
        if not _is_missing_column_error(exc):
            raise
        fallback_payload = dict(payload)
        fallback_payload.pop("cook_time_minutes", None)
        fallback_payload.pop("total_time_minutes", None)
        fallback_payload.pop("source_type", None)
        fallback_payload["raw_caption"] = _encode_pantry_meta(raw_caption, cook, total, source_type)
        return table_op(supabase.table("recipes"), fallback_payload).execute()


@app.post("/api/recipes")
def create_recipe(body: RecipeCreate, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="A recipe title is required.")

    supabase = get_supabase()
    payload = body.model_dump()
    prep, cook, total = reconcile_recipe_times(
        body.prep_time_minutes,
        body.cook_time_minutes,
        payload.get("steps") or [],
        total_time_minutes=body.total_time_minutes,
    )
    payload["prep_time_minutes"] = prep
    payload["title"] = body.title.strip()
    if payload.get("source_url"):
        payload["source_url"] = _normalize_source_url(payload["source_url"])
    source_type = _infer_source_type(payload, body.source_type)
    raw_caption = payload.get("raw_caption")
    if user_id:
        payload["user_id"] = user_id

    result = _persist_recipe_write(
        supabase,
        lambda tbl, data: tbl.insert(data),
        payload,
        raw_caption,
        cook,
        total,
        source_type,
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=502, detail="Supabase did not return the saved recipe.")
    return _enrich_recipe_times(rows[0], cook_hint=cook, total_hint=total, source_hint=source_type)


@app.get("/api/recipes")
def list_recipes(tag: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    query = supabase.table("recipes").select("*").order("created_at", desc=True)
    if tag:
        query = query.contains("tags", [tag])
    result = query.execute()
    return [_enrich_recipe_times(row) for row in (result.data or []) if visible_to(row, user_id)]


@app.patch("/api/recipes/{recipe_id}")
def update_recipe(recipe_id: str, body: RecipeCreate, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="A recipe title is required.")

    supabase = get_supabase()
    _recipe_or_404(supabase, recipe_id, user_id)
    payload = body.model_dump()
    prep, cook, total = reconcile_recipe_times(
        body.prep_time_minutes,
        body.cook_time_minutes,
        payload.get("steps") or [],
        total_time_minutes=body.total_time_minutes,
    )
    payload["prep_time_minutes"] = prep
    payload["title"] = body.title.strip()
    if payload.get("source_url"):
        payload["source_url"] = _normalize_source_url(payload["source_url"])
    source_type = _infer_source_type(payload, body.source_type)
    raw_caption = payload.get("raw_caption")
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()

    result = _persist_recipe_write(
        supabase,
        lambda tbl, data: tbl.update(data).eq("id", recipe_id),
        payload,
        raw_caption,
        cook,
        total,
        source_type,
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Recipe not found.")
    return _enrich_recipe_times(rows[0], cook_hint=cook, total_hint=total, source_hint=source_type)


@app.get("/api/recipes/{recipe_id}")
def get_recipe(recipe_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    return _recipe_or_404(supabase, recipe_id, user_id)


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    _recipe_or_404(supabase, recipe_id, user_id)
    try:
        supabase.table("recipe_adaptations").delete().eq("parent_recipe_id", recipe_id).execute()
    except Exception:
        pass
    result = supabase.table("recipes").delete().eq("id", recipe_id).execute()
    return {"deleted": recipe_id}


def _recipe_or_404(supabase, recipe_id: str, user_id: Optional[str] = None) -> dict:
    rows = supabase.table("recipes").select("*").eq("id", recipe_id).limit(1).execute().data or []
    if not rows or not visible_to(rows[0], user_id):
        raise HTTPException(status_code=404, detail="Recipe not found.")
    return _enrich_recipe_times(rows[0])


def _load_user_pantry_and_profile(supabase, user_id: Optional[str]) -> tuple[list[dict], dict]:
    all_pantry = supabase.table("pantry_items").select("*").execute().data or []
    pantry = [row for row in all_pantry if visible_to(row, user_id)]
    prof_query = supabase.table("user_profile").select("*")
    if user_id:
        prof_query = prof_query.eq("user_id", user_id)
    profiles = prof_query.limit(1).execute().data or []
    profile = profiles[0] if profiles else {"dietary_rules": [], "allergies": [], "custom_categories": []}
    return pantry, profile


def _log_ai_error(request: Request, exc: Exception) -> None:
    logger.error(
        "request_id=%s path=%s model=%s error_type=%s error=%s",
        _resolve_request_id(request),
        request.url.path,
        get_model_id(),
        type(exc).__name__,
        exc,
    )


@app.post("/api/recipes/{recipe_id}/adapt")
def adapt_saved_recipe(
    recipe_id: str,
    body: AdaptRecipeRequest,
    request: Request,
    user_id: Optional[str] = Depends(get_current_user_id),
):
    if not body.user_message.strip():
        raise HTTPException(status_code=422, detail="Tell the recipe what to change.")
    supabase = get_supabase()
    recipe = _recipe_or_404(supabase, recipe_id, user_id)
    pantry, profile = _load_user_pantry_and_profile(supabase, user_id)
    from services.quotas import AI_BUCKET

    _reserve_paid_action(user_id, AI_BUCKET)
    try:
        current = body.current_adaptation.model_dump() if body.current_adaptation else None
        return adapt_recipe_with_pantry(
            recipe,
            pantry,
            profile,
            body.user_message.strip(),
            body.chat_history,
            current,
        )
    except Exception as exc:
        _log_ai_error(request, exc)
        raise HTTPException(
            status_code=502,
            detail="Could not adapt that recipe right now. Please try again in a moment.",
        ) from exc


@app.post("/api/chat")
def chat_endpoint(
    body: UnifiedChatRequest,
    request: Request,
    user_id: Optional[str] = Depends(get_current_user_id),
):
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Enter a message to start cooking or adapting.")

    supabase = get_supabase()
    pantry, profile = _load_user_pantry_and_profile(supabase, user_id)
    all_recipes = supabase.table("recipes").select("*").order("created_at", desc=True).execute().data or []
    recipes = [_enrich_recipe_times(row) for row in all_recipes if visible_to(row, user_id)]

    resolved_mode = body.mode
    if resolved_mode is None:
        resolved_mode = "adapt_saved" if body.recipe_id else "pantry_cook"

    if resolved_mode == "adapt_saved":
        target_recipe: Optional[dict] = None
        if body.recipe_id:
            target_recipe = _recipe_or_404(supabase, body.recipe_id, user_id)
        elif len(recipes) == 1:
            target_recipe = recipes[0]
        elif len(recipes) > 1:
            lowered = message.lower()
            matched = [r for r in recipes if (r.get("title") or "").strip().lower() in lowered]
            if len(matched) == 1:
                target_recipe = matched[0]
            else:
                raise HTTPException(status_code=422, detail="Choose which saved recipe you want to adapt.")
        else:
            raise HTTPException(
                status_code=422,
                detail="You have no saved recipes yet. Switch to Cook with my pantry or add a recipe first.",
            )

        from services.quotas import AI_BUCKET

        _reserve_paid_action(user_id, AI_BUCKET)
        try:
            current = body.current_adaptation.model_dump() if body.current_adaptation else None
            adaptation = adapt_recipe_with_pantry(
                target_recipe,
                pantry,
                profile,
                message,
                body.chat_history,
                current,
            )
        except Exception as exc:
            _log_ai_error(request, exc)
            raise HTTPException(
                status_code=502,
                detail="Could not adapt that recipe right now. Please try again in a moment.",
            ) from exc

        adapted_steps = adaptation.get("adapted_steps") or []
        prep_t, cook_t, total_t = reconcile_recipe_times(
            adaptation.get("prep_time_minutes") or target_recipe.get("prep_time_minutes"),
            adaptation.get("cook_time_minutes") or target_recipe.get("cook_time_minutes"),
            adapted_steps,
        )
        suggestion_card = {
            "title": adaptation.get("adapted_title") or target_recipe.get("title") or "Adapted Recipe",
            "prep_time_minutes": prep_t,
            "cook_time_minutes": cook_t,
            "total_time_minutes": total_t,
            "servings": adaptation.get("servings") or target_recipe.get("servings") or 2,
            "summary": adaptation.get("impact_summary") or "",
            "matched_pantry_items": list(
                dict.fromkeys(
                    item.get("name", "").strip()
                    for item in pantry
                    if item.get("name") and (item.get("stock_status") or "").lower() != "out"
                )
            ),
            "use_soon_used": list(
                dict.fromkeys(
                    item.get("name", "").strip()
                    for item in pantry
                    if item.get("use_soon")
                    and item.get("name")
                    and (item.get("stock_status") or "").lower() != "out"
                    and not (
                        item.get("tracking_mode") == "exact"
                        and item.get("quantity") not in (None, "")
                        and float(item.get("quantity")) <= 0
                    )
                )
            ),
            "optional_swaps_or_missing": adaptation.get("missing_for_shopping_list") or [],
            "ingredients": adaptation.get("adapted_ingredients") or [],
            "steps": adaptation.get("adapted_steps") or [],
            "tags": target_recipe.get("tags") or [],
            "allergy_warnings": adaptation.get("allergy_warnings") or [],
            "source_type": "saved_recipe",
            "recipe_id": target_recipe.get("id"),
        }
        return {
            "mode": "adapt_saved",
            "source_type": "saved_recipe",
            "recipe_id": target_recipe.get("id"),
            "recipe_title": target_recipe.get("title"),
            "assistant_reply": adaptation.get("impact_summary") or "Updated your saved recipe.",
            "clarifying_question": adaptation.get("clarifying_question"),
            "suggestions": [suggestion_card],
            "adaptation": {**adaptation, "source_type": "saved_recipe"},
            "pantry_count": len(pantry),
        }

    from services.quotas import AI_BUCKET

    _reserve_paid_action(user_id, AI_BUCKET)
    try:
        result = suggest_dishes_from_pantry(
            pantry,
            profile,
            message,
            body.chat_history,
        )
    except Exception as exc:
        _log_ai_error(request, exc)
        raise HTTPException(
            status_code=502,
            detail="Could not generate pantry meal ideas right now. Please try again in a moment.",
        ) from exc

    suggestions = []
    for item in result.get("suggestions") or []:
        suggestions.append({**item, "source_type": "ai_suggestion"})

    return {
        "mode": "pantry_cook",
        "source_type": "ai_suggestion",
        "assistant_reply": result.get("assistant_reply") or "Here are concrete dishes you can cook from your pantry.",
        "clarifying_question": result.get("clarifying_question"),
        "suggestions": suggestions,
        "adaptation": None,
        "pantry_count": len(pantry),
    }


@app.get("/api/recipes/{recipe_id}/adaptations")
def list_adaptations(recipe_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    _recipe_or_404(supabase, recipe_id, user_id)
    result = (
        supabase.table("recipe_adaptations")
        .select("*")
        .eq("parent_recipe_id", recipe_id)
        .order("created_at", desc=True)
        .execute()
    )
    return [row for row in (result.data or []) if visible_to(row, user_id)]


@app.post("/api/recipes/{recipe_id}/adaptations")
def save_adaptation(recipe_id: str, body: SaveAdaptationRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.adapted_title.strip():
        raise HTTPException(status_code=422, detail="An adapted recipe needs a title.")
    supabase = get_supabase()
    _recipe_or_404(supabase, recipe_id, user_id)
    payload = body.model_dump()
    prompt = (body.prompt_context or body.adapted_title).strip()
    row = {
        "parent_recipe_id": recipe_id,
        "adapted_title": body.adapted_title.strip(),
        "prompt_context": prompt,
        "servings": body.servings,
        "prep_time_minutes": body.prep_time_minutes,
        "diff_payload": {key: value for key, value in payload.items() if key != "prompt_context"},
        "adapted_ingredients": payload["adapted_ingredients"],
        "adapted_steps": payload["adapted_steps"],
    }
    if user_id:
        row["user_id"] = user_id
    result = supabase.table("recipe_adaptations").insert(row).execute()
    saved = result.data or []
    if not saved:
        raise HTTPException(status_code=502, detail="The adapted version was not saved.")
    return saved[0]


@app.get("/api/recommendations/tonight")
def tonight_recommendations(tag: Optional[str] = Query("All"), user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    all_recipes = supabase.table("recipes").select("*").order("created_at", desc=True).execute().data or []
    recipes = [_enrich_recipe_times(r) for r in all_recipes if visible_to(r, user_id)]
    all_pantry = supabase.table("pantry_items").select("*").execute().data or []
    pantry = [row for row in all_pantry if visible_to(row, user_id)]
    prof_query = supabase.table("user_profile").select("*")
    if user_id:
        prof_query = prof_query.eq("user_id", user_id)
    profiles = prof_query.limit(1).execute().data or []
    profile = profiles[0] if profiles else {"dietary_rules": [], "allergies": []}
    return {
        "tag": tag or "All",
        "pantry_count": len(pantry),
        "buckets": rank_recipes_for_tonight(recipes, pantry, tag, profile),
    }


def _clean_name(value: str) -> str:
    return " ".join(value.strip().split())


def _request_user(user_id: Optional[str]) -> Optional[str]:
    text = (user_id or "").strip()
    return text or None


def _pantry_row(item, user_id: Optional[str] = None) -> dict:
    expiry = (item.expiry_date or "").strip() or None
    payload = item.model_dump()
    clean_name = _clean_name(item.name)
    has_pack = payload.get("package_count") not in (None, "") and payload.get("package_size") not in (None, "")
    try:
        if has_pack:
            fields = stock_fields_from_input(payload)
        else:
            parsed = parse_item_input(
                clean_name,
                quantity=payload.get("quantity"),
                unit=payload.get("unit"),
                quantity_label=payload.get("quantity_label"),
                tracking_mode=payload.get("tracking_mode"),
                stock_status=payload.get("stock_status"),
            )
            clean_name = parsed.pop("name")
            if payload.get("low_stock_threshold") not in (None, ""):
                fields = stock_fields_from_input({**payload, **parsed})
            else:
                fields = parsed
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = {
        "name": clean_name,
        "storage": item.storage,
        "brand_variant": (item.brand_variant or "").strip() or None,
        "is_staple": item.is_staple,
        "use_soon": item.use_soon,
        "expiry_date": expiry,
        "package_count": payload.get("package_count"),
        "package_size": payload.get("package_size"),
        "package_unit": payload.get("package_unit"),
        "low_stock_threshold": payload.get("low_stock_threshold"),
        "low_stock_unit": payload.get("low_stock_unit"),
        **fields,
    }
    if user_id:
        row["user_id"] = user_id
    return row


@app.post("/api/pantry/parse")
async def parse_pantry(
    request: Request,
    text_input: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
    user_id: Optional[str] = Depends(get_current_user_id),
):
    from services.uploads import UploadRejected, validate_image

    if text_input and len(text_input) > 20_000:
        raise HTTPException(status_code=422, detail="Grocery list is too long.")
    image_bytes = None
    mime = None
    if image is not None:
        image_bytes = await image.read()
        if image_bytes:
            try:
                mime = validate_image(image_bytes, image.content_type)
            except UploadRejected as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
    from services.quotas import AI_BUCKET

    _reserve_paid_action(user_id, AI_BUCKET)
    try:
        return parse_grocery_input(text_input, image_bytes, mime)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        _log_ai_error(request, exc)
        raise HTTPException(
            status_code=502,
            detail="Could not read that photo or list. Try a clearer picture or paste the items.",
        ) from exc


@app.post("/api/pantry/confirm")
def confirm_groceries(body: BulkConfirmRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    rows = [item for item in body.items if _clean_name(item.name)]
    if not rows:
        raise HTTPException(status_code=422, detail="Add at least one item.")

    supabase = get_supabase()
    if body.destination == "pantry":
        from routes_shopping import _pick_pantry_target

        existing_rows = [
            r for r in (supabase.table("pantry_items").select("*").execute().data or []) if visible_to(r, user_id)
        ]
        saved_items = []
        for item in rows:
            incoming = _pantry_row(item, user_id)
            target = _pick_pantry_target(
                existing_rows,
                item_name=incoming["name"],
                storage=incoming["storage"],
                brand=incoming.get("brand_variant"),
                expiry_date=incoming.get("expiry_date"),
                incoming_mode=incoming["tracking_mode"],
                incoming_unit=incoming.get("unit"),
            )
            action, merged = restock(
                target,
                incoming,
                user_id=user_id,
                allow_batch_merge=not bool(incoming.get("brand_variant")),
            )
            if not user_id:
                merged.pop("user_id", None)
            if action == "add" and target and target.get("id"):
                upd = (
                    supabase.table("pantry_items")
                    .update(
                        {
                            "quantity": merged.get("quantity"),
                            "unit": merged.get("unit"),
                            "tracking_mode": merged.get("tracking_mode"),
                            "stock_status": merged.get("stock_status"),
                            "quantity_label": merged.get("quantity_label"),
                            "use_soon": bool(target.get("use_soon")) or incoming["use_soon"],
                            "is_staple": bool(target.get("is_staple")) or incoming["is_staple"],
                        }
                    )
                    .eq("id", target["id"])
                    .execute()
                    .data
                    or []
                )
                target.update(upd[0] if upd else merged)
                saved_items.append(dict(target))
            elif action == "keep" and target:
                saved_items.append(dict(target))
            else:
                ins = supabase.table("pantry_items").insert(merged).execute().data or []
                if ins:
                    existing_rows.append(ins[0])
                    saved_items.append(ins[0])
        return {"destination": body.destination, "items": saved_items}
    else:
        payload = []
        for item in rows:
            if is_non_purchasable(item.name):
                continue
            stock = _pantry_row(item, user_id)
            is_exact = stock.get("tracking_mode") == "exact"
            payload.append(
                {
                    "name": stock["name"],
                    "quantity_label": stock.get("quantity_label"),
                    "tracking_mode": stock.get("tracking_mode"),
                    "quantity": stock.get("quantity") if is_exact else None,
                    "unit": stock.get("unit") if is_exact else None,
                    "purchase_quantity": stock.get("quantity") if is_exact else None,
                    "purchase_unit": stock.get("unit") if is_exact else None,
                    "stock_status": stock.get("stock_status"),
                    "storage": stock.get("storage"),
                    "brand_variant": stock.get("brand_variant"),
                    **({"user_id": user_id} if user_id else {}),
                }
            )
        if not payload:
            return {"destination": body.destination, "items": []}
        result = supabase.table("shopping_list").insert(payload).execute()
    return {"destination": body.destination, "items": result.data or []}


@app.get("/api/pantry")
def list_pantry(
    storage: Optional[str] = Query(None),
    use_soon: Optional[bool] = Query(None),
    user_id: Optional[str] = Depends(get_current_user_id),
):
    if storage and storage not in {"fridge", "freezer", "pantry"}:
        raise HTTPException(status_code=422, detail="Storage must be fridge, freezer, or pantry.")
    supabase = get_supabase()
    query = supabase.table("pantry_items").select("*").order("name")
    if storage:
        query = query.eq("storage", storage)
    if use_soon is not None:
        query = query.eq("use_soon", use_soon)
    result = query.execute()
    return [row for row in (result.data or []) if visible_to(row, user_id)]


@app.post("/api/pantry/match")
def match_pantry_ingredients(body: PantryMatchRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    names = [name.strip() for name in body.names if name and name.strip()]
    if not names:
        return []
    supabase = get_supabase()
    rows = supabase.table("pantry_items").select("*").execute().data or []
    return [
        row
        for row in rows
        if visible_to(row, user_id) and any(same_identity(row.get("name") or "", name) for name in names)
    ]


@app.post("/api/pantry/staples/sync")
def sync_staples(body: StaplesSyncRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    wanted = []
    seen = set()
    for name in body.names:
        clean = _clean_name(name)
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        wanted.append(clean)

    supabase = get_supabase()
    all_existing = supabase.table("pantry_items").select("*").execute().data or []
    existing = [row for row in all_existing if visible_to(row, user_id)]
    by_name = {}
    for row in existing:
        by_name.setdefault(row["name"].strip().lower(), row)

    saved = []
    for name in wanted:
        current = by_name.get(name.lower())
        if current:
            if not current.get("is_staple"):
                updated = (
                    supabase.table("pantry_items")
                    .update({"is_staple": True, "updated_at": datetime.now(timezone.utc).isoformat()})
                    .eq("id", current["id"])
                    .execute()
                )
                saved.extend(updated.data or [])
            else:
                saved.append(current)
            continue
        new_row = {
            "name": name,
            "quantity_label": "enough",
            "storage": "pantry",
            "is_staple": True,
            "use_soon": False,
        }
        if user_id:
            new_row["user_id"] = user_id
        created = (
            supabase.table("pantry_items")
            .insert(new_row)
            .execute()
        )
        saved.extend(created.data or [])

    for row in existing:
        if row.get("is_staple") and row["name"].strip().lower() not in seen:
            updated = (
                supabase.table("pantry_items")
                .update({"is_staple": False, "updated_at": datetime.now(timezone.utc).isoformat()})
                .eq("id", row["id"])
                .execute()
            )
            saved.extend(updated.data or [])

    return {"items": saved}


@app.patch("/api/pantry/{item_id}")
def update_pantry_item(item_id: str, body: PantryItemUpdate, user_id: Optional[str] = Depends(get_current_user_id)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="No pantry changes were sent.")
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"] or "")
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="An item needs a name.")
    if "expiry_date" in changes and not (changes["expiry_date"] or "").strip():
        changes["expiry_date"] = None
    quantity_keys = {"quantity_label", "tracking_mode", "quantity", "unit", "stock_status", "package_count", "package_size", "package_unit"}
    if quantity_keys.intersection(changes):
        try:
            changes.update(stock_fields_from_input(changes))
        except QuantityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()

    supabase = get_supabase()
    current = supabase.table("pantry_items").select("*").eq("id", item_id).execute().data or []
    if not current or not visible_to(current[0], user_id):
        raise HTTPException(status_code=404, detail="Pantry item not found.")
    result = supabase.table("pantry_items").update(changes).eq("id", item_id).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Pantry item not found.")
    return rows[0]


@app.delete("/api/pantry/{item_id}")
def delete_pantry_item(item_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    current = supabase.table("pantry_items").select("*").eq("id", item_id).execute().data or []
    if not current or not visible_to(current[0], user_id):
        raise HTTPException(status_code=404, detail="Pantry item not found.")
    result = supabase.table("pantry_items").delete().eq("id", item_id).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Pantry item not found.")
    return {"deleted": rows[0]["id"]}


@app.post("/api/pantry/post-cook-update")
def post_cook_update(body: PostCookRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.updates:
        raise HTTPException(status_code=422, detail="Choose what happened to at least one ingredient.")
    supabase = get_supabase()
    updated = []
    removed = []
    missing = []
    for change in body.updates:
        current_rows = supabase.table("pantry_items").select("*").eq("id", change.pantry_item_id).execute().data or []
        if not current_rows or not visible_to(current_rows[0], user_id):
            missing.append(change.pantry_item_id)
            continue
        row = current_rows[0]
        if change.new_status == "out":
            result = supabase.table("pantry_items").delete().eq("id", change.pantry_item_id).execute()
            rows = result.data or []
            if rows:
                removed.append(rows[0]["id"])
            else:
                missing.append(change.pantry_item_id)
            continue
        result = (
            supabase.table("pantry_items")
            .update(
                {
                    "stock_status": change.new_status,
                    "quantity_label": change.new_status,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            .eq("id", change.pantry_item_id)
            .execute()
        )
        rows = result.data or []
        if rows:
            updated.append(rows[0])
        else:
            missing.append(change.pantry_item_id)
    return {"updated": updated, "removed": removed, "missing": missing}
