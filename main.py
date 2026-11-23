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


def ensure_extra_columns():
    with get_conn() as conn:
        for col in ["seo_json TEXT", "thumb_path TEXT", "pov_hook TEXT"]:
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
    init_db()
    ensure_extra_columns()

    if custom_url:
        url = custom_url
        print(f"\n[1/6] Custom URL mode: {url}")
    else:
        print("\n[1/6] Auto-discovering today's #1 viral song...")
        url, _ = discover_viral_song()

    print("[2/6] Downloading song audio...")
    full_audio, title = download_audio(url)
    print(f"      Song: {title}")

    print("[3/6] Gemini analyzing hook, mood & viral SEO kit...")
    plan = pick_viral_hook_from_audio(full_audio, title)
    hook_start, hook_end = plan["hook_start"], plan["hook_end"]
    mood = plan.get("mood", "lofi")
    song_tag = plan.get("song_tag", "LO-FI ANIME")
    pov_hook = plan.get("pov_hook", "")
    duration = round(hook_end - hook_start, 2)
    print(f"      Hook: {hook_start}s -> {hook_end}s ({duration}s) | Mood: {mood} | POV: {pov_hook}")

    print("[4/6] Cutting hook & syncing words (2 fast sequential chunks)...")
    hook_audio = cut_hook_audio(full_audio, hook_start, hook_end)
    hook_words = sync_hook_words_with_gemini(hook_audio, title, duration)
    print(f"      Words synced: {len(hook_words)}")

    print("[5/6] Building kinetic typography & rendering 1080x1920 HD video...")
    style = pick_style(get_recent_styles(limit=3))
    ass_path = BASE_DIR / "temp" / "lyrics.ass"
    generate_kinetic_ass(hook_words, ass_path, mood=mood, style=style, song_tag=song_tag, pov_hook=pov_hook)

    slug = safe_filename(title)
    out_mp4 = BASE_DIR / "output" / f"{slug}_{int(time.time())}.mp4"
    thumb_jpg = out_mp4.with_suffix(".jpg")
    mode_used = render_final_video(hook_audio, ass_path, out_mp4, mood=mood, duration=duration,
                                   keywords=direct_lyric_scenes(title, mood, hook_words, duration))
    extract_thumbnail(out_mp4, thumb_jpg)

    print("[6/6] Saving to SQLite database & cleaning temp files...")
    lyrics_text = " ".join(w["word"] for w in hook_words)
    log_video(title, url, mood, style, hook_start, hook_end, lyrics_text,
              str(plan.get("search_keywords", [])), mode_used, out_mp4, status="AWAITING_APPROVAL")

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

    cleanup_temp()
    elapsed = round(time.time() - t0, 1)
    print(f"\nALL DONE in {elapsed} seconds!")
    print(f"Video:     {out_mp4}")
    print(f"Thumbnail: {thumb_jpg}")
    print(f"YT Title:  {seo_kit['yt_title']}")
    print(f"Caption:   {seo_kit['caption']}")


if __name__ == "__main__":
    arg_url = sys.argv[1] if len(sys.argv) > 1 else None
    run_pipeline(arg_url)
