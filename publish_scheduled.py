import os
import sys
from datetime import datetime
from pathlib import Path
from database import BASE_DIR
from modules.cloud_queue import load_cloud_queue, save_cloud_queue
from modules.telegram_notifier import download_video_from_telegram
from modules.auto_poster import publish_to_all_platforms


def run_scheduled_post(target_video_id: int | None = None):
    items, sha = load_cloud_queue()
    if not items:
        print("[Auto-Poster] Queue khali hai — koi video post karne ko nahi hai.")
        return

    # 1. Agar user ne Frontend se specific video par "Approve & Post" dabaya hai:
    chosen = None
    if target_video_id:
        chosen = next((x for x in items if x.get("id") == target_video_id), None)

    # 2. Warna scheduled slot (6 AM / 12 PM / 6 PM IST) par next SCHEDULED video uthao:
    if not chosen:
        scheduled = [x for x in items if x.get("status") == "SCHEDULED" and x.get("telegram_file_id")]
        if scheduled:
            chosen = scheduled[-1]  # Oldest scheduled first

    # 3. Agar koi 2-hour purani AWAITING_APPROVAL video hai to use auto-promote karke post karo:
    if not chosen:
        now = datetime.utcnow()
        for x in reversed(items):
            if x.get("status") == "AWAITING_APPROVAL" and x.get("telegram_file_id"):
                try:
                    age = (now - datetime.fromisoformat(x["created_at"])).total_seconds()
                    if age >= 7200:
                        chosen = x
                        break
                except Exception:
                    pass

    if not chosen:
        print("[Auto-Poster] Koi approved/scheduled video ready nahi hai. Nayi video nahi banayi jayegi.")
        return

    file_id = chosen.get("telegram_file_id")
    if not file_id:
        print("[Auto-Poster] Selected video ka telegram_file_id missing hai; skip kar rahe hain.")
        return

    print(f"[Auto-Poster] Downloading EXACT approved video #{chosen['id']}: {chosen['song_title']}...")
    mp4_path = BASE_DIR / "temp" / f"post_{chosen['id']}.mp4"
    download_video_from_telegram(file_id, mp4_path)

    results = publish_to_all_platforms(mp4_path, chosen["song_title"], chosen.get("seo") or {})
    any_ok = any("Failed" not in str(v) for v in results.values())

    chosen["status"] = "POSTED" if any_ok else "SCHEDULED"
    chosen["scheduled_for"] = "Posted Live (YT + IG + FB)" if any_ok else "Auto-Shifted Next Slot"
    save_cloud_queue(items, sha, f"Published video #{chosen['id']}")
    print(f"[Auto-Poster] Done! Exact video #{chosen['id']} status -> {chosen['status']}")


if __name__ == "__main__":
    vid = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else None
    run_scheduled_post(vid)