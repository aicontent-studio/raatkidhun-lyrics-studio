import base64
import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import requests

import database

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"
CLIPS_DIR = TEMP_DIR / "clips"
CLIPS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_REPO = "aicontent-studio/raatkidhun-lyrics-studio"
USED_CLIPS_FILE = "used_clips.json"

MOOD_FALLBACK_QUERIES = {
    "sad": ["rain window night", "lonely city rain", "dark clouds moonlight", "midnight street rain", "ocean waves night", "walking alone night"],
    "romantic": ["starry night sky", "sunset silhouette couple", "moonlight ocean", "warm city lights night", "cherry blossom wind", "night sky stars"],
    "motivational": ["mountain sunrise fog", "lone runner night", "dark storm clouds", "city skyline night", "eagle flying sky", "forest mist morning"],
    "lofi_night": ["neon street rain", "night train window", "moonlight clouds", "cyberpunk night city", "coffee rain window", "anime night sky"],
}

MOOD_GRADES = {
    "sad": "eq=brightness=-0.06:contrast=1.16:saturation=0.72,colorbalance=bs=0.06:bm=0.04",
    "romantic": "eq=brightness=-0.04:contrast=1.12:saturation=1.14,colorbalance=rs=0.05:gm=0.02",
    "motivational": "eq=brightness=-0.05:contrast=1.20:saturation=0.90,colorbalance=bs=0.04:rs=0.03",
    "lofi_night": "eq=brightness=-0.06:contrast=1.18:saturation=1.08,colorbalance=bs=0.07:rs=0.03",
}


def ensure_used_clips_table():
    conn = database.get_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS used_clips (clip_id TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()


def _load_cloud_used_clips() -> tuple[list[str], str | None]:
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or DEFAULT_REPO).strip()
    if not token:
        return [], None
    try:
        r = requests.get(
            f"https://api.github.com/repos/{repo}/contents/{USED_CLIPS_FILE}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=10,
        )
        if r.ok:
            data = r.json()
            raw = base64.b64decode(data["content"]).decode("utf-8")
            parsed = json.loads(raw)
            return (parsed if isinstance(parsed, list) else []), data.get("sha")
    except Exception:
        pass
    return [], None


def _save_cloud_used_clips(all_ids: list[str], sha: str | None):
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or DEFAULT_REPO).strip()
    if not token:
        return
    try:
        trimmed = list(dict.fromkeys(str(x) for x in all_ids))[-400:]
        b64 = base64.b64encode(json.dumps(trimmed, indent=2).encode("utf-8")).decode("utf-8")
        payload = {"message": "Track used Pixabay clip IDs (zero repeat)", "content": b64}
        if sha:
            payload["sha"] = sha
        requests.put(
            f"https://api.github.com/repos/{repo}/contents/{USED_CLIPS_FILE}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json=payload,
            timeout=12,
        )
    except Exception as e:
        print(f"⚠️ Could not sync used_clips.json ({e})")


def get_used_clip_ids() -> set[str]:
    ensure_used_clips_table()
    conn = database.get_conn()
    local_ids = {row[0] for row in conn.execute("SELECT clip_id FROM used_clips").fetchall()}
    conn.close()
    cloud_ids, _ = _load_cloud_used_clips()
    return local_ids | {str(x) for x in cloud_ids}


def mark_clip_used(clip_id: str):
    ensure_used_clips_table()
    conn = database.get_conn()
    conn.execute("INSERT OR IGNORE INTO used_clips (clip_id) VALUES (?)", (str(clip_id),))
    conn.commit()
    conn.close()


def _pixabay_search(query: str, video_type: str = "all", page: int = 1) -> list[dict]:
    api_key = (os.getenv("PIXABAY_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("PIXABAY_API_KEY is missing.")
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={
            "key": api_key,
            "q": query,
            "video_type": video_type,
            "per_page": 25,
            "page": page,
            "safesearch": "true",
        },
        timeout=15,
    )
    if r.ok:
        return r.json().get("hits", [])
    return []


def fetch_fresh_unique_clips(mood: str, keywords: list[str], need=4) -> list[Path]:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    cloud_list, cloud_sha = _load_cloud_used_clips()
    used = get_used_clip_ids()

    queries = list(keywords or []) + list(MOOD_FALLBACK_QUERIES.get(mood, MOOD_FALLBACK_QUERIES["lofi_night"]))
    random.shuffle(queries)

    chosen_paths: list[Path] = []
    newly_used: list[str] = []

    for vtype in ("animation", "all"):
        if len(chosen_paths) >= need:
            break
        for q in queries:
            if len(chosen_paths) >= need:
                break
            page = random.choice([1, 2, 3])
            hits = _pixabay_search(q, video_type=vtype, page=page)
            if not hits and page > 1:
                hits = _pixabay_search(q, video_type=vtype, page=1)
            random.shuffle(hits)

            for hit in hits:
                cid = str(hit.get("id", ""))
                if not cid or cid in used or cid in newly_used:
                    continue
                vids = hit.get("videos", {})
                # Prefer HD large/medium clips for crisp 1080x1920 vertical quality
                vinfo = vids.get("large") or vids.get("medium") or vids.get("small")
                url = vinfo.get("url") if isinstance(vinfo, dict) else None
                if not url:
                    continue

                dest = CLIPS_DIR / f"clip_{cid}.mp4"
                try:
                    resp = requests.get(url, stream=True, timeout=30)
                    if resp.ok:
                        with open(dest, "wb") as f:
                            for chunk in resp.iter_content(65536):
                                f.write(chunk)
                        if dest.stat().st_size > 180_000:
                            chosen_paths.append(dest)
                            newly_used.append(cid)
                            mark_clip_used(cid)
                            print(f"🎞️ Fresh HD clip #{len(chosen_paths)}: Pixabay ID {cid} ('{q}')")
                            break
                except Exception:
                    dest.unlink(missing_ok=True)

    if newly_used:
        _save_cloud_used_clips(cloud_list + newly_used, cloud_sha)

    if not chosen_paths:
        raise RuntimeError("Could not fetch fresh unique Pixabay clips.")
    return chosen_paths


def render_final_video(
    audio_path: Path,
    ass_path: Path,
    output_mp4: Path,
    mood: str,
    duration: float,
    keywords=None,
) -> str:
    clips = fetch_fresh_unique_clips(mood=mood, keywords=keywords or [], need=4)
    try:
        n_clips = len(clips)
        fade_d = 0.65
        seg_dur = max(4.2, (duration + (n_clips - 1) * fade_d) / n_clips)

        grade = MOOD_GRADES.get(mood, MOOD_GRADES["lofi_night"])
        ass_escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")

        inputs = []
        for c in clips:
            inputs.extend(["-stream_loop", "-1", "-t", f"{seg_dur:.2f}", "-i", str(c)])
        inputs.extend(["-i", str(audio_path)])

        filter_parts = []
        for i in range(n_clips):
            # 30fps HD vertical + subtle slow Ken Burns pan/drift + cinema color grade
            pan_dir = 1 if i % 2 == 0 else -1
            filter_parts.append(
                f"[{i}:v]fps=30,scale=1160:2064:force_original_aspect_ratio=increase,"
                f"crop=1080:1920:'(iw-1080)/2 + {pan_dir}*min(32,t*4)':'(ih-1920)/2 + min(40,t*5)',"
                f"setsar=1,{grade},format=yuv420p[v{i}]"
            )

        if n_clips == 1:
            chain_out = "v0"
        else:
            prev = "v0"
            transitions = ["fade", "dissolve", "smoothleft", "smoothup"]
            for i in range(1, n_clips):
                offset = max(0.5, i * (seg_dur - fade_d))
                trans = transitions[(i - 1) % len(transitions)]
                nxt = f"xf{i}"
                filter_parts.append(
                    f"[{prev}][v{i}]xfade=transition={trans}:duration={fade_d}:offset={offset:.2f}[{nxt}]"
                )
                prev = nxt
            chain_out = prev

        # Cinema readability veil + soft 35mm film grain + dark vignette + burned-in kinetic typography
        filter_parts.append(
            f"[{chain_out}]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.32:t=fill,"
            f"vignette=PI/4.5,noise=alls=5:allf=t+u,"
            f"ass='{ass_escaped}'[vfinal]"
        )

        cmd = [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vfinal]",
            "-map", f"{n_clips}:a",
            "-t", f"{duration:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-maxrate", "5500k", "-bufsize", "11000k",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(output_mp4),
        ]
        subprocess.run(cmd, check=True)
        return str(output_mp4)
    finally:
        # Auto-delete downloaded stock clips right after render so storage never grows
        shutil.rmtree(CLIPS_DIR, ignore_errors=True)
        CLIPS_DIR.mkdir(parents=True, exist_ok=True)