import os
import subprocess
import time
from pathlib import Path
from dotenv import load_dotenv
from modules.gemini_client import get_client, generate_json_resilient

load_dotenv()

BASE_DIR = Path(os.getenv("BASE_DIR", ".")).resolve()
TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


def upload_and_wait(client, file_path: Path, retries=3):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            uploaded = client.files.upload(file=str(file_path))
            while getattr(uploaded.state, "name", "") == "PROCESSING":
                time.sleep(0.8)
                uploaded = client.files.get(name=uploaded.name)
            return uploaded
        except Exception as e:
            last_err = e
            time.sleep(2 * attempt)
    raise last_err


def make_tiny_ai_audio(src_mp3: Path, out_name: str) -> Path:
    tiny = TEMP_DIR / out_name
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(src_mp3), "-ac", "1", "-ar", "16000", "-b:a", "48k", str(tiny)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    return tiny


def _prepare_cookies_file() -> Path | None:
    raw = (os.getenv("YOUTUBE_COOKIES") or "").strip()
    if not raw:
        return None
    cfile = TEMP_DIR / "cookies.txt"
    cfile.write_text(raw + "\n", encoding="utf-8")
    return cfile


def download_audio(youtube_url: str, fallback_title: str = "") -> tuple[Path, str]:
    """Tier 1: YouTube | Tier 2: Clean-Name SoundCloud | Tier 3: Viral Lo-Fi SoundCloud Pool (100% Cloud-Safe)."""
    import random
    import re

    out_mp3 = TEMP_DIR / "full_song.mp3"
    if out_mp3.exists():
        out_mp3.unlink()

    cfile = _prepare_cookies_file()
    base_args = ["--no-playlist", "--remote-components", "ejs:github"]
    if cfile:
        base_args += ["--cookies", str(cfile)]

    title = fallback_title or "Trending Song"

    # Tier 1: Try YouTube first (works on laptop & when Incognito cookies are fresh)
    try:
        dl_cmd = [
            "yt-dlp", *base_args,
            "-f", "bestaudio/best",
            "-x", "--audio-format", "mp3", "--audio-quality", "5",
            "--retries", "1",
            "-o", str(TEMP_DIR / "full_song.%(ext)s"), youtube_url
        ]
        subprocess.run(dl_cmd, check=True)
        if out_mp3.exists():
            return out_mp3, title
    except Exception:
        print("      [YouTube Skipped] Switching to zero-cookie SoundCloud...")

    # Tier 2: Clean 2-4 word song name on SoundCloud (strips "(Official Video) | Actors...")
    short_name = re.sub(r"[\(\[].*?[\)\]]", "", title)
    short_name = short_name.split("|")[0].split("-")[0]
    short_name = " ".join(re.findall(r"[A-Za-z0-9]+", short_name))[:32].strip()

    sc_queries = []
    if len(short_name) >= 3:
        sc_queries.append(f"scsearch1:{short_name}")
    # Tier 3: Guaranteed trending Hindi/Punjabi Lo-Fi SoundCloud backups
    backup_pool = [
        "scsearch1:hindi lofi sad song",
        "scsearch1:punjabi lofi romantic",
        "scsearch1:arijit singh lofi",
        "scsearch1:hindi romantic slowed reverb",
    ]
    random.shuffle(backup_pool)
    sc_queries.extend(backup_pool)

    for q in sc_queries:
        try:
            print(f"      [SoundCloud] Fetching: '{q}'")
            sc_title = subprocess.check_output(
                ["yt-dlp", "--no-playlist", "--print", "%(title)s", q],
                text=True, encoding="utf-8", errors="ignore"
            ).strip()
            subprocess.run([
                "yt-dlp", "--no-playlist",
                "-x", "--audio-format", "mp3", "--audio-quality", "5",
                "--retries", "2",
                "-o", str(TEMP_DIR / "full_song.%(ext)s"), q
            ], check=True)
            if out_mp3.exists():
                return out_mp3, (sc_title.splitlines()[0] if sc_title else title)
        except Exception:
            continue

    raise RuntimeError("Audio download failed on all sources.")


def pick_viral_hook_from_audio(audio_path: Path, song_title: str) -> dict:
    tiny_audio = make_tiny_ai_audio(audio_path, "ai_full_tiny.mp3")
    client = get_client()
    uploaded = upload_and_wait(client, tiny_audio)

    prompt = f"""Listen to this song: "{song_title}".
You are a viral Indian Music Video & Reels Director.
Return STRICT JSON object only:
{{
  "hook_start": 62.0,
  "hook_end": 94.0,
  "mood": "romantic",
  "song_tag": "PURE ROMANCE",
  "pov_hook": "POV: Jab kisi ki yaad chupke se aa jaye",
  "yt_title": "Catchy emotional YouTube Shorts title with 2 hashtags (max 85 chars)",
  "caption": "Relatable 2-line Hinglish Instagram/FB Reels caption",
  "hashtags": ["#lofi", "#lyrics", "#hindisongs", "#reelsindia", "#shorts", "#aesthetic"]
}}
Rules:
- Pick the MOST VIRAL, iconic 30 to 34 second vocal chorus/hook (vocals active from start).
- mood must be strictly one of: "sad", "romantic", "energetic", "lofi"."""

    try:
        data = generate_json_resilient(client, [uploaded, prompt])
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass

    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        data = {}

    start = max(0.0, float(data.get("hook_start", 35.0)))
    end = float(data.get("hook_end", start + 31.0))
    if end - start < 30.0:
        end = start + 31.0
    elif end - start > 35.0:
        end = start + 33.0
    data["hook_start"], data["hook_end"] = round(start, 2), round(end, 2)
    return data


def cut_hook_audio(full_audio: Path, start: float, end: float) -> Path:
    hook_mp3 = TEMP_DIR / "hook_audio.mp3"
    dur = end - start
    fade_out_start = max(0.5, dur - 1.2)
    cmd = [
        "ffmpeg", "-y", "-ss", str(start), "-t", str(dur), "-i", str(full_audio),
        "-af", f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_start:.2f}:d=1.2,loudnorm",
        "-b:a", "192k", str(hook_mp3)
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return hook_mp3


def sync_hook_words_with_gemini(hook_audio_path: Path, song_title: str, duration: float) -> list[dict]:
    client = get_client()
    offset = float(os.getenv("SYNC_OFFSET_SEC", "-0.30"))
    chunk_len = duration / 2.0
    all_words = []

    for idx in range(2):
        c_start = round(idx * chunk_len, 2)
        c_dur = round(duration - c_start if idx == 1 else chunk_len, 2)
        chunk_file = TEMP_DIR / f"chunk_tiny_{idx}.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{c_start:.2f}", "-t", f"{c_dur:.2f}",
             "-i", str(hook_audio_path), "-ac", "1", "-ar", "16000", "-b:a", "48k", str(chunk_file)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

        uploaded = upload_and_wait(client, chunk_file)
        prompt = f"""Listen closely to this {c_dur:.1f}-second vocal clip from "{song_title}".
Transcribe ONLY clearly sung lyrics in clean Romanized Hinglish/Punjabi (English letters A-Z only).
For EACH word assign emotional weight "w":
- "low": tiny connecting words (hai, di, ke, ka, mein, se, par, to, bhi, aur)
- "med": regular lyric words
- "high": deep heart-touching soul words (pyaar, ishq, dil, khamoshi, yaadein, alfaaz, safar, tanhai, aansu, raat, chaand, zindagi)
Timestamps must be 0.0 to {c_dur:.2f}, marking exact onset when singer begins each word.

Return STRICT JSON object only:
{{"words": [{{"word": "mere", "w": "low", "start": 0.25, "end": 0.50}}, {{"word": "pyaar", "w": "high", "start": 0.50, "end": 1.10}}]}}"""

        try:
            data = generate_json_resilient(client, [uploaded, prompt])
        finally:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass

        raw_list = data if isinstance(data, list) else (data.get("words", []) if isinstance(data, dict) else [])
        for w in raw_list:
            if not isinstance(w, dict):
                continue
            txt = str(w.get("word", "")).strip()
            if not txt:
                continue
            weight = str(w.get("w", "med")).lower()
            if weight not in ("low", "med", "high"):
                weight = "med"
            raw_s = float(w.get("start", 0.0))
            raw_e = float(w.get("end", raw_s + 0.30))
            s = max(0.0, c_start + raw_s + offset)
            e = max(s + 0.14, c_start + raw_e + offset)
            all_words.append({"word": txt, "w": weight, "start": round(s, 2), "end": round(e, 2)})

    all_words.sort(key=lambda x: x["start"])
    for i in range(len(all_words) - 1):
        if all_words[i]["end"] > all_words[i + 1]["start"] + 0.05:
            all_words[i]["end"] = max(all_words[i]["start"] + 0.12, round(all_words[i + 1]["start"], 2))
    return [w for w in all_words if w["start"] < duration - 0.1]


def direct_lyric_scenes(song_title: str, mood: str, words: list[dict], duration: float) -> list[str]:
    beats = []
    step = duration / 4.0
    for i in range(4):
        b_start, b_end = i * step, (i + 1) * step
        line = " ".join(w["word"] for w in words if b_start <= w["start"] < b_end).strip()
        beats.append(f"Scene {i+1} ({b_start:.0f}s-{b_end:.0f}s): {line or mood}")

    client = get_client()
    prompt = f"""You are an Anime Lo-Fi Music Video Director.
Song: "{song_title}" | Mood: {mood}
Exact Lyrics by Time Segment:
{chr(10).join(beats)}

Understand the REAL emotional meaning of each Hindi/Punjabi/English lyric segment.
For EACH of the 4 scenes, write ONE short 2-3 word anime/animated video search query in English that matches those lyrics (e.g. "anime night rain", "anime couple sunset", "anime sky clouds", "anime neon city", "anime lonely walk").

Return STRICT JSON object only:
{{"scene_queries": ["query 1", "query 2", "query 3", "query 4"]}}"""

    try:
        res = generate_json_resilient(client, prompt)
        raw_qs = res if isinstance(res, list) else (res.get("scene_queries", []) if isinstance(res, dict) else [])
        qs = [str(q).strip() for q in raw_qs if str(q).strip()]
        if len(qs) >= 4:
            print(f"      [Scene Director] Anime lyric-matched scenes: {qs[:4]}")
            return qs[:4]
    except Exception as e:
        print(f"      [Scene Director Fallback] {e}")
    return ["anime night rain", "anime sky clouds", "anime neon city", "anime sunset"]