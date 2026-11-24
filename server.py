import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from database import init_db, get_conn, BASE_DIR
from modules.cloud_queue import load_cloud_queue, save_cloud_queue

IST = timezone(timedelta(hours=5, minutes=30))
POST_HOURS_IST = [6, 12, 18]
GEN_HOURS_IST = [5, 8, 11, 14, 17, 20]
IS_VERCEL = bool(os.getenv("VERCEL"))

app = FastAPI(title="RaatKiDhun 3D Studio v3.0")
STATIC_DIR = Path(__file__).resolve().parent / "static"
OUTPUT_DIR = Path("/tmp/output") if IS_VERCEL else (BASE_DIR / "output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/localmedia", StaticFiles(directory=str(OUTPUT_DIR)), name="localmedia")

local_proc = {"proc": None, "label": None}
studio_settings = {
    "auto_gen": True, "youtube": True, "instagram": True, "facebook": True,
    "watermark": True, "waveform": True, "monetize_safe": True,
    "mood_balance": {"romantic": 40, "sad": 35, "lofi": 15, "energetic": 10},
}


def _gh_headers():
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or "").strip()
    if not token or not repo:
        return None, None
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, repo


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


@app.get("/api/media/{file_id}")
def stream_telegram_video(file_id: str):
    """Telegram Cloud se exact MP4 ko securely browser video player me stream karta hai (₹0 storage!)."""
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Telegram bot token missing")
    meta = requests.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": file_id}, timeout=12).json()
    fpath = meta.get("result", {}).get("file_path")
    if not fpath:
        raise HTTPException(status_code=404, detail="Video not found")
    up = requests.get(f"https://api.telegram.org/file/bot{token}/{fpath}", stream=True, timeout=60)
    return StreamingResponse(up.iter_content(chunk_size=65536), media_type="video/mp4")


@app.get("/api/sessions/live")
def live_sessions():
    """Clean active session & schedule status (no raw technical logs)."""
    now = datetime.now(IST)
    next_gen = next((f"{h % 12 or 12}:00 {'AM' if h < 12 else 'PM'} IST" for h in GEN_HOURS_IST if h > now.hour), "5:00 AM IST (Tomorrow)")
    active_session = None

    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        active_session = {"name": local_proc.get("label") or "Manual Studio Session", "stage": 3}

    headers, repo = _gh_headers()
    if not active_session and headers and repo:
        try:
            r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=3", headers=headers, timeout=10)
            if r.ok:
                for run in r.json().get("workflow_runs", []):
                    if run["status"] in ("in_progress", "queued", "waiting"):
                        elapsed_s = 30
                        try:
                            st_dt = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
                            elapsed_s = max(5, int((datetime.now(timezone.utc) - st_dt).total_seconds()))
                        except Exception:
                            pass
                        est_step = min(6, max(1, elapsed_s // 25 + 1))
                        active_session = {"name": f"Cloud Session · {run.get('name', 'Auto Pipeline')}", "stage": est_step}
                        break
        except Exception:
            pass

    return {
        "is_running": active_session is not None,
        "active": active_session,
        "next_generation_slot": next_gen,
        "gen_schedule": ["05:00 AM", "08:00 AM", "11:00 AM", "02:00 PM", "05:00 PM", "08:00 PM"],
        "post_schedule": ["06:00 AM IST", "12:00 PM IST", "06:00 PM IST"],
    }


class RunReq(BaseModel):
    url: str | None = None
    mood: str = "auto"
    audio_vibe: str = "original"
    content_mode: str = "monetize_safe"
    sync_offset: float = -0.30
    hinglish_cmd: str | None = None


@app.post("/api/run")
def trigger_pipeline(req: RunReq):
    if not studio_settings["auto_gen"]:
        raise HTTPException(status_code=400, detail="Auto-Generation switch is OFF.")
    headers, repo = _gh_headers()
    if headers and repo:
        r = requests.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/daily_lyrics.yml/dispatches",
            headers=headers,
            json={"ref": "main", "inputs": {"custom_url": (req.url or "").strip(), "mood_override": req.mood, "audio_vibe": req.audio_vibe, "sync_offset": str(req.sync_offset)}},
            timeout=15,
        )
        if r.status_code in (200, 201, 204):
            return {"ok": True, "message": "Session Started"}
        raise HTTPException(status_code=500, detail="Could not start cloud session")
    if IS_VERCEL:
        raise HTTPException(status_code=500, detail="Cloud credentials missing")
    cmd = [sys.executable, str(BASE_DIR / "main.py")] + ([req.url.strip()] if req.url else [])
    local_proc["proc"] = subprocess.Popen(cmd, cwd=str(BASE_DIR))
    local_proc["label"] = "Manual Studio Session"
    return {"ok": True, "message": "Session Started"}


@app.post("/api/stop")
def stop_all_sessions():
    stopped = False
    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        p.terminate(); local_proc["proc"] = None; stopped = True
    headers, repo = _gh_headers()
    if headers and repo:
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=6", headers=headers, timeout=10)
        if r.ok:
            for run in r.json().get("workflow_runs", []):
                if run["status"] in ("in_progress", "queued", "waiting"):
                    requests.post(f"https://api.github.com/repos/{repo}/actions/runs/{run['id']}/cancel", headers=headers, timeout=10)
                    stopped = True
    return {"ok": True, "message": "Active Session Stopped" if stopped else "No Active Session"}


@app.get("/api/videos")
def list_videos():
    items, _ = load_cloud_queue()
    for it in items:
        fid = it.get("telegram_file_id")
        it["play_url"] = f"/api/media/{fid}" if fid else ""
    return {"videos": items}


class ActionReq(BaseModel):
    action: str


@app.post("/api/videos/{vid_id}/action")
def video_action(vid_id: int, req: ActionReq):
    items, sha = load_cloud_queue()
    target = next((x for x in items if x.get("id") == vid_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Video not found")

    if req.action == "approve_post":
        target["status"] = "POSTED"
        target["scheduled_for"] = "Publishing Exact Video (YT + IG + FB)"
        save_cloud_queue(items, sha, f"Approve & Post #{vid_id}")
        headers, repo = _gh_headers()
        if headers and repo:
            requests.post(
                f"https://api.github.com/repos/{repo}/actions/workflows/daily_poster.yml/dispatches",
                headers=headers, json={"ref": "main"}, timeout=12
            )
        return {"ok": True, "message": "Approved & Publishing Now"}
    elif req.action == "approve_schedule":
        taken = [x.get("scheduled_for") for x in items if x.get("status") == "SCHEDULED"]
        slot = next_open_slot_ist(taken)
        target["status"] = "SCHEDULED"
        target["scheduled_for"] = slot
        save_cloud_queue(items, sha, f"Schedule #{vid_id}")
        return {"ok": True, "message": f"Scheduled: {slot}"}
    elif req.action == "posted":
        target["status"] = "POSTED"
        target["scheduled_for"] = "Posted"
        save_cloud_queue(items, sha, f"Marked Posted #{vid_id}")
        return {"ok": True, "message": "Marked as Posted"}
    elif req.action == "delete":
        items = [x for x in items if x.get("id") != vid_id]
        save_cloud_queue(items, sha, f"Delete #{vid_id}")
        return {"ok": True, "message": "Video Deleted"}
    elif req.action == "regenerate":
        return trigger_pipeline(RunReq(url=target.get("source_url")))
    raise HTTPException(status_code=400, detail="Invalid action")


@app.get("/api/settings")
def get_settings():
    return {"settings": studio_settings}


@app.post("/api/settings")
def update_settings(payload: dict):
    studio_settings.update(payload)
    return {"ok": True, "settings": studio_settings}


@app.get("/api/insights")
def get_insights():
    items, _ = load_cloud_queue()
    return {
        "total_videos": len(items),
        "pending": sum(1 for x in items if x.get("status") == "AWAITING_APPROVAL"),
        "scheduled": sum(1 for x in items if x.get("status") == "SCHEDULED"),
        "posted": sum(1 for x in items if x.get("status") == "POSTED"),
        "mood_balance": studio_settings["mood_balance"],
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "7860")))