import os
from pathlib import Path
import requests
from dotenv import load_dotenv
from modules.youtube_poster import upload_youtube_short
from modules.meta_poster import upload_facebook_reel, upload_instagram_reel
from modules.telegram_notifier import send_error_alert

load_dotenv()


def _notify_posted(title: str, results: dict):
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return
    yt_status = results.get("youtube", "Skipped")
    ig_status = results.get("instagram", "Skipped")
    fb_status = results.get("facebook", "Skipped")
    msg = (
        f"🚀 *LIVE POSTED — RaatKiDhun*\n"
        f"*Song:* {title[:70]}\n\n"
        f"▶️ *YouTube Shorts:* {yt_status}\n"
        f"📸 *Instagram Reels:* {ig_status}\n"
        f"📘 *Facebook Reels:* {fb_status}"
    )
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"},
            timeout=15,
        )
    except Exception:
        pass


def publish_to_all_platforms(video_path: Path, title: str, seo_kit: dict) -> dict:
    """Teeno platforms (YouTube, Instagram, Facebook) par independently post karta hai."""
    hashtags = " ".join(seo_kit.get("hashtags", ["#raatkidhun", "#lofi", "#lyrics", "#shorts"]))
    yt_title = seo_kit.get("yt_title") or f"{title[:75]} #shorts"
    caption = f"{seo_kit.get('caption', title)}\n\n{hashtags}\n\n🎧 Follow @raatkidhun.lofi for daily midnight vibes!"
    tags = seo_kit.get("hashtags", ["raatkidhun", "lofi", "lyrics", "shorts"])

    results = {}

    # 1. YouTube Shorts
    try:
        yt_res = upload_youtube_short(video_path, yt_title, caption, tags, privacy="public")
        results["youtube"] = yt_res.get("url", "Uploaded")
        print(f"      [YouTube] Posted: {results['youtube']}")
    except Exception as e:
        results["youtube"] = f"Failed ({str(e)[:80]})"
        send_error_alert("YOUTUBE_POST", str(e))

    # 2. Instagram Reels
    try:
        ig_res = upload_instagram_reel(video_path, caption)
        results["instagram"] = f"Live (ID: {ig_res.get('media_id', 'OK')})"
        print(f"      [Instagram] {results['instagram']}")
    except Exception as e:
        results["instagram"] = f"Failed ({str(e)[:80]})"
        send_error_alert("INSTAGRAM_POST", str(e))

    # 3. Facebook Reels
    try:
        fb_res = upload_facebook_reel(video_path, caption)
        results["facebook"] = f"Live (ID: {fb_res.get('video_id', 'OK')})"
        print(f"      [Facebook] {results['facebook']}")
    except Exception as e:
        results["facebook"] = f"Failed ({str(e)[:80]})"
        send_error_alert("FACEBOOK_POST", str(e))

    _notify_posted(title, results)
    return results