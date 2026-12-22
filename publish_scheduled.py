import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from modules.auto_poster import _is_platform_done, publish_to_all_platforms
from modules.cloud_queue import is_automation_paused, load_cloud_queue, save_cloud_queue
from modules.telegram_notifier import (
    delete_telegram_message,
    download_video_from_telegram,
    send_error_alert,
)

IST = timezone(timedelta(hours=5, minutes=30))
BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


def _next_open_ist_slot(items: list) -> str:
    taken = {
        str(x.get("scheduled_for", ""))[:16]
        for x in items
        if str(x.get("status", "")).lower() == "scheduled" and x.get("scheduled_for")
    }
    now = datetime.now(IST)
    for d in range(0, 14):
        day = (now + timedelta(days=d)).date()
        for hr in (6, 12, 18):
            cand = datetime(day.year, day.month, day.day, hr, 0, tzinfo=IST)
            if cand <= now + timedelta(minutes=15):
                continue
            if cand.isoformat()[:16] not in taken:
                return cand.isoformat()
    return (now + timedelta(hours=6)).isoformat()


def _parse_ist(ts: str | None):
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)
    except Exception:
        return None


def run_scheduled_post(target_video_id: int | None = None):
    # Master Always-Stop Kill Switch (applies to scheduled cron runs; manual Approve & Post override allowed)
    if target_video_id is None and is_automation_paused():
        print("⏸️ Master Always-Stop is ACTIVE (automation_config.json paused=true). Skipping scheduled post.")
        return

    items, sha = load_cloud_queue()
    if not isinstance(items, list) or not items:
        print("📭 Cloud queue is empty. Nothing to post.")
        return

    now_ist = datetime.now(IST)
    queue_changed = False

    # Step 1: Auto-schedule any pending video older than 2 hours
    for it in items:
        if str(it.get("status", "pending")).lower() == "pending":
            deadline = _parse_ist(it.get("auto_schedule_at"))
            if not deadline:
                created = _parse_ist(it.get("created_at"))
                deadline = (created + timedelta(hours=2)) if created else None
            if deadline and now_ist >= deadline:
                it["status"] = "scheduled"
                it["scheduled_for"] = _next_open_ist_slot(items)
                queue_changed = True
                print(f"⏰ Auto-scheduled pending video {it.get('id')} for {it['scheduled_for']}")

    # Step 2: Pick exact target video
    target = None
    if target_video_id is not None:
        target = next((x for x in items if str(x.get("id")) == str(target_video_id)), None)
        if not target:
            print(f"⚠️ Target video ID {target_video_id} not found in queue.")
            return
    else:
        candidates = [
            x for x in items
            if str(x.get("status", "")).lower() in ("scheduled", "posting")
            and x.get("telegram_file_id")
        ]
        due = []
        for c in candidates:
            sched_dt = _parse_ist(c.get("scheduled_for"))
            if sched_dt is None or sched_dt <= (now_ist + timedelta(minutes=20)):
                due.append((sched_dt or now_ist, c))
        if due:
            due.sort(key=lambda pair: pair[0])
            target = due[0][1]
        elif candidates:
            candidates.sort(key=lambda x: str(x.get("scheduled_for") or x.get("created_at") or ""))
            target = candidates[0]

    if not target:
        if queue_changed:
            save_cloud_queue(items, sha, msg="Auto-schedule pending reels after 2 hours")
        print("📭 No due scheduled video ready to post right now.")
        return

    vid_id = target.get("id")
    title = target.get("title") or target.get("song_title") or "RaatKiDhun Original"
    file_id = (target.get("telegram_file_id") or "").strip()
    seo_kit = target.get("seo_kit") or {"title": title, "description": title, "caption": title, "tags": ["RaatKiDhun", "Shorts"]}

    if not file_id:
        msg = f"Video {vid_id} ('{title}') has no telegram_file_id to download."
        print(f"❌ {msg}")
        send_error_alert("SCHEDULED_POST", msg)
        return

    temp_mp4 = TEMP_DIR / f"post_{vid_id}.mp4"
    try:
        print(f"⬇️ Downloading video {vid_id} ('{title}') from Telegram cloud...")
        download_video_from_telegram(file_id, temp_mp4)

        print(f"🚀 Publishing video {vid_id} to YouTube, Instagram & Facebook...")
        results = publish_to_all_platforms(
            temp_mp4,
            title,
            seo_kit,
            previous_results=target.get("post_results"),
        )
        print(f"📊 Publish results: {results}")

        # FIXED: Properly detects YouTube URLs as well as IG/FB Live responses
        any_success = any(_is_platform_done(v) for v in (results or {}).values())
        all_success = all(_is_platform_done(results.get(k)) for k in ("youtube", "instagram", "facebook"))

        if any_success:
            target["status"] = "posted"
            target["posted_at"] = now_ist.isoformat()
            target["post_results"] = results

            # Auto-delete Telegram preview message & clear file_id once posted to keep storage/chat spotless
            if all_success and target.get("telegram_message_id"):
                if delete_telegram_message(target.get("telegram_message_id")):
                    print(f"🧹 Auto-deleted Telegram preview message {target.get('telegram_message_id')}")
            target["telegram_file_id"] = ""

            save_cloud_queue(items, sha, msg=f"Posted & cleaned video {vid_id}")
            print(f"✅ Video {vid_id} marked POSTED and auto-cleaned!")
        else:
            target["status"] = "scheduled"
            target["scheduled_for"] = _next_open_ist_slot(items)
            target["post_results"] = results
            save_cloud_queue(items, sha, msg=f"Rollover video {vid_id} after post failure")
            send_error_alert(
                "SCHEDULED_POST",
                f"All platforms failed for '{title}': {results}. Rolled over to {target['scheduled_for']}.",
            )
    except Exception as e:
        print(f"❌ Scheduled post error: {e}", file=sys.stderr)
        target["status"] = "scheduled"
        target["scheduled_for"] = _next_open_ist_slot(items)
        try:
            save_cloud_queue(items, sha, msg=f"Rollover video {vid_id} on error")
        except Exception:
            pass
        send_error_alert("SCHEDULED_POST", f"Failed posting '{title}': {e}")
        raise
    finally:
        temp_mp4.unlink(missing_ok=True)
        print(f"🧹 Deleted temporary upload file {temp_mp4.name}.")


if __name__ == "__main__":
    arg = sys.argv[1].strip() if len(sys.argv) > 1 else ""
    run_scheduled_post(int(arg) if arg.isdigit() else None)