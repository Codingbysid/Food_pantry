import os
import shutil
import tempfile
import time

import yt_dlp
from google import genai
from google.genai import types

from schemas import ExtractedRecipe
from services.cookies_loader import RUNTIME_COOKIE_PATH, get_ytdlp_cookiefile

MODEL_ID = "gemini-3.8-flash"

SYSTEM_PROMPT = """
You are a precise culinary data extractor. Extract the recipe from the provided Instagram Reel video, audio, caption, or screenshots.
STRICT RULES:
1. Never invent an ingredient or a cooking step that is not in the video, audio, or caption.
2. Copy a quantity, temperature, time, or serving count exactly when the creator states it.
3. When servings, total time, or a quantity is missing or only vague (splash, pinch, handful, to taste), write a practical kitchen estimate into that field. Do not leave it null. Add one `missing_fields` note per estimate, starting with "Estimated:", naming the value and that the Reel did not state it.
4. Leave a field null and list it in `missing_fields` only when a guess would change the dish, such as an unstated oven temperature.
5. Set `extraction_status` to "needs_review" if `missing_fields` is non-empty, otherwise "complete".
3. Classify every ingredient's `role`: "core" (essential to the dish), "flexible" (can be swapped), or "garnish" (optional finish).
4. Map `tags` to the user's preferred categories when applicable.
"""


def get_client() -> genai.Client:
    """Official google-genai client. Reads GEMINI_API_KEY or GOOGLE_API_KEY from the environment."""
    return genai.Client()


def _state_name(uploaded_file) -> str:
    state = getattr(uploaded_file, "state", None)
    if state is None:
        return ""
    name = getattr(state, "name", None)
    return name if isinstance(name, str) else str(state)


def _client_error(exc: Exception) -> str:
    text = str(exc)
    for secret in (RUNTIME_COOKIE_PATH, os.getenv("YT_DLP_COOKIES_B64", "")):
        if secret:
            text = text.replace(secret, "[redacted]")
    return text[:500]


def download_instagram_reel(url: str, temp_dir: str) -> tuple[str | None, str, str | None]:
    """Downloads Reel video and extracts caption + uploader handle."""
    out_path = os.path.join(temp_dir, "reel.%(ext)s")
    ydl_opts: dict = {
        "format": "mp4/bestvideo+bestaudio/best",
        "outtmpl": out_path,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
        "retries": 1,
    }
    cookiefile = get_ytdlp_cookiefile()
    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        video_file = ydl.prepare_filename(info)
        caption = info.get("description") or ""
        creator = info.get("uploader") or info.get("channel")
        return video_file, caption, creator


def _generate_recipe(contents: list) -> ExtractedRecipe:
    response = get_client().models.generate_content(
        model=MODEL_ID,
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
    return ExtractedRecipe.model_validate_json(response.text)


def extract_recipe_from_reel(
    url: str,
    user_categories: list[str],
    fallback_caption: str | None = None,
) -> dict:
    temp_dir = tempfile.mkdtemp()
    video_path = None
    uploaded_file = None
    client = None

    try:
        video_path, caption, creator = download_instagram_reel(url, temp_dir)
        if not video_path or not os.path.exists(video_path):
            raise RuntimeError("yt-dlp did not produce a video file")

        combined_caption = fallback_caption or caption
        client = get_client()

        # Upload video to Gemini File API and wait until ACTIVE
        uploaded_file = client.files.upload(file=video_path)
        deadline = time.time() + 180
        while _state_name(uploaded_file) == "PROCESSING":
            if time.time() > deadline:
                raise TimeoutError("Gemini file processing timed out")
            time.sleep(2)
            uploaded_file = client.files.get(name=uploaded_file.name)

        if _state_name(uploaded_file) == "FAILED":
            raise RuntimeError("Gemini could not process the uploaded video")

        prompt = f"""
        User categories: {', '.join(user_categories)}
        Creator handle: {creator or 'Unknown'}
        Caption: {combined_caption or 'No caption provided.'}
        Extract the structured recipe from the video, audio, and caption.
        """

        response = client.models.generate_content(
            model=MODEL_ID,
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
        data = ExtractedRecipe.model_validate_json(response.text)
        if creator and not data.creator_handle:
            data.creator_handle = creator
        return {"status": "ok", "recipe": data.model_dump(), "raw_caption": combined_caption}

    except Exception as e:
        return {
            "status": "needs_fallback",
            "error": _client_error(e),
            "message": "Could not auto-extract Reel. Paste the caption or upload screenshots instead.",
        }
    finally:
        if uploaded_file is not None and client is not None:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass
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
        return {
            "status": "needs_fallback",
            "error": str(e),
            "message": "Could not read that caption or those screenshots. Try a clearer image or paste more of the caption.",
        }
