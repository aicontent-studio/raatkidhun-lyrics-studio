import json
import re
from database import get_conn
from modules.gemini_client import get_client, generate_json_resilient
from modules.youtube_poster import _get_youtube_service


def get_used_urls() -> set[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT source_url FROM videos").fetchall()
    return {r["source_url"] for r in rows if r["source_url"]}


def _iso_duration_to_sec(iso_dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def discover_viral_song() -> tuple[str, str]:
    """Official YouTube Data API v3 India Music Trending Charts se sirf viral Hindi/Punjabi songs pick karta hai."""
    used = get_used_urls()
    yt = _get_youtube_service()

    res = yt.videos().list(
        part="snippet,contentDetails,statistics",
        chart="mostPopular",
        regionCode="IN",
        videoCategoryId="10",
        maxResults=25,
    ).execute()

    candidates = []
    for item in res.get("items", []):
        vid_id = item.get("id")
        sn = item.get("snippet", {})
        title = sn.get("title", "")
        dur = _iso_duration_to_sec(item.get("contentDetails", {}).get("duration", ""))
        url = f"https://www.youtube.com/watch?v={vid_id}"

        if not vid_id or url in used:
            continue
        if dur < 110 or dur > 400:
            continue
        if any(b in title.lower() for b in ["jukebox", "nonstop", "full album", "playlist", "1 hour", "teaser", "trailer"]):
            continue

        candidates.append({
            "url": url,
            "title": title,
            "channel": sn.get("channelTitle", ""),
            "views": int(item.get("statistics", {}).get("viewCount", 0)),
        })

    if not candidates:
        raise RuntimeError("India Music Trending chart me koi naya unused song nahi mila.")

    client = get_client()
    prompt = f"""You are an Indian Music Curator for a Hindi & Punjabi Lo-Fi Lyrics channel.
From this OFFICIAL YouTube India Trending Music list, pick the SINGLE BEST viral HINDI or PUNJABI melodic/romantic/sad song.
STRICT RULES:
- NEVER pick English songs, comedy/roast songs, rap memes, or full playlists.
- ONLY pick genuine trending Hindi or Punjabi songs with emotional vocals.

Candidates:
{json.dumps(candidates[:15], indent=2)}

Return STRICT JSON object only:
{{"best_index": 0, "reason": "short reason"}}"""

    choice = generate_json_resilient(client, prompt)
    if isinstance(choice, list) and choice:
        choice = choice[0]
    idx = int(choice.get("best_index", 0)) if isinstance(choice, dict) else 0
    if idx < 0 or idx >= len(candidates[:15]):
        idx = 0
    picked = candidates[idx]
    print(f"      [YT India Trending Pick] {picked['title']} ({picked['views']:,} views)")
    return picked["url"], picked["title"]