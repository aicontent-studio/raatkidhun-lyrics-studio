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
from modules.cloud_queue import append_to_cloud_queue
from modules.kinetic_engine import generate_kinetic_ass, pick_style
from modules.monetize_engine import generate_monetizable_audio_pack
from modules.telegram_notifier import send_error_alert, send_video_for_approval
from modules.video_builder import render_final_video

IST = timezone(timedelta(hours=5, minutes=30))
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
TEMP_DIR = BASE_DIR / "temp"
THUMB_DIR = OUTPUT_DIR / "thumbnails"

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


def extract_thumbnail(mp4_path: Path, thumb_path: Path):
    cmd = [
        "ffmpeg", "-y", "-ss", "00:00:02", "-i", str(mp4_path),
        "-vframes", "1", "-q:v", "3", str(thumb_path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def cleanup_temp():
    if TEMP_DIR.exists():
        for item in TEMP_DIR.iterdir():
            try:
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            except Exception:
                pass


def _probe_duration(media_path: Path, fallback: float = 30.0) -> float:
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
        "AnimeLofi", "HindiQuotes", "Shorts", "Reels", "Mindset",
    ]
    hashtags = " ".join(f"#{t.lstrip('#')}" for t in tags[:8])
    caption = plan.get("caption") or f"{title}\n\nSave for late nights 🌙🎧\n{hashtags}"
    return {
        "title": f"{title[:75]} | RaatKiDhun 🌙",
        "description": f"{caption}\n\nOriginal voiceover & Lo-Fi soundscape by RaatKiDhun.",
        "caption": caption,
        "tags": tags,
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
        "source_url": f"original://raatkidhun/{category}",
        "mood": mood,
        "typography_style": style,
        "hook_start": 0.0,
        "hook_end": round(duration, 2),
        "output_path": str(output_mp4),
        "video_path": str(output_mp4),
        "file_path": str(output_mp4),
        "thumbnail_path": str(thumb_path),
        "thumb_path": str(thumb_path),
        "status": "pending",
        "seo_json": json.dumps(seo_kit, ensure_ascii=False),
        "seo_kit": json.dumps(seo_kit, ensure_ascii=False),
        "telegram_file_id": telegram_file_id,
    }
    kwargs = {p: candidate_values[p] for p in params if p in candidate_values}
    try:
        video_id = database.log_video(**kwargs)
        if isinstance(video_id, int) and video_id > 0:
            conn = database.get_conn()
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
    100% Monetize-Safe Original Pipeline ONLY.
    Commercial/copyrighted song downloading is permanently disabled.
    """
    started_at = time.time()
    database.init_db()
    ensure_extra_columns()

    chosen_category = (category or os.getenv("MONETIZE_CATEGORY", "")).strip().lower()
    if chosen_category in ("", "auto", "random", "none"):
        chosen_category = None

    try:
        print("🌙 [1/5] Generating 100% Original Monetize-Safe Script, Voiceover & Lo-Fi Beat...")
        plan = generate_monetizable_audio_pack(category=chosen_category)

        audio_path = Path(plan["audio_path"])
        words = plan.get("words") or []
        title = (plan.get("title") or plan.get("song_title") or "RaatKiDhun Original").strip()
        mood = (plan.get("mood") or "lofi_night").strip()
        cat_used = (plan.get("category") or chosen_category or "shayari").strip()
        pov_hook = (plan.get("pov_hook") or plan.get("pov") or "POV: 2 AM thoughts that hit different...").strip()

        duration = float(plan.get("duration") or 0)
        if duration <= 3.0:
            duration = _probe_duration(
                audio_path,
                fallback=max((float(w.get("end", 0)) for w in words), default=30.0) + 1.0,
            )

        scene_keywords = (
            plan.get("scene_queries")
            or plan.get("scene_keywords")
            or ["anime night rain city", "lofi girl window", "moonlight rooftop anime", "neon street night"]
        )
        seo_kit = _build_seo_kit(plan, title, mood, cat_used)

        print(f"🎨 [2/5] Picking fresh Kinetic Typography style for '{title}' ({cat_used})...")
        recent_styles = database.get_recent_styles(limit=3)
        style = pick_style(recent_styles=recent_styles)

        stamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
        slug = safe_filename(title)
        ass_path = TEMP_DIR / f"{slug}_{stamp}.ass"
        output_mp4 = OUTPUT_DIR / f"{slug}_{stamp}.mp4"
        thumb_path = THUMB_DIR / f"{slug}_{stamp}.jpg"

        ass_sig = inspect.signature(generate_kinetic_ass).parameters
        ass_kwargs = {"mood": mood, "style": style}
        if "pov_hook" in ass_sig:
            ass_kwargs["pov_hook"] = pov_hook
        elif "pov_text" in ass_sig:
            ass_kwargs["pov_text"] = pov_hook
        elif "pov" in ass_sig:
            ass_kwargs["pov"] = pov_hook

        generate_kinetic_ass(words, ass_path, **ass_kwargs)

        print("🎬 [3/5] Rendering 1080x1920 Anime Lo-Fi Video with unique non-repeating scenes...")
        render_final_video(
            audio_path=audio_path,
            ass_path=ass_path,
            output_mp4=output_mp4,
            mood=mood,
            duration=duration,
            keywords=scene_keywords,
        )
        extract_thumbnail(output_mp4, thumb_path)

        print("📲 [4/5] Sending to Telegram for preview & permanent cloud video storage...")
        temp_id = int(time.time())
        telegram_file_id = send_video_for_approval(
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

        print("☁️ [5/5] Syncing video card to Cloud Queue (Vercel 3D Frontend)...")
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
            "video_file": output_mp4.name,
            "seo_kit": seo_kit,
            "source_url": f"original://raatkidhun/{cat_used}",
            "created_at": now_ist.isoformat(),
            "auto_schedule_at": (now_ist + timedelta(hours=2)).isoformat(),
            "scheduled_for": None,
        }
        append_to_cloud_queue(record)

        elapsed = round(time.time() - started_at, 1)
        print(f"✅ DONE in {elapsed}s! Video ID={video_id} | Mode=monetize_safe | FileID={telegram_file_id}")
        return record

    except Exception as e:
        print(f"❌ Pipeline failed: {e}", file=sys.stderr)
        try:
            send_error_alert("MONETIZE_PIPELINE", str(e))
        except Exception:
            pass
        raise
    finally:
        cleanup_temp()


if __name__ == "__main__":
    cat_arg = sys.argv[1] if len(sys.argv) > 1 else None
    run_pipeline(category=cat_arg)