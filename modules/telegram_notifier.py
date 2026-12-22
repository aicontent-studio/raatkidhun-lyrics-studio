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
    token, chat_id = _tg_creds()
    if not token or not chat_id:
        return
    text = f"🚨 *RaatKiDhun Alert*\n*Stage:* `{stage}`\n*Error:* `{str(error_msg)[:500]}`"
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=15,
        )
    except Exception:
        pass


def send_info_notice(msg: str):
    token, chat_id = _tg_creds()
    if not token or not chat_id:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"},
            timeout=15,
        )
    except Exception:
        pass


def delete_telegram_message(message_id: int | str | None) -> bool:
    """Posted video ka preview message Telegram se auto-delete karta hai taaki chat/storage clean rahe."""
    token, chat_id = _tg_creds()
    if not token or not chat_id or not message_id:
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/deleteMessage",
            json={"chat_id": chat_id, "message_id": int(message_id)},
            timeout=12,
        )
        return r.ok and bool(r.json().get("ok"))
    except Exception:
        return False


def send_video_for_approval(video_path: Path, title: str, mood: str, seo_kit: dict, video_id: int = 0) -> tuple[str, int | None]:
    """Video Telegram par bhejta hai aur (permanent file_id, message_id) return karta hai."""
    token, chat_id = _tg_creds()
    if not token or not chat_id or not video_path.exists():
        return "", None

    seo = seo_kit if isinstance(seo_kit, dict) else {}
    raw_tags = seo.get("tags") or seo.get("hashtags") or []
    hashtags = " ".join(f"#{str(t).lstrip('#')}" for t in raw_tags[:8])
    yt_title = seo.get("yt_title") or seo.get("title") or title

    caption = (
        f"🎬 *New Video Ready — RaatKiDhun v5*\n"
        f"*Title:* {title[:75]}\n"
        f"*Mood:* `{mood.upper()}`\n\n"
        f"*YT Title:* {yt_title[:85]}\n"
        f"{hashtags}\n\n"
        f"⏳ _2 ghante me manual action na lene par next slot me auto-schedule ho jayega._"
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
            res = r.json().get("result", {})
            file_id = (res.get("video") or res.get("document") or {}).get("file_id", "")
            msg_id = res.get("message_id")
            print(f"      [Telegram] Sent! file_id={bool(file_id)} | msg_id={msg_id}")
            return file_id, msg_id
        print(f"      [Telegram Warning] {r.text[:200]}")
    except Exception as e:
        print(f"      [Telegram Upload Error] {e}")
    return "", None


def download_video_from_telegram(file_id: str, dest_path: Path) -> Path:
    """Exact approved/scheduled MP4 ko Telegram cloud se wapas download karta hai."""
    token, _ = _tg_creds()
    if not token or not file_id:
        raise RuntimeError("Telegram token ya file_id missing hai!")
    meta = requests.get(
        f"https://api.telegram.org/bot{token}/getFile",
        params={"file_id": file_id},
        timeout=15,
    ).json()
    fpath = meta.get("result", {}).get("file_path")
    if not fpath:
        raise RuntimeError(f"Telegram getFile failed: {meta}")
    dl = requests.get(f"https://api.telegram.org/file/bot{token}/{fpath}", timeout=90)
    dl.raise_for_status()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(dl.content)
    return dest_path