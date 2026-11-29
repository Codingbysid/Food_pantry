import html
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
import urllib.error
import urllib.request

import yt_dlp
from google import genai
from google.genai import types

from schemas import ExtractedRecipe
from services.adapter import clean_json_text
from services.cookies_loader import RUNTIME_COOKIE_PATH, get_ytdlp_cookiefile

logger = logging.getLogger(__name__)

MODEL_ID = "gemini-3.8-flash"
DEFAULT_APIFY_ACTOR = "apify/instagram-scraper"
APIFY_TIMEOUT_SECONDS = 20

DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_TRACKING_QUERY_PREFIXES = ("utm_", "igsh", "fbclid", "igshid")

SYSTEM_PROMPT = """
You are a precise culinary data extractor. Extract the recipe from the provided Instagram Reel video, audio, caption, or screenshots.
STRICT RULES:
1. Never invent an ingredient or a cooking step that is not in the video, audio, or caption.
2. Copy a quantity, temperature, time, or serving count exactly when the creator states it.
3. When servings, total time, or a quantity is missing or only vague (splash, pinch, handful, to taste), write a practical kitchen estimate into that field. Do not leave it null. Add one `missing_fields` note per estimate, starting with "Estimated:", naming the value and that the Reel did not state it.
4. Leave a field null and list it in `missing_fields` only when a guess would change the dish, such as an unstated oven temperature.
5. Set `extraction_status` to "needs_review" if `missing_fields` is non-empty, otherwise "complete".
6. Classify every ingredient's `role`: "core" (essential to the dish), "flexible" (can be swapped), or "garnish" (optional finish).
7. Map `tags` to the user's preferred categories when applicable.
8. Set `prep_time_minutes` (active prep) and `cook_time_minutes` (cooking/simmering/baking) separately, plus `total_time_minutes = prep_time_minutes + cook_time_minutes`. Always populate `timing_minutes` on steps that mention cooking durations.
"""


def normalize_instagram_url(url: str) -> str:
    """Normalize Instagram Reel/Post URL variants and strip tracking parameters."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host_bare = host[4:]
    elif host.startswith("m."):
        host_bare = host[2:]
    else:
        host_bare = host

    if host_bare in {"instagram.com", "instagr.am"}:
        segments = [seg for seg in (parsed.path or "").split("/") if seg]
        # Handle /share/reel/<id>, /share/p/<id>, /reel/<id>, /reels/<id>, /p/<id>, /<user>/reel/<id>
        if len(segments) >= 3 and segments[0].lower() == "share" and segments[1].lower() in {"reel", "reels", "p"}:
            kind = "p" if segments[1].lower() == "p" else "reel"
            shortcode = segments[2]
            return f"https://www.instagram.com/{kind}/{shortcode}/"
        if len(segments) >= 2 and segments[0].lower() in {"reel", "reels", "p"}:
            kind = "p" if segments[0].lower() == "p" else "reel"
            shortcode = segments[1]
            return f"https://www.instagram.com/{kind}/{shortcode}/"
        if len(segments) >= 3 and segments[1].lower() in {"reel", "reels", "p"}:
            kind = "p" if segments[1].lower() == "p" else "reel"
            shortcode = segments[2]
            return f"https://www.instagram.com/{kind}/{shortcode}/"
        clean_path = "/" + "/".join(segments) + ("/" if segments else "")
        return f"https://www.instagram.com{clean_path}"

    # Non-Instagram URL: strip tracking params and fragment.
    kept_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not any(k.lower().startswith(pref) for pref in _TRACKING_QUERY_PREFIXES)
    ]
    rebuilt = urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path.rstrip("/") or parsed.path,
            parsed.params,
            urlencode(kept_query),
            "",
        )
    )
    return rebuilt


_cached_client: genai.Client | None = None
_cached_api_key: str | None = None


def get_model_id() -> str:
    return (os.getenv("GEMINI_MODEL") or MODEL_ID).strip() or MODEL_ID


def get_client() -> genai.Client:
    """Official google-genai client cached so httpx transport stays open across calls."""
    global _cached_client, _cached_api_key
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip() or None
    if _cached_client is None or api_key != _cached_api_key:
        _cached_client = genai.Client(api_key=api_key) if api_key else genai.Client()
        _cached_api_key = api_key
    return _cached_client


def _state_name(uploaded_file) -> str:
    state = getattr(uploaded_file, "state", None)
    if state is None:
        return ""
    name = getattr(state, "name", None)
    return name if isinstance(name, str) else str(state)


def _secret_values() -> list[str]:
    return [
        value
        for value in (
            RUNTIME_COOKIE_PATH,
            os.getenv("YT_DLP_COOKIES_B64", ""),
            os.getenv("APIFY_API_TOKEN", ""),
        )
        if value
    ]


def _client_error(exc: Exception) -> str:
    text = str(exc)
    for secret in _secret_values():
        text = text.replace(secret, "[redacted]")
    return text[:500]


def apify_actor_id() -> str:
    raw = (os.getenv("APIFY_IG_ACTOR_ID") or DEFAULT_APIFY_ACTOR).strip() or DEFAULT_APIFY_ACTOR
    return raw.replace("/", "~")


class ApifyExtractError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


def _classify_fallback(exc: Exception) -> tuple[str, str]:
    lower = _client_error(exc).lower()
    if any(tok in lower for tok in ("login required", "sign in", "cookies", "not available", "private")):
        return (
            "instagram_login_wall",
            "Instagram asked for a login on this Reel. Paste the caption, upload a screenshot, or write the recipe manually below.",
        )
    if any(tok in lower for tok in ("429", "rate", "too many requests", "blocked")):
        return (
            "instagram_rate_limited",
            "Instagram temporarily rate-limited automated downloads. Paste the Reel caption or upload screenshots below.",
        )
    if "timeout" in lower or "timed out" in lower:
        return (
            "download_timeout",
            "Fetching the Reel video timed out. Paste the caption or upload screenshots to extract immediately.",
        )
    return (
        "video_unavailable",
        "Could not auto-extract that Reel video. Paste the caption, upload screenshots, or enter the recipe manually.",
    )


def _base_ydl_opts() -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 10,
        "retries": 1,
        "http_headers": {
            "User-Agent": DESKTOP_USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    cookiefile = get_ytdlp_cookiefile()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    return opts


def download_instagram_reel(url: str, temp_dir: str) -> tuple[str | None, str, str | None]:
    """Layer A: Download Reel video and extract caption + uploader handle via yt-dlp."""
    out_path = os.path.join(temp_dir, "reel.%(ext)s")
    ydl_opts = {
        **_base_ydl_opts(),
        "format": "mp4/best[ext=mp4]/best",
        "outtmpl": out_path,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        video_file = ydl.prepare_filename(info)
        caption = info.get("description") or ""
        creator = info.get("uploader") or info.get("channel")
        return video_file, caption, creator


def extract_instagram_metadata(url: str) -> tuple[str, str | None]:
    """Layer B1: Metadata-only yt-dlp extraction (download=False) when video download fails."""
    ydl_opts = {
        **_base_ydl_opts(),
        "skip_download": True,
        "extract_flat": False,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        caption = (info or {}).get("description") or (info or {}).get("title") or ""
        creator = (info or {}).get("uploader") or (info or {}).get("channel")
        return caption.strip(), creator


def _extract_meta_tag(page_html: str, prop: str) -> str:
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{re.escape(prop)}["\']',
    ]
    for pat in patterns:
        match = re.search(pat, page_html, flags=re.I)
        if match:
            return html.unescape(match.group(1)).strip()
    return ""


def fetch_instagram_og_metadata(url: str) -> tuple[str, str | None]:
    """Layer B2: Lightweight HTTP fetch of OpenGraph og:description / og:title."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": DESKTOP_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=6) as resp:
        raw_html = resp.read(262_144).decode("utf-8", errors="ignore")

    og_desc = _extract_meta_tag(raw_html, "og:description")
    og_title = _extract_meta_tag(raw_html, "og:title")

    creator = None
    handle_match = re.search(r"@([A-Za-z0-9._]+)", f"{og_title} {og_desc}")
    if handle_match:
        creator = handle_match.group(1)
    else:
        user_match = re.match(r"^([A-Za-z0-9._]+)\s+on\s+Instagram", og_title, flags=re.I)
        if user_match:
            creator = user_match.group(1)

    # Extract quoted caption inside og:description/og_title if Instagram wrapped it in quotes
    caption = og_desc or og_title
    quoted = re.search(r':\s*["“](.+?)["”]\s*$', caption, flags=re.S)
    if quoted:
        caption = quoted.group(1).strip()

    # Reject generic login/marketing boilerplate without actual caption content
    lower_cap = caption.lower()
    if "create an account or log in to instagram" in lower_cap or lower_cap.strip() in {"instagram", ""}:
        return "", creator
    return caption.strip(), creator


def _is_usable_caption(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 25:
        return False
    lowered = cleaned.lower()
    if "create an account or log in to instagram" in lowered:
        return False
    return True


def _apify_item_fields(item: dict) -> dict:
    caption = str(item.get("caption") or item.get("text") or "").strip()
    video_url = str(item.get("videoUrl") or item.get("video_url") or "").strip() or None
    display_url = str(item.get("displayUrl") or item.get("display_url") or "").strip() or None
    creator = item.get("ownerUsername") or item.get("ownerFullName") or item.get("owner")
    if isinstance(creator, dict):
        creator = creator.get("username") or creator.get("fullName")
    creator = str(creator).strip() if creator else None
    return {"caption": caption, "video_url": video_url, "display_url": display_url, "creator": creator}


def fetch_apify_reel(url: str) -> dict:
    """Layer 1: ask Apify for a caption and video URL. Raises ApifyExtractError on failure."""
    token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not token:
        raise ApifyExtractError("unconfigured")
    actor = apify_actor_id()
    endpoint = f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items?timeout={APIFY_TIMEOUT_SECONDS}"
    payload = json.dumps({"directUrls": [url], "resultsLimit": 1}).encode()
    request = urllib.request.Request(
        endpoint,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=APIFY_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise ApifyExtractError(str(exc.code)) from exc
    except TimeoutError as exc:
        raise ApifyExtractError("timeout") from exc
    except Exception as exc:
        lowered = type(exc).__name__.lower()
        if "timeout" in lowered or "timed out" in str(exc).lower():
            raise ApifyExtractError("timeout") from exc
        raise ApifyExtractError("error") from exc

    try:
        parsed = json.loads(raw) if raw else []
    except json.JSONDecodeError as exc:
        raise ApifyExtractError("invalid") from exc
    if isinstance(parsed, dict):
        parsed = parsed.get("items") or parsed.get("data") or []
    if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
        raise ApifyExtractError("empty")
    fields = _apify_item_fields(parsed[0])
    if not fields["video_url"] and not fields["caption"]:
        raise ApifyExtractError("empty")
    return fields


def _download_remote_video(video_url: str, dest: str) -> None:
    request = urllib.request.Request(video_url, headers={"User-Agent": DESKTOP_USER_AGENT})
    with urllib.request.urlopen(request, timeout=APIFY_TIMEOUT_SECONDS) as response:
        data = response.read(80_000_000)
    if len(data) < 1000:
        raise RuntimeError("downloaded video was empty")
    with open(dest, "wb") as handle:
        handle.write(data)


def _extract_from_local_video(video_path: str, caption: str, creator: str | None, user_categories: list[str]) -> dict:
    client = get_client()
    uploaded_file = None
    try:
        uploaded_file = client.files.upload(file=video_path)
        deadline = time.time() + 180
        state = _state_name(uploaded_file)
        while state in {"PROCESSING", "STATE_UNSPECIFIED"}:
            if time.time() > deadline:
                raise TimeoutError("Gemini file processing timed out")
            time.sleep(2)
            uploaded_file = client.files.get(name=uploaded_file.name)
            state = _state_name(uploaded_file)
        if state and state != "ACTIVE":
            raise RuntimeError(f"Gemini could not process the uploaded video (state={state})")
        prompt = f"""
            User categories: {', '.join(user_categories)}
            Creator handle: {creator or 'Unknown'}
            Caption: {caption or 'No caption provided.'}
            Extract the structured recipe from the video, audio, and caption.
            """
        model_id = get_model_id()
        response = client.models.generate_content(
            model=model_id,
            contents=[uploaded_file, prompt],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=ExtractedRecipe,
                temperature=0.1,
            ),
        )
        if not response.text:
            raise RuntimeError("Gemini returned an empty extraction")
        data = ExtractedRecipe.model_validate_json(clean_json_text(response.text))
        if creator and not data.creator_handle:
            data.creator_handle = creator
        return {"status": "ok", "recipe": data.model_dump(), "raw_caption": caption}
    finally:
        if uploaded_file is not None:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


def _recipe_from_caption(caption: str, creator: str | None, user_categories: list[str]) -> dict:
    prompt = f"""
                User categories: {', '.join(user_categories)}
                Creator handle: {creator or 'Unknown'}
                Caption: {caption}
                Extract the structured recipe from this Reel caption/metadata.
                Copy stated amounts exactly. If servings, total time, or a quantity is missing or only vague, fill a practical estimate and add an "Estimated:" note to missing_fields.
                """
    data = _generate_recipe([prompt])
    if creator and not data.creator_handle:
        data.creator_handle = creator
    return {"status": "ok", "recipe": data.model_dump(), "raw_caption": caption}


def _generate_recipe(contents: list) -> ExtractedRecipe:
    client = get_client()
    model_id = get_model_id()
    response = client.models.generate_content(
        model=model_id,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=ExtractedRecipe,
            temperature=0.1,
        ),
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty extraction")
    return ExtractedRecipe.model_validate_json(clean_json_text(response.text))


def _try_apify_recipe(
    norm_url: str,
    temp_dir: str,
    user_categories: list[str],
    fallback_caption: str | None,
) -> dict | None:
    if not os.getenv("APIFY_API_TOKEN", "").strip():
        return None
    request_id = uuid.uuid4().hex[:12]
    try:
        apify = fetch_apify_reel(norm_url)
        apify_caption = (fallback_caption or apify.get("caption") or "").strip()
        apify_creator = apify.get("creator")
        video_url = apify.get("video_url")
        if video_url:
            video_path = os.path.join(temp_dir, "apify-reel.mp4")
            try:
                _download_remote_video(video_url, video_path)
            except Exception:
                video_path = ""
            if video_path:
                return _extract_from_local_video(video_path, apify_caption, apify_creator, user_categories)
        if _is_usable_caption(apify_caption):
            return _recipe_from_caption(apify_caption, apify_creator, user_categories)
        raise ApifyExtractError("empty")
    except Exception as exc:
        status = getattr(exc, "status", None) or "error"
        logger.warning("apify_extract_failed request_id=%s status=%s", request_id, status)
        return None


def extract_recipe_from_reel(
    url: str,
    user_categories: list[str],
    fallback_caption: str | None = None,
) -> dict:
    norm_url = normalize_instagram_url(url)
    temp_dir = tempfile.mkdtemp()
    primary_error: Exception | None = None

    try:
        # Layer 1: yt-dlp video download, then Gemini.
        try:
            video_path, caption, creator = download_instagram_reel(norm_url, temp_dir)
            if not video_path or not os.path.exists(video_path):
                raise RuntimeError("yt-dlp did not produce a video file")
            combined_caption = fallback_caption or caption
            return _extract_from_local_video(video_path, combined_caption or "", creator, user_categories)
        except Exception as video_exc:
            primary_error = video_exc
            logger.warning(
                "Reel video extraction failed for url=%s: %s",
                norm_url,
                _client_error(video_exc),
            )

        # Layer B: Metadata-only yt-dlp or OpenGraph caption extraction -> Gemini
        meta_caption = (fallback_caption or "").strip()
        meta_creator: str | None = None

        if not _is_usable_caption(meta_caption):
            try:
                ytdlp_cap, ytdlp_creator = extract_instagram_metadata(norm_url)
                if _is_usable_caption(ytdlp_cap):
                    meta_caption = ytdlp_cap
                    meta_creator = ytdlp_creator
            except Exception as meta_exc:
                logger.warning(
                    "Metadata-only yt-dlp extraction failed for url=%s: %s",
                    norm_url,
                    _client_error(meta_exc),
                )

        ytdlp_caption_failed = False
        if _is_usable_caption(meta_caption):
            try:
                return _recipe_from_caption(meta_caption, meta_creator, user_categories)
            except Exception as cap_exc:
                ytdlp_caption_failed = True
                logger.warning(
                    "Gemini caption fallback failed for url=%s: %s",
                    norm_url,
                    _client_error(cap_exc),
                )

        apify_result = _try_apify_recipe(norm_url, temp_dir, user_categories, fallback_caption)
        if apify_result:
            return apify_result

        if not _is_usable_caption(meta_caption):
            try:
                og_cap, og_creator = fetch_instagram_og_metadata(norm_url)
                if _is_usable_caption(og_cap):
                    meta_caption = og_cap
                    meta_creator = meta_creator or og_creator
            except Exception as og_exc:
                logger.warning(
                    "OpenGraph metadata fetch failed for url=%s: %s",
                    norm_url,
                    _client_error(og_exc),
                )

        if _is_usable_caption(meta_caption) and not ytdlp_caption_failed:
            try:
                return _recipe_from_caption(meta_caption, meta_creator, user_categories)
            except Exception as cap_exc:
                logger.warning(
                    "Gemini caption fallback failed for url=%s: %s",
                    norm_url,
                    _client_error(cap_exc),
                )

        # Layer C: Both video and metadata failed -> return actionable fallback
        assert primary_error is not None
        reason_code, user_message = _classify_fallback(primary_error)
        return {
            "status": "needs_fallback",
            "needs_fallback": True,
            "fallback_reason": reason_code,
            "error": _client_error(primary_error),
            "message": user_message,
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def extract_recipe_from_fallback(
    caption: str | None,
    images: list[tuple[bytes, str]],
    user_categories: list[str],
) -> dict:
    """Parse a pasted caption and/or screenshots when the Reel download fails."""
    text = (caption or "").strip()
    if not text and not images:
        return {
            "status": "needs_fallback",
            "needs_fallback": True,
            "fallback_reason": "empty_input",
            "error": "No caption or screenshots were provided.",
            "message": "Paste the caption or upload at least one screenshot.",
        }

    try:
        parts: list = []
        for data, mime in images:
            if not data:
                continue
            parts.append(types.Part.from_bytes(data=data, mime_type=mime or "image/jpeg"))

        prompt = f"""
        User categories: {', '.join(user_categories)}
        Caption: {text or 'No caption provided.'}
        Extract the structured recipe from the caption and any screenshots.
        Copy stated amounts exactly. If servings, total time, or a quantity is missing or only vague (splash, pinch, to taste), fill a practical estimate and add an "Estimated:" note to missing_fields. Leave a field null only when a guess would change the dish, such as an unstated oven temperature.
        """
        parts.append(prompt)
        data = _generate_recipe(parts)
        return {"status": "ok", "recipe": data.model_dump(), "raw_caption": text or None}
    except Exception as e:
        logger.warning("Fallback recipe extraction failed: %s", _client_error(e))
        return {
            "status": "needs_fallback",
            "needs_fallback": True,
            "fallback_reason": "parse_failed",
            "error": _client_error(e),
            "message": "Could not read that caption or those screenshots. Try a clearer image, paste more of the caption, or write it manually.",
        }
