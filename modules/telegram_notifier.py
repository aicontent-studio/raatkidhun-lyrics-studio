import json
import os
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv()


def _tg_creds():
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    return token, chat_id


def send_error_alert(stage: str, error_msg: str):
    """Koi bhi step fail hone par turant Telegram par red alert bhejta hai."""
    token, chat_id = _tg_creds()
    if not token or not chat_id:
        return
    text = (
        f"🚨 *RaatKiDhun Pipeline Alert*\n"
        f"*Stage:* `{stage}`\n"
        f"*Error:* `{str(error_msg)[:500]}`\n\n"
        f"Auto-retry next scheduled slot par chalega."
    )
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=15,
        )
    except Exception as e:
        print(f"      [Telegram Alert Error] {e}")


def send_video_for_approval(video_path: Path, title: str, mood: str, seo_kit: dict, video_id: int = 0):
    """Rendered MP4 video + SEO caption + Approve/Schedule/Regenerate/Delete buttons Telegram par bhejta hai."""
    token, chat_id = _tg_creds()
    if not token or not chat_id or not video_path.exists():
        print("      [Telegram] Token/Chat ID missing; skipping Telegram push.")
        return

    hashtags = " ".join(seo_kit.get("hashtags", []))
    caption = (
        f"🎬 *New Video Ready — RaatKiDhun*\n"
        f"*Song:* {title[:75]}\n"
        f"*Mood:* `{mood.upper()}`\n\n"
        f"*YT Title:* {seo_kit.get('yt_title', '')}\n"
        f"*Caption:* {seo_kit.get('caption', '')}\n"
        f"{hashtags}\n\n"
        f"⏳ _2 ghante me manual action nahi liya to next slot par auto-schedule ho jayega._"
    )[:1000]

    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Approve & Post", "callback_data": f"post:{video_id}"},
                {"text": "📅 Approve & Schedule", "callback_data": f"sched:{video_id}"},
            ],
            [
                {"text": "🔄 Regenerate", "callback_data": f"regen:{video_id}"},
                {"text": "🗑 Delete", "callback_data": f"del:{video_id}"},
            ],
        ]
    }

    try:
        with open(video_path, "rb") as vf:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendVideo",
                data={
                    "chat_id": chat_id,
                    "caption": caption,
                    "parse_mode": "Markdown",
                    "reply_markup": json.dumps(reply_markup),
                },
                files={"video": vf},
                timeout=90,
            )
        if r.ok:
            print("      [Telegram] Video + Approval buttons phone par bhej diye gaye!")
        else:
            print(f"      [Telegram Warning] {r.text[:200]}")
    except Exception as e:
        print(f"      [Telegram Upload Error] {e}")