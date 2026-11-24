import json
import re
import subprocess
import sys
import time
from pathlib import Path
from database import init_db, get_conn, log_video, get_recent_styles, BASE_DIR
from modules.trend_scanner import discover_viral_song
from modules.audio_sync import (
    download_audio,
    pick_viral_hook_from_audio,
    cut_hook_audio,
    sync_hook_words_with_gemini,
    direct_lyric_scenes,
)
from modules.kinetic_engine import generate_kinetic_ass, pick_style
from modules.video_builder import render_final_video
from modules.telegram_notifier import send_video_for_approval, send_error_alert
from modules.cloud_queue import append_to_cloud_queue


def ensure_extra_columns():
    with get_conn() as conn:
        for col in ["seo_json TEXT", "thumb_path TEXT", "pov_hook TEXT", "scheduled_for TEXT"]:
            try:
                conn.execute(f"ALTER TABLE videos ADD COLUMN {col}")
            except Exception:
                pass


def safe_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name)[:42].strip("_") or "lyrics_video"


def extract_thumbnail(mp4_path: Path, thumb_path: Path):
    subprocess.run(
        ["ffmpeg", "-y", "-ss", "4.0", "-i", str(mp4_path), "-vframes", "1", "-q:v", "2", str(thumb_path)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def cleanup_temp():
    temp_dir = BASE_DIR / "temp"
    for f in temp_dir.glob("*"):
        if f.is_file():
            try:
                f.unlink()
            except Exception:
                pass


def run_pipeline(custom_url: str = None):
    t0 = time.time()
    stage = "INIT"
    try:
        init_db()
        ensure_extra_columns()

        stage = "1_TREND_SCAN"
        picked_title = ""
        if custom_url:
            url = custom_url
            print(f"\n[1/6] Custom URL mode: {url}")
        else:
            print("\n[1/6] Auto-discovering today's #1 viral Hindi/Punjabi/Haryanvi song...")
            url, picked_title = discover_viral_song()

        stage = "2_AUDIO_DOWNLOAD"
        print("[2/6] Downloading song audio...")
        full_audio, title = download_audio(url, fallback_title=picked_title)
        print(f"      Song: {title}")

        stage = "3_GEMINI_HOOK_SEO"
        print("[3/6] Gemini analyzing top viral hook, mood & SEO kit...")
        plan = pick_viral_hook_from_audio(full_audio, title)
        hook_start, hook_end = plan["hook_start"], plan["hook_end"]
        mood = plan.get("mood", "lofi")
        song_tag = plan.get("song_tag", "LO-FI ANIME")
        pov_hook = plan.get("pov_hook", "")
        duration = round(hook_end - hook_start, 2)
        print(f"      Hook: {hook_start}s -> {hook_end}s ({duration}s) | Mood: {mood} | POV: {pov_hook}")

        stage = "4_LYRICS_SYNC"
        print("[4/6] Cutting hook & syncing emotional word weights...")
        hook_audio = cut_hook_audio(full_audio, hook_start, hook_end)
        hook_words = sync_hook_words_with_gemini(hook_audio, title, duration)
        print(f"      Words synced: {len(hook_words)}")

        stage = "5_SCENE_DIRECTOR_RENDER"
        print("[5/6] Directing anime lyric-matched scenes & rendering 1080x1920 HD video...")
        style = pick_style(get_recent_styles(limit=3))
        ass_path = BASE_DIR / "temp" / "lyrics.ass"
        generate_kinetic_ass(hook_words, ass_path, mood=mood, style=style, song_tag=song_tag, pov_hook=pov_hook)

        scene_queries = direct_lyric_scenes(title, mood, hook_words, duration)
        slug = safe_filename(title)
        out_mp4 = BASE_DIR / "output" / f"{slug}_{int(time.time())}.mp4"
        thumb_jpg = out_mp4.with_suffix(".jpg")
        mode_used = render_final_video(hook_audio, ass_path, out_mp4, mood=mood, duration=duration, keywords=scene_queries)
        extract_thumbnail(out_mp4, thumb_jpg)

        stage = "6_DB_TELEGRAM_AND_FRONTEND"
        print("[6/6] Saving to database, pushing to Telegram & syncing to 3D Frontend...")
        lyrics_text = " ".join(w["word"] for w in hook_words)
        log_video(title, url, mood, style, hook_start, hook_end, lyrics_text,
                  json.dumps(scene_queries), mode_used, out_mp4, status="AWAITING_APPROVAL")

        seo_kit = {
            "yt_title": plan.get("yt_title", f"{title[:65]} #shorts #lofi"),
            "caption": plan.get("caption", pov_hook),
            "hashtags": plan.get("hashtags", ["#lofi", "#lyrics", "#shorts"]),
        }
        with get_conn() as conn:
            conn.execute(
                "UPDATE videos SET seo_json = ?, thumb_path = ?, pov_hook = ? WHERE source_url = ?",
                (json.dumps(seo_kit), str(thumb_jpg), pov_hook, url)
            )
            row = conn.execute("SELECT id FROM videos WHERE source_url = ?", (url,)).fetchone()
            vid_id = row["id"] if row else 0

        tg_file_id = send_video_for_approval(out_mp4, title, mood, seo_kit, video_id=vid_id)
        append_to_cloud_queue({
            "song_title": title,
            "source_url": url,
            "mood": mood,
            "status": "AWAITING_APPROVAL",
            "telegram_file_id": tg_file_id,
            "seo": seo_kit,
            "viral_score": 94,
            "pinned_comment": f"Comment '🌙' agar '{title[:28]}' dil pe laga! #raatkidhun",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "scheduled_for": "Pending (2hr Auto-Schedule)",
        })
        cleanup_temp()
        print(f"\nALL DONE in {round(time.time() - t0, 1)} seconds! Video sent to Telegram & synced to 3D Frontend.")

    except Exception as e:
        print(f"\n[PIPELINE FAILED at {stage}]: {e}")
        send_error_alert(stage, str(e))
        raise


if __name__ == "__main__":
    arg_url = sys.argv[1] if len(sys.argv) > 1 else None
    run_pipeline(arg_url)