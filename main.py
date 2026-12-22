import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import database
from modules.cloud_queue import append_to_cloud_queue, is_automation_paused, load_cloud_queue
from modules.kinetic_engine import generate_kinetic_ass, pick_style
from modules.monetize_engine import generate_monetizable_audio_pack
from modules.telegram_notifier import send_error_alert, send_info_notice, send_video_for_approval
from modules.video_builder import render_final_video

IST = timezone(timedelta(hours=5, minutes=30))
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
TEMP_DIR = BASE_DIR / "temp"
THUMB_DIR = OUTPUT_DIR / "thumbnails"
MAX_ACTIVE_QUEUE = int(os.getenv("MAX_ACTIVE_QUEUE", "12"))

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
THUMB_DIR.mkdir(parents=True, exist_ok=True)


def ensure_extra_columns():
    conn = database.get_conn()
    cur = conn.cursor()
    cols = {row[1] for row in cur.execute("PRAGMA table_info(videos)").fetchall()}
    extras = {
        "telegram_file_id": "TEXT",
        "content_mode": "TEXT DEFAULT 'monetize_safe'",
        "category": "TEXT",
        "pov_hook": "TEXT",
    }
    for col, col_type in extras.items():
        if col not in cols:
            cur.execute(f"ALTER TABLE videos ADD COLUMN {col} {col_type}")
    conn.commit()
    conn.close()


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-]+", "_", (name or "raatkidhun_reel").strip())
    return cleaned.strip("_")[:60] or "raatkidhun_reel"


def cleanup_all_local_media(output_mp4: Path | None = None, thumb_path: Path | None = None):
    """Auto-deletes local rendered MP4, thumbnails, and temp files so storage NEVER fills up."""
    for p in (output_mp4, thumb_path):
        try:
            if p and p.exists():
                p.unlink(missing_ok=True)
        except Exception:
            pass
    if TEMP_DIR.exists():
        for item in TEMP_DIR.iterdir():
            try:
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            except Exception:
                pass


def _probe_duration(media_path: Path, fallback: float = 22.0) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(media_path),
            ],
            text=True,
        ).strip()
        val = float(out)
        return val if val > 3.0 else fallback
    except Exception:
        return fallback


def _build_seo_kit(plan: dict, title: str, mood: str, category: str) -> dict:
    existing = plan.get("seo_kit")
    if isinstance(existing, dict) and existing.get("title"):
        return existing

    tags = plan.get("tags") or [
        "RaatKiDhun", "HindiShayari", "LofiVibes", "LateNightThoughts",
        "HindiQuotes", "Shorts", "Reels", "Mindset",
    ]
    hashtags = [f"#{str(t).lstrip('#')}" for t in tags[:8]]
    caption = plan.get("caption") or f"{title}\n\nSave for late nights 🌙🎧\n{' '.join(hashtags)}"
    yt_title = f"{title[:75]} | RaatKiDhun 🌙"
    return {
        "title": yt_title,
        "yt_title": yt_title,
        "description": f"{caption}\n\nOriginal voiceover & Lo-Fi soundscape by RaatKiDhun.",
        "caption": caption,
        "tags": tags,
        "hashtags": hashtags,
        "category": category,
        "mood": mood,
    }


def _save_to_local_db(
    title: str,
    mood: str,
    style: str,
    duration: float,
    output_mp4: Path,
    thumb_path: Path,
    seo_kit: dict,
    telegram_file_id: str,
    category: str,
    pov_hook: str,
) -> int:
    sig = inspect.signature(database.log_video)
    params = list(sig.parameters.keys())
    candidate_values = {
        "song_title": title,
        "source_url": f"original://raatkidhun/{category}/{int(time.time())}",
        "mood": mood,
        "typography_style": style,
        "hook_start": 0.0,
        "hook_end": round(duration, 2),
        "lyrics_text": "",
        "anime_prompts": "",
        "video_mode_used": "monetize_safe_v5",
        "output_path": str(output_mp4),
        "status": "pending",
    }
    kwargs = {p: candidate_values[p] for p in params if p in candidate_values}
    try:
        database.log_video(**kwargs)
        conn = database.get_conn()
        row = conn.execute("SELECT id FROM videos ORDER BY id DESC LIMIT 1").fetchone()
        video_id = int(row["id"]) if row else int(time.time())
        conn.execute(
            "UPDATE videos SET telegram_file_id=?, content_mode=?, category=?, pov_hook=? WHERE id=?",
            (telegram_file_id, "monetize_safe", category, pov_hook, video_id),
        )
        conn.commit()
        conn.close()
        return video_id
    except Exception as db_err:
        print(f"[DB] Fallback ID used ({db_err})")
    return int(time.time())


def run_pipeline(custom_url: str = None, category: str = None):
    """
    RaatKiDhun v5 Pro Monetize-Safe Pipeline:
    - Respects Master Always-Stop Kill Switch
    - Queue Cap Guard (prevents piling up 48+ videos if tokens fail)
    - Auto-deletes local MP4/temp immediately after Telegram cloud sync (zero storage bloat)
    """
    force_run = os.getenv("FORCE_RUN", "").strip().lower() in ("1", "true", "yes")
    if not force_run and is_automation_paused():
        print("⏸️ Master Always-Stop is ACTIVE (automation_config.json paused=true). Skipping generation.")
        return None

    # Queue Cap Guard on scheduled runs
    if not force_run:
        existing_items, _ = load_cloud_queue()
        active_count = sum(
            1 for x in existing_items
            if str(x.get("status", "pending")).lower() in ("pending", "scheduled", "posting")
        )
        if active_count >= MAX_ACTIVE_QUEUE:
            msg = (
                f"⏸️ *RaatKiDhun Queue Guard*\n"
                f"Queue me already `{active_count}` unposted videos hain (cap: `{MAX_ACTIVE_QUEUE}`). "
                f"New generation auto-paused jab tak posts clear nahi hote."
            )
            print(f"⏸️ Queue cap reached ({active_count}/{MAX_ACTIVE_QUEUE}). Skipping generation.")
            send_info_notice(msg)
            return None

    started_at = time.time()
    database.init_db()
    ensure_extra_columns()

    chosen_category = (category or os.getenv("MONETIZE_CATEGORY", "")).strip().lower()
    if chosen_category in ("", "auto", "random", "none"):
        chosen_category = None

    output_mp4 = None
    thumb_path = None
    try:
        print("🌙 [1/5] Generating v5 Pro Script, Charon Voice & Stereo Lo-Fi Beat...")
        plan = generate_monetizable_audio_pack(category=chosen_category)

        audio_path = Path(plan["audio_path"])
        words = plan.get("words") or []
        title = (plan.get("title") or plan.get("song_title") or "RaatKiDhun Original").strip()
        mood = (plan.get("mood") or "lofi_night").strip()
        cat_used = (plan.get("category") or chosen_category or "jaun_elia").strip()
        pov_hook = (plan.get("pov_hook") or "").strip()

        duration = float(plan.get("duration") or 0)
        if duration <= 3.0:
            duration = _probe_duration(
                audio_path,
                fallback=max((float(w.get("end", 0)) for w in words), default=22.0) + 1.0,
            )

        scene_keywords = (
            plan.get("scene_queries")
            or plan.get("scene_keywords")
            or ["rain window night", "lonely street rain", "moonlight dark clouds", "neon city midnight"]
        )
        seo_kit = _build_seo_kit(plan, title, mood, cat_used)

        print(f"🎨 [2/5] Building Cinema Editorial Typography for '{title}' ({cat_used})...")
        recent_styles = database.get_recent_styles(limit=3)
        style = pick_style(recent_styles=recent_styles)

        stamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
        slug = safe_filename(title)
        ass_path = TEMP_DIR / f"{slug}_{stamp}.ass"
        output_mp4 = OUTPUT_DIR / f"{slug}_{stamp}.mp4"
        thumb_path = THUMB_DIR / f"{slug}_{stamp}.jpg"

        generate_kinetic_ass(
            words,
            ass_path,
            mood=mood,
            style=style,
            song_tag="RAAT KI DHUN",
            pov_hook=pov_hook,
        )

        print("🎬 [3/5] Rendering 1080x1920 30fps Cinema HD Reel (Ken Burns + Grain + Vignette)...")
        render_final_video(
            audio_path=audio_path,
            ass_path=ass_path,
            output_mp4=output_mp4,
            mood=mood,
            duration=duration,
            keywords=scene_keywords,
        )

        print("📲 [4/5] Uploading to Telegram cloud storage & capturing file_id...")
        temp_id = int(time.time())
        telegram_file_id, telegram_msg_id = send_video_for_approval(
            video_path=output_mp4,
            title=title,
            mood=mood,
            seo_kit=seo_kit,
            video_id=temp_id,
        )

        video_id = _save_to_local_db(
            title=title,
            mood=mood,
            style=str(style),
            duration=duration,
            output_mp4=output_mp4,
            thumb_path=thumb_path,
            seo_kit=seo_kit,
            telegram_file_id=telegram_file_id or "",
            category=cat_used,
            pov_hook=pov_hook,
        )

        print("☁️ [5/5] Syncing video card to Cloud Queue & cleaning local disk...")
        now_ist = datetime.now(IST)
        record = {
            "id": video_id,
            "title": title,
            "song_title": title,
            "category": cat_used,
            "content_mode": "monetize_safe",
            "mood": mood,
            "typography_style": str(style),
            "pov_hook": pov_hook,
            "duration": round(duration, 2),
            "status": "pending",
            "telegram_file_id": telegram_file_id or "",
            "telegram_message_id": telegram_msg_id,
            "video_file": output_mp4.name,
            "seo_kit": seo_kit,
            "source_url": f"original://raatkidhun/{cat_used}",
            "created_at": now_ist.isoformat(),
            "auto_schedule_at": (now_ist + timedelta(hours=2)).isoformat(),
            "scheduled_for": None,
        }
        append_to_cloud_queue(record)

        elapsed = round(time.time() - started_at, 1)
        print(f"✅ DONE in {elapsed}s! Video ID={video_id} | Dur={duration:.1f}s | FileID={bool(telegram_file_id)}")
        return record

    except Exception as e:
        print(f"❌ Pipeline failed: {e}", file=sys.stderr)
        try:
            send_error_alert("MONETIZE_PIPELINE", str(e))
        except Exception:
            pass
        raise
    finally:
        # Zero-storage-bloat: auto-delete local rendered MP4, thumbnails, and temp files
        cleanup_all_local_media(output_mp4, thumb_path)
        print("🧹 Local media & temp files auto-deleted (zero storage bloat).")


if __name__ == "__main__":
    cat_arg = sys.argv[1] if len(sys.argv) > 1 else None
    run_pipeline(category=cat_arg)