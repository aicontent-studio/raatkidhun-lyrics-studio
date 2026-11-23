import json
import random
import subprocess
from database import get_conn
from modules.gemini_client import get_client, generate_json_resilient

SEARCH_POOLS = [
    "ytsearch10:trending hindi romantic songs 2026 official",
    "ytsearch10:viral punjabi sad lofi songs reels 2026",
    "ytsearch10:instagram trending reels hindi songs 2026",
    "ytsearch10:new bollywood heartbreak love songs 2026",
    "ytsearch10:viral hindi acoustic lofi songs 2026",
]


def get_used_urls() -> set[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT source_url FROM videos").fetchall()
    return {r["source_url"] for r in rows if r["source_url"]}


def discover_viral_song() -> tuple[str, str]:
    """YouTube se fresh viral songs scan karke Gemini se #1 best track choose karwata hai."""
    used = get_used_urls()
    query = random.choice(SEARCH_POOLS)
    print(f"      [Trend Scan] Query: {query}")

    cmd = ["yt-dlp", "--flat-playlist", "--dump-single-json", query]
    raw = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="ignore")
    entries = json.loads(raw).get("entries", [])

    candidates = []
    for e in entries:
        vid_id = e.get("id")
        title = e.get("title", "")
        dur = e.get("duration") or 0
        url = f"https://www.youtube.com/watch?v={vid_id}"
        # Sirf asli songs (2 min se 6.5 min), jukebox/mashup/shorts skip
        if not vid_id or url in used:
            continue
        if dur and (dur < 110 or dur > 400):
            continue
        if any(bad in title.lower() for bad in ["jukebox", "nonstop", "full album", "1 hour", "mashup"]):
            continue
        candidates.append({"url": url, "title": title, "views": e.get("view_count") or 0})

    if not candidates:
        raise RuntimeError("Koi naya viral song candidate nahi mila; dobara try karo.")

    # Gemini picks the #1 most emotional/viral Reels track
    client = get_client()
    prompt = f"""Pick the SINGLE BEST trending Indian/Punjabi song from this list for a viral 30-second aesthetic Lo-Fi lyrics Reel/Short.
Prefer emotional, relatable, melodic songs with strong viral chorus lines.
Candidates:
{json.dumps(candidates[:8], indent=2)}

Return STRICT JSON only:
{{"best_index": 0, "reason": "short reason"}}"""

    choice = generate_json_resilient(client, prompt)
    idx = int(choice.get("best_index", 0))
    if idx < 0 or idx >= len(candidates[:8]):
        idx = 0
    picked = candidates[idx]
    print(f"      [Trend Pick] {picked['title']} ({choice.get('reason', 'Viral match')})")
    return picked["url"], picked["title"]