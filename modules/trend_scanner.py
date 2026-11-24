import json
import re
from database import get_conn
from modules.gemini_client import get_client, generate_json_resilient
from modules.youtube_poster import _get_youtube_service
from modules.cloud_queue import load_cloud_queue

BLOCKED_WORDS = [
    "jukebox", "nonstop", "full album", "playlist", "1 hour", "teaser", "trailer",
    "bhajan", "aarti", "chalisa", "hanuman", "shiv", "krishna", "mata", "bhakti",
    "devotional", "kirtan", "mantra", "ramayan", "shree ram", "mahadev", "bholenath",
    "instrumental", "ringtone", "bgm", "type beat", "karaoke", "no vocals", "flute",
    "piano cover", "violin cover", "guitar cover", "tune only", "ost theme", "podcast",
]


def get_used_urls() -> set[str]:
    used = set()
    try:
        with get_conn() as conn:
            for r in conn.execute("SELECT source_url FROM videos").fetchall():
                if r["source_url"]:
                    used.add(r["source_url"])
    except Exception:
        pass
    try:
        items, _ = load_cloud_queue()
        for x in items:
            if x.get("source_url"):
                used.add(x["source_url"])
    except Exception:
        pass
    return used


def _iso_duration_to_sec(iso_dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def discover_viral_song() -> tuple[str, str]:
    """Official YouTube India Music Trending se STRICTLY Hindi, Punjabi, Haryanvi vocal songs pick karta hai."""
    used = get_used_urls()
    yt = _get_youtube_service()

    res = yt.videos().list(
        part="snippet,contentDetails,statistics",
        chart="mostPopular",
        regionCode="IN",
        videoCategoryId="10",
        maxResults=40,
    ).execute()

    candidates = []
    for item in res.get("items", []):
        vid_id = item.get("id")
        sn = item.get("snippet", {})
        title = sn.get("title", "")
        tl = title.lower()
        dur = _iso_duration_to_sec(item.get("contentDetails", {}).get("duration", ""))
        url = f"https://www.youtube.com/watch?v={vid_id}"

        if not vid_id or url in used:
            continue
        if dur < 110 or dur > 390:
            continue
        if any(b in tl for b in BLOCKED_WORDS):
            continue

        candidates.append({
            "url": url,
            "title": title,
            "channel": sn.get("channelTitle", ""),
            "views": int(item.get("statistics", {}).get("viewCount", 0)),
        })

    if not candidates:
        raise RuntimeError("India Music Trending chart me koi naya Hindi/Punjabi/Haryanvi song nahi mila.")

    client = get_client()
    prompt = f"""You are the Head Music Director for a viral Indian Lyrics & Anime Reels channel.
From this OFFICIAL YouTube India Trending Music list, pick the SINGLE BEST viral vocal song.

STRICT MANDATORY RULES:
1. ALLOWED LANGUAGES ONLY: Hindi, Punjabi, or Haryanvi songs ONLY.
2. STRICTLY FORBIDDEN: NO Bhakti / Devotional / Bhajan / Religious songs, NO Instrumental / BGM / Tune-only tracks, NO English songs, NO Tamil/Telugu/Malayalam/Bhojpuri unless Hindi/Punjabi/Haryanvi, NO comedy/roast videos.
3. Must have clear emotional, romantic, heartbreak, or viral sung vocals with a strong recognizable hook.

Candidates:
{json.dumps(candidates[:20], indent=2)}

Return STRICT JSON object only:
{{"best_index": 0, "language": "Hindi/Punjabi/Haryanvi", "reason": "short reason"}}"""

    choice = generate_json_resilient(client, prompt)
    if isinstance(choice, list) and choice:
        choice = choice[0]
    idx = int(choice.get("best_index", 0)) if isinstance(choice, dict) else 0
    if idx < 0 or idx >= len(candidates[:20]):
        idx = 0
    picked = candidates[idx]
    print(f"      [YT India Trending Pick] {picked['title']} ({picked['views']:,} views)")
    return picked["url"], picked["title"]