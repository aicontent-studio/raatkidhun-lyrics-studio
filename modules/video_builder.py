import os
import random
import subprocess
from pathlib import Path
import requests
from dotenv import load_dotenv
from database import get_conn

load_dotenv()
BASE_DIR = Path(os.getenv("BASE_DIR", ".")).resolve()
TEMP_DIR = BASE_DIR / "temp"
OUTPUT_DIR = BASE_DIR / "output"

MOOD_GRADES = {
    "sad":       "eq=contrast=1.08:brightness=-0.07:saturation=0.86",
    "romantic":  "eq=contrast=1.05:brightness=-0.05:saturation=1.10",
    "energetic": "eq=contrast=1.14:brightness=-0.05:saturation=1.20",
    "lofi":      "eq=contrast=1.06:brightness=-0.06:saturation=0.92",
}

MOOD_TRANSITIONS = {
    "sad":       ["fadeblack", "dissolve", "smoothleft", "fade"],
    "romantic":  ["dissolve", "radial", "fade", "smoothup"],
    "energetic": ["wipeleft", "slidedown", "zoomin", "smoothright"],
    "lofi":      ["dissolve", "fadeblack", "smoothright", "fade"],
}

DEFAULT_QUERIES = {
    "sad":       ["rain night street", "lonely window rain", "dark ocean night", "foggy road night"],
    "romantic":  ["sunset couple silhouette", "evening sky clouds", "night city bokeh", "warm lights aesthetic"],
    "energetic": ["neon city night", "cyberpunk street", "fast car night", "concert lights"],
    "lofi":      ["rainy city night", "aesthetic cafe night", "train window night", "purple sky clouds"],
}


def ensure_used_clips_table():
    with get_conn() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS used_clips (clip_id TEXT PRIMARY KEY)")


def get_used_clip_ids() -> set[str]:
    ensure_used_clips_table()
    with get_conn() as conn:
        rows = conn.execute("SELECT clip_id FROM used_clips").fetchall()
    return {r["clip_id"] for r in rows}


def mark_clip_used(clip_id: str):
    ensure_used_clips_table()
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO used_clips (clip_id) VALUES (?)", (clip_id,))


def fetch_fresh_unique_clips(mood: str, keywords: list[str], need=4) -> list[Path]:
    """Har lyric beat (Scene 1..4) ke exact meaning ke hisaab se 1 brand-new unique clip lata hai."""
    api_key = (os.getenv("PIXABAY_API_KEY") or "").strip()
    if not api_key or "YAHAN_" in api_key:
        return []

    used_ids = get_used_clip_ids()
    clip_dir = TEMP_DIR / "fresh_clips"
    clip_dir.mkdir(parents=True, exist_ok=True)
    for old in clip_dir.glob("*.mp4"):
        try:
            old.unlink()
        except Exception:
            pass

    scene_queries = list(keywords or [])[:need]
    fallbacks = DEFAULT_QUERIES.get(mood.lower(), ["aesthetic night"])
    while len(scene_queries) < need:
        scene_queries.append(fallbacks[len(scene_queries) % len(fallbacks)])

    downloaded = []
    for idx, q in enumerate(scene_queries, 1):
        got_one = False
        for query_try in (q, fallbacks[(idx - 1) % len(fallbacks)]):
            if got_one:
                break
            for page in (1, 2):
                try:
                    r = requests.get(
                        "https://pixabay.com/api/videos/",
                        params={"key": api_key, "q": query_try, "video_type": "animation", "per_page": 10, "page": page, "safesearch": "true"},
                        timeout=18,
                    )
                    r.raise_for_status()
                    hits = r.json().get("hits", [])
                    random.shuffle(hits)
                    for h in hits:
                        vid_id = f"px_{h.get('id')}"
                        if vid_id in used_ids:
                            continue
                        vids = h.get("videos", {})
                        url = (vids.get("medium") or vids.get("small") or {}).get("url")
                        if not url:
                            continue
                        out_file = clip_dir / f"scene_{idx}_{vid_id}.mp4"
                        print(f"      [Scene {idx}/{need}] '{query_try}' -> {vid_id}...")
                        vr = requests.get(url, timeout=30)
                        vr.raise_for_status()
                        out_file.write_bytes(vr.content)
                        mark_clip_used(vid_id)
                        used_ids.add(vid_id)
                        downloaded.append(out_file)
                        got_one = True
                        break
                    if got_one:
                        break
                except Exception:
                    break
    return downloaded


def render_final_video(audio_path: Path, ass_path: Path, output_mp4: Path, mood: str, duration: float, keywords=None) -> str:
    """
    Ultra-fast 1080x1920 24fps cinematic renderer (~60-90s) with fresh unique clips & mood xfade transitions.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    m = mood.lower()
    grade = MOOD_GRADES.get(m, MOOD_GRADES["lofi"])
    transitions = MOOD_TRANSITIONS.get(m, MOOD_TRANSITIONS["lofi"])
    fade_dur = 0.50 if m == "energetic" else 0.70

    clips = fetch_fresh_unique_clips(m, keywords or [], need=4)
    ass_name = ass_path.name

    if clips:
        num_segs = max(2, len(clips))
        clip_len = (duration + (num_segs - 1) * fade_dur) / num_segs + 0.2
        step = clip_len - fade_dur

        cmd = ["ffmpeg", "-y"]
        fc = []
        for i, clip in enumerate(clips[:num_segs]):
            cmd.extend(["-stream_loop", "-1", "-t", f"{clip_len:.2f}", "-i", str(clip.resolve())])
            fc.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                f"crop=1080:1920,fps=24,format=yuv420p,setsar=1,settb=AVTB,setpts=PTS-STARTPTS[v{i}]"
            )

        audio_idx = num_segs
        cmd.extend(["-i", str(audio_path.resolve())])

        prev = "[v0]"
        for i in range(1, num_segs):
            tr = transitions[(i - 1) % len(transitions)]
            offset = i * step
            out_lbl = f"[xf{i}]"
            fc.append(f"{prev}[v{i}]xfade=transition={tr}:duration={fade_dur:.2f}:offset={offset:.2f}{out_lbl}")
            prev = out_lbl

        fc.append(f"{prev}{grade},ass={ass_name},format=yuv420p[vout]")
        filter_complex = ";".join(fc)

        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", f"{audio_idx}:a:0",
            "-c:v", "libx264", "-preset", "superfast", "-crf", "24", "-maxrate", "4500k", "-bufsize", "9000k", "-threads", "4",
            "-c:a", "aac", "-b:a", "192k",
            "-t", f"{duration:.2f}", "-movflags", "+faststart",
            str(output_mp4.resolve()),
        ])
        mode_used = "FRESH_UNIQUE_XFADE_FAST"
    else:
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c=0x0D1326:s=1080x1920:r=24:d={duration:.2f}",
            "-i", str(audio_path.resolve()),
            "-vf", f"ass={ass_name},format=yuv420p",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "superfast", "-crf", "21", "-threads", "4",
            "-c:a", "aac", "-b:a", "192k",
            "-t", f"{duration:.2f}", "-movflags", "+faststart",
            str(output_mp4.resolve()),
        ]
        mode_used = "FAST_FALLBACK"

    subprocess.run(cmd, check=True, cwd=str(TEMP_DIR))
    return mode_used