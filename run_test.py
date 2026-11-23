import re
import sys
from database import init_db, log_video, get_recent_styles, BASE_DIR
from modules.audio_sync import (
    download_audio,
    pick_viral_hook_from_audio,
    cut_hook_audio,
    sync_hook_words_with_gemini,
)
from modules.kinetic_engine import generate_kinetic_ass, pick_style
from modules.video_builder import render_final_video


def safe_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name)[:45].strip("_") or "lyrics_video"


def main():
    if len(sys.argv) < 2:
        print('Usage: python run_test.py "https://youtu.be/SONG_ID"')
        return

    url = sys.argv[1]
    init_db()

    print("\n[1/5] YouTube se song audio download ho raha hai...")
    full_audio, title = download_audio(url)
    print(f"      Song: {title}")

    print("[2/5] Gemini poora gaana sun kar viral hook aur mood choose kar raha hai...")
    plan = pick_viral_hook_from_audio(full_audio, title)
    hook_start, hook_end = plan["hook_start"], plan["hook_end"]
    mood = plan.get("mood", "lofi")
    song_tag = plan.get("song_tag", "LO-FI ANIME")
    duration = round(hook_end - hook_start, 2)
    print(f"      Hook: {hook_start}s -> {hook_end}s ({duration}s) | Mood: {mood} | Tag: {song_tag}")

    print("[3/5] Viral hook cut karke Gemini se word-by-word Hinglish sync nikal rahe hain...")
    hook_audio = cut_hook_audio(full_audio, hook_start, hook_end)
    hook_words = sync_hook_words_with_gemini(hook_audio, title, duration)
    print(f"      Words synced: {len(hook_words)}")

    print("[4/5] High-level Kinetic Typography (.ass) ban rahi hai...")
    style = pick_style(get_recent_styles(limit=3))
    ass_path = BASE_DIR / "temp" / "lyrics.ass"
    generate_kinetic_ass(hook_words, ass_path, mood=mood, style=style, song_tag=song_tag, pov_hook=plan.get("pov_hook", ""))
    print(f"      Style selected: {style}")

    print("[5/5] Final 1080x1920 HD video render ho rahi hai...")
    out_mp4 = BASE_DIR / "output" / f"{safe_filename(title)}_{style}.mp4"
    mode_used = render_final_video(hook_audio, ass_path, out_mp4, mood=mood, duration=duration, keywords=plan.get("search_keywords", []))

    lyrics_text = " ".join(w["word"] for w in hook_words)
    log_video(title, url, mood, style, hook_start, hook_end, lyrics_text,
              str(plan.get("search_keywords", [])), mode_used, out_mp4)

    print(f"\nDONE! Video ready hai: {out_mp4}")
    print(f"Mode used: {mode_used} | Style: {style}")


if __name__ == "__main__":
    main()
