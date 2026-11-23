import json
import os
import re
import time
from dotenv import load_dotenv
from google import genai
from google.genai import errors

load_dotenv()

# Fastest, highest free-tier quota models FIRST to prevent 503 delays
PREFERRED_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
]


def get_client():
    return genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


def discover_live_flash_models(client) -> list[str]:
    found = []
    try:
        for m in client.models.list():
            name = (getattr(m, "name", "") or "").replace("models/", "")
            if "flash" in name.lower() and "image" not in name.lower() and "tts" not in name.lower():
                if name not in PREFERRED_MODELS:
                    found.append(name)
    except Exception:
        pass
    return found[:4]


def parse_json_safe(raw_text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip(), flags=re.I)
    return json.loads(cleaned)


def generate_json_resilient(client, contents, retries_per_model=2) -> dict:
    models_to_try = list(PREFERRED_MODELS)
    last_err = None
    discovered = False
    idx = 0

    while idx < len(models_to_try):
        model_name = models_to_try[idx]
        idx += 1
        for attempt in range(1, retries_per_model + 1):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config={"response_mime_type": "application/json"},
                )
                return parse_json_safe(resp.text)
            except errors.APIError as e:
                last_err = e
                code = getattr(e, "code", None)
                if code == 404:
                    break
                if code in (429, 500, 503, 504):
                    time.sleep(1.5 * attempt)
                else:
                    break
            except Exception as e:
                last_err = e
                time.sleep(1.5)

        if idx == len(models_to_try) and not discovered:
            discovered = True
            models_to_try.extend(discover_live_flash_models(client))

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")