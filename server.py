import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from database import init_db, get_conn, BASE_DIR
from modules.cloud_queue import load_cloud_queue, save_cloud_queue

IST = timezone(timedelta(hours=5, minutes=30))
POST_HOURS_IST = [6, 12, 18]
IS_VERCEL = bool(os.getenv("VERCEL"))

app = FastAPI(title="RaatKiDhun 3D Studio v2.0")
STATIC_DIR = Path(__file__).resolve().parent / "static"
OUTPUT_DIR = Path("/tmp/output") if IS_VERCEL else (BASE_DIR / "output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=str(OUTPUT_DIR)), name="media")

local_proc = {"proc": None, "started_at": None, "label": None}
error_logs = []
studio_settings = {
    "auto_gen": True, "youtube": True, "instagram": True, "facebook": True,
    "watermark": True, "waveform": True, "sync_offset": -0.30, "audio_vibe": "original",
    "mood_balance": {"romantic": 40, "sad": 35, "lofi": 15, "energetic": 10},
}

TRENDING_RADAR = [
    {"title": "Udaarian — Satinder Sartaaj", "mood": "romantic", "score": 96, "url": "https://youtu.be/9udS0mpi1L4"},
    {"title": "Alfaaz — Zain Zohaib x Hamza Malik", "mood": "sad", "score": 94, "url": "https://youtu.be/05LodJswL6s"},
    {"title": "Tujhko (Lo-Fi) — Arijit Singh", "mood": "romantic", "score": 95, "url": "https://www.youtube.com/watch?v=WWIfHemqSEA"},
    {"title": "Ishqa'n De Lekhe — Sajjan Adeeb", "mood": "sad", "score": 92, "url": "https://www.youtube.com/watch?v=1Q5u6DTMVCQ"},
    {"title": "Tera Naam — Acoustic Lo-Fi", "mood": "lofi", "score": 91, "url": "https://www.youtube.com/watch?v=FP1oGKqWoTU"},
]


def _gh_headers():
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or "").strip()
    if not token or not repo:
        return None, None
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, repo


def ensure_extra_columns():
    init_db()
    with get_conn() as conn:
        for col in ["seo_json TEXT", "thumb_path TEXT", "pov_hook TEXT", "scheduled_for TEXT", "viral_score INTEGER"]:
            try:
                conn.execute(f"ALTER TABLE videos ADD COLUMN {col}")
            except Exception:
                pass


def next_open_slot_ist(taken_slots=None) -> str:
    taken = set(taken_slots or [])
    now = datetime.now(IST)
    for d_off in range(0, 30):
        day = (now + timedelta(days=d_off)).date()
        for hr in POST_HOURS_IST:
            dt = datetime(day.year, day.month, day.day, hr, 0, tzinfo=IST)
            if dt <= now + timedelta(minutes=5):
                continue
            s = dt.strftime("%Y-%m-%d %I:%M %p IST")
            if s not in taken:
                return s
    return (now + timedelta(hours=6)).strftime("%Y-%m-%d %I:%M %p IST")


@app.get("/")
@app.get("/api/index")
def home():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/manifest.json")
def pwa_manifest():
    return JSONResponse({"name": "RaatKiDhun 3D Studio", "short_name": "RaatKiDhun", "start_url": "/", "display": "standalone", "background_color": "#070913", "theme_color": "#22d3ee"})


@app.get("/api/sessions/live")
def live_sessions():
    active_list, recent_list = [], []
    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        active_list.append({"id": "local", "source": "Laptop Local", "status": "in_progress", "name": local_proc.get("label") or "Local Render", "url": ""})
    headers, repo = _gh_headers()
    if headers and repo:
        try:
            r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=5", headers=headers, timeout=10)
            if r.ok:
                for run in r.json().get("workflow_runs", []):
                    item = {"id": run["id"], "source": "GitHub Cloud", "status": run["status"], "conclusion": run.get("conclusion"), "name": run.get("name", "Pipeline"), "url": run.get("html_url", "")}
                    (active_list if run["status"] in ("in_progress", "queued", "waiting") else recent_list).append(item)
        except Exception as e:
            error_logs.append(str(e))
    return {"active": active_list, "recent": recent_list[:4], "is_running": len(active_list) > 0}


class RunReq(BaseModel):
    url: str | None = None
    mood: str = "auto"
    audio_vibe: str = "original"
    sync_offset: float = -0.30
    hinglish_cmd: str | None = None


@app.post("/api/run")
def trigger_pipeline(req: RunReq):
    if not studio_settings["auto_gen"]:
        raise HTTPException(status_code=400, detail="Master Auto-Gen Switch OFF hai!")
    mood, vibe = req.mood, req.audio_vibe
    if req.hinglish_cmd:
        c = req.hinglish_cmd.lower()
        if "sad" in c or "dard" in c: mood = "sad"
        elif "romantic" in c or "pyaar" in c: mood = "romantic"
        if "slowed" in c or "reverb" in c: vibe = "slowed_reverb"

    headers, repo = _gh_headers()
    if headers and repo:
        r = requests.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/daily_lyrics.yml/dispatches",
            headers=headers,
            json={"ref": "main", "inputs": {"custom_url": (req.url or "").strip(), "mood_override": mood, "audio_vibe": vibe, "sync_offset": str(req.sync_offset)}},
            timeout=15,
        )
        if r.status_code in (200, 201, 204):
            return {"ok": True, "message": f"Cloud Session Started ({mood.upper()})! Video Telegram & Schedule Queue me aayegi."}
        raise HTTPException(status_code=500, detail=f"GitHub trigger failed: {r.status_code}")

    if IS_VERCEL:
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN / GITHUB_REPO Vercel Env me missing hai!")
    cmd = [sys.executable, str(BASE_DIR / "main.py")] + ([req.url.strip()] if req.url else [])
    local_proc["proc"] = subprocess.Popen(cmd, cwd=str(BASE_DIR))
    return {"ok": True, "message": "Local Session Started!"}


@app.post("/api/stop")
def stop_all_sessions():
    stopped = []
    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        p.terminate(); local_proc["proc"] = None; stopped.append("Local Session")
    headers, repo = _gh_headers()
    if headers and repo:
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=8", headers=headers, timeout=10)
        if r.ok:
            for run in r.json().get("workflow_runs", []):
                if run["status"] in ("in_progress", "queued", "waiting"):
                    if requests.post(f"https://api.github.com/repos/{repo}/actions/runs/{run['id']}/cancel", headers=headers, timeout=10).status_code in (200, 202):
                        stopped.append(f"GitHub Run #{run['id']}")
    return {"ok": True, "message": f"STOPPED: {', '.join(stopped)}" if stopped else "Koi active session nahi thi."}


@app.get("/api/videos")
def list_videos():
    items, _ = load_cloud_queue()
    if items or IS_VERCEL:
        return {"videos": items}
    ensure_extra_columns()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM videos ORDER BY id DESC LIMIT 60").fetchall()
    return {"videos": [dict(r) for r in rows]}


class ActionReq(BaseModel):
    action: str


@app.post("/api/videos/{vid_id}/action")
def video_action(vid_id: int, req: ActionReq):
    items, sha = load_cloud_queue()
    target = next((x for x in items if x.get("id") == vid_id), None)
    if target:
        if req.action == "approve_post":
            target["status"] = "POSTED"; target["scheduled_for"] = "Posted Now (IG+YT+FB)"
            headers, repo = _gh_headers()
            if headers and repo:
                requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/daily_poster.yml/dispatches", headers=headers, json={"ref": "main"}, timeout=12)
        elif req.action == "approve_schedule":
            taken = [x.get("scheduled_for") for x in items if x.get("status") == "SCHEDULED"]
            target["status"] = "SCHEDULED"; target["scheduled_for"] = next_open_slot_ist(taken)
        elif req.action == "posted":
            target["status"] = "POSTED"; target["scheduled_for"] = "Marked Posted"
        elif req.action == "delete":
            items = [x for x in items if x.get("id") != vid_id]
        elif req.action == "regenerate":
            return trigger_pipeline(RunReq(url=target.get("source_url")))
        save_cloud_queue(items, sha, f"Action {req.action} on video #{vid_id}")
        return {"ok": True, "message": f"Action '{req.action}' Done!"}
    raise HTTPException(status_code=404, detail="Video not found in queue")


@app.get("/api/radar")
def get_radar():
    return {"tracks": TRENDING_RADAR}


@app.get("/api/settings")
def get_settings():
    return {"settings": studio_settings, "errors": error_logs[-10:]}


@app.post("/api/settings")
def update_settings(payload: dict):
    studio_settings.update(payload)
    return {"ok": True, "settings": studio_settings}


@app.post("/api/telegram/test")
def test_telegram():
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        raise HTTPException(status_code=400, detail="Telegram credentials missing!")
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat_id, "text": "✅ RaatKiDhun 3D Studio v2.0 Connected!"}, timeout=12)
    if r.ok:
        return {"ok": True, "message": "Telegram test ping sent!"}
    raise HTTPException(status_code=500, detail="Telegram failed")


@app.get("/api/insights")
def get_insights():
    items, _ = load_cloud_queue()
    return {
        "total_videos": len(items),
        "pending": sum(1 for x in items if x.get("status") == "AWAITING_APPROVAL"),
        "scheduled": sum(1 for x in items if x.get("status") == "SCHEDULED"),
        "posted": sum(1 for x in items if x.get("status") == "POSTED"),
        "monetization": {"yt_subs": 0, "yt_subs_goal": 1000, "yt_views": 0, "yt_views_goal": 10000000},
        "mood_balance": studio_settings["mood_balance"],
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "7860")))