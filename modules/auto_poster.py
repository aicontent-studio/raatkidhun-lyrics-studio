import os
from pathlib import Path
import requests
from dotenv import load_dotenv
from modules.youtube_poster import upload_youtube_short
from modules.meta_poster import upload_facebook_reel, upload_instagram_reel
from modules.telegram_notifier import send_error_alert

load_dotenv()


def _is_platform_done(val) -> bool:
    if isinstance(val, dict):
        return bool(val.get("ok") or val.get("id") or val.get("video_id") or val.get("media_id"))
    if isinstance(val, str):
        low = val.lower().strip()
        if not low or "id: none" in low or "error" in low or "failed" in low or "skipped" in low:
            return False
        return ("live" in low) or ("youtube.com/" in low) or ("youtu.be/" in low)
    return False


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
        f"*Title:* {title[:70]}\n\n"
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


def publish_to_all_platforms(
    video_path: Path,
    title: str,
    seo_kit: dict,
    previous_results: dict | None = None,
) -> dict:
    """Teeno platforms (YouTube, Instagram, Facebook) par post karta hai — already-posted platforms ko skip karta hai (zero duplicate)."""
    seo = seo_kit if isinstance(seo_kit, dict) else {}
    raw_tags = seo.get("tags") or seo.get("hashtags") or ["RaatKiDhun", "HindiShayari", "LofiVibes", "Shorts"]
    clean_tags = [str(t).lstrip("#").strip() for t in raw_tags if str(t).strip()]
    hashtags = " ".join(f"#{t}" for t in clean_tags[:8])

    yt_title = (seo.get("yt_title") or seo.get("title") or f"{title[:75]} #shorts").strip()
    base_caption = (seo.get("caption") or title).strip()
    caption = (
        base_caption
        if "#" in base_caption
        else f"{base_caption}\n\n{hashtags}\n\n🎧 Follow @raatkidhun.lofi for midnight vibes"
    )
    yt_desc = (seo.get("description") or caption).strip()

    results = dict(previous_results or {})

    # 1. YouTube Shorts (skip if already posted on an earlier attempt)
    if _is_platform_done(results.get("youtube")):
        print(f"      [YouTube] Already posted, skipping duplicate: {results['youtube']}")
    else:
        try:
            yt_res = upload_youtube_short(video_path, yt_title, yt_desc, clean_tags, privacy="public")
            results["youtube"] = yt_res.get("url", "Live (YouTube)")
            print(f"      [YouTube] Posted: {results['youtube']}")
        except Exception as e:
            results["youtube"] = f"Failed ({str(e)[:100]})"
            send_error_alert("YOUTUBE_POST", str(e))

    # 2. Instagram Reels
    if _is_platform_done(results.get("instagram")):
        print(f"      [Instagram] Already posted, skipping duplicate: {results['instagram']}")
    else:
        try:
            ig_res = upload_instagram_reel(video_path, caption)
            results["instagram"] = f"Live (ID: {ig_res['media_id']})"
            print(f"      [Instagram] {results['instagram']}")
        except Exception as e:
            results["instagram"] = f"Failed ({str(e)[:100]})"
            send_error_alert("INSTAGRAM_POST", str(e))

    # 3. Facebook Reels
    if _is_platform_done(results.get("facebook")):
        print(f"      [Facebook] Already posted, skipping duplicate: {results['facebook']}")
    else:
        try:
            fb_res = upload_facebook_reel(video_path, caption)
            results["facebook"] = f"Live (ID: {fb_res['video_id']})"
            print(f"      [Facebook] {results['facebook']}")
        except Exception as e:
            results["facebook"] = f"Failed ({str(e)[:100]})"
            send_error_alert("FACEBOOK_POST", str(e))

    _notify_posted(title, results)
    return results