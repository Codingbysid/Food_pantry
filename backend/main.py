import os
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from supabase import create_client

from auth import get_current_user_id
from schemas import IngestUrlRequest, RecipeCreate
from schemas_adapt import AdaptRecipeRequest, PostCookRequest, SaveAdaptationRequest
from schemas_pantry import BulkConfirmRequest, PantryItemUpdate, PantryMatchRequest, StaplesSyncRequest
from services.identity import same_identity
from services.inventory import visible_to
from services.quantity import QuantityError, stock_fields_from_input
from routes_inventory import router as inventory_router
from routes_shopping import router as shopping_router
from services.adapter import adapt_recipe_with_pantry
from services.extractor import extract_recipe_from_fallback, extract_recipe_from_reel
from services.pantry_parser import parse_grocery_input
from services.recommender import rank_recipes_for_tonight
from routes_profile import router as profile_router
from routes_health import router as health_router

load_dotenv(override=True)

DEFAULT_CATEGORIES = ["High protein", "Quick dinners", "Indian", "Want to try"]

app = FastAPI(title="Pantry API", version="0.1.0")
app.include_router(health_router)

app.include_router(profile_router, prefix="/api")
app.include_router(shopping_router, prefix="/api")
app.include_router(inventory_router, prefix="/api")

def _cors_origins() -> list[str]:
    defaults = ["http://localhost:3000", "http://127.0.0.1:3000"]
    raw = (os.environ.get("ALLOWED_ORIGINS") or "").strip()
    if not raw:
        return defaults
    extras = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return list(dict.fromkeys([*defaults, *extras]))


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
    cleaned = (url or "").strip().rstrip("/")
    if "?" in cleaned:
        cleaned = cleaned.split("?")[0].rstrip("/")
    return cleaned


@app.post("/api/recipes/ingest-url")
def ingest_url(body: IngestUrlRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    raw_url = body.url.strip()
    norm_url = _normalize_source_url(raw_url)
    supabase = get_supabase()
    try:
        existing = (
            supabase.table("recipes")
            .select("*")
            .or_(f"source_url.eq.{raw_url},source_url.eq.{norm_url}")
            .execute()
            .data
            or []
        )
        user_existing = [r for r in existing if visible_to(r, user_id)]
        if user_existing:
            return {
                "status": "duplicate",
                "message": "This recipe is already in your collection.",
                "recipe": user_existing[0],
                "recipe_id": user_existing[0].get("id"),
            }
    except Exception:
        pass

    categories = body.user_categories or DEFAULT_CATEGORIES
    return extract_recipe_from_reel(raw_url, categories, body.fallback_caption)


@app.post("/api/recipes/ingest-fallback")
async def ingest_fallback(
    caption: Optional[str] = Form(None),
    user_categories: Optional[str] = Form(None),
    images: Optional[list[UploadFile]] = File(None),
):
    payloads: list[tuple[bytes, str]] = []
    for image in images or []:
        data = await image.read()
        if not data:
            continue
        payloads.append((data, image.content_type or "image/jpeg"))

    return extract_recipe_from_fallback(caption, payloads, _categories_from_form(user_categories))


@app.post("/api/recipes")
def create_recipe(body: RecipeCreate, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="A recipe title is required.")

    supabase = get_supabase()
    payload = body.model_dump()
    payload["title"] = body.title.strip()
    if user_id:
        payload["user_id"] = user_id
    result = supabase.table("recipes").insert(payload).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=502, detail="Supabase did not return the saved recipe.")
    return rows[0]


@app.get("/api/recipes")
def list_recipes(tag: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = get_supabase()
    query = supabase.table("recipes").select("*").order("created_at", desc=True)
    if tag:
        query = query.contains("tags", [tag])
    result = query.execute()
    return [row for row in (result.data or []) if visible_to(row, user_id)]


@app.patch("/api/recipes/{recipe_id}")
def update_recipe(recipe_id: str, body: RecipeCreate, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="A recipe title is required.")

    supabase = get_supabase()
    _recipe_or_404(supabase, recipe_id, user_id)
    payload = body.model_dump()
    payload["title"] = body.title.strip()
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = supabase.table("recipes").update(payload).eq("id", recipe_id).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Recipe not found.")
    return rows[0]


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
    return rows[0]


@app.post("/api/recipes/{recipe_id}/adapt")
def adapt_saved_recipe(recipe_id: str, body: AdaptRecipeRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    if not body.user_message.strip():
        raise HTTPException(status_code=422, detail="Tell the recipe what to change.")
    supabase = get_supabase()
    recipe = _recipe_or_404(supabase, recipe_id, user_id)
    all_pantry = supabase.table("pantry_items").select("*").execute().data or []
    pantry = [row for row in all_pantry if visible_to(row, user_id)]
    prof_query = supabase.table("user_profile").select("*")
    if user_id:
        prof_query = prof_query.eq("user_id", user_id)
    profiles = prof_query.limit(1).execute().data or []
    profile = profiles[0] if profiles else {"dietary_rules": [], "allergies": [], "custom_categories": []}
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
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=502,
            detail=f"Could not adapt that recipe: {str(exc)}",
        ) from exc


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
    recipes = [r for r in all_recipes if visible_to(r, user_id)]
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
    try:
        fields = stock_fields_from_input(payload)
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = {
        "name": _clean_name(item.name),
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
    text_input: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
):
    image_bytes = None
    mime = None
    if image is not None:
        image_bytes = await image.read()
        mime = image.content_type or "image/jpeg"
        if not image_bytes:
            image_bytes = None
            mime = None
    try:
        return parse_grocery_input(text_input, image_bytes, mime)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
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
        payload = [_pantry_row(item, user_id) for item in rows]
        result = supabase.table("pantry_items").insert(payload).execute()
    else:
        payload = []
        for item in rows:
            stock = _pantry_row(item, user_id)
            payload.append(
                {
                    "name": stock["name"],
                    "quantity_label": stock.get("quantity_label"),
                    "tracking_mode": stock.get("tracking_mode"),
                    "quantity": stock.get("quantity"),
                    "unit": stock.get("unit"),
                    "stock_status": stock.get("stock_status"),
                    **({"user_id": user_id} if user_id else {}),
                }
            )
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
