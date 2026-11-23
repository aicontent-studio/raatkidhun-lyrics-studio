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
    "auto_gen": True,
    "youtube": True,
    "instagram": True,
    "facebook": True,
    "watermark": True,
    "waveform": True,
    "sync_offset": -0.30,
    "audio_vibe": "original",
    "mood_balance": {"romantic": 40, "sad": 35, "lofi": 15, "energetic": 10},
}

TRENDING_RADAR = [
    {"title": "Udaarian — Satinder Sartaaj", "mood": "romantic", "score": 96, "url": "https://youtu.be/9udS0mpi1L4"},
    {"title": "Alfaaz — Zain Zohaib x Hamza Malik", "mood": "sad", "score": 94, "url": "https://youtu.be/05LodJswL6s"},
    {"title": "Tujhko (Lo-Fi) — Arijit Singh", "mood": "romantic", "score": 95, "url": "https://www.youtube.com/watch?v=WWIfHemqSEA"},
    {"title": "Ishqa'n De Lekhe — Sajjan Adeeb", "mood": "sad", "score": 92, "url": "https://www.youtube.com/watch?v=1Q5u6DTMVCQ"},
    {"title": "Tera Naam — Acoustic Lo-Fi", "mood": "lofi", "score": 91, "url": "https://www.youtube.com/watch?v=FP1oGKqWoTU"},
    {"title": "Tu Mil Jaaye — Arijit Singh x Ed Sheeran", "mood": "romantic", "score": 97, "url": ""},
    {"title": "Khamosh Raatein — Midnight Lo-Fi", "mood": "lofi", "score": 89, "url": ""},
    {"title": "Dil Ki Baatein — Punjabi Slowed", "mood": "sad", "score": 90, "url": ""},
    {"title": "Midnight Drive — Neon Synth Punjabi", "mood": "energetic", "score": 88, "url": ""},
    {"title": "Bheegi Yaadein — Rain Acoustic", "mood": "sad", "score": 93, "url": ""},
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


def next_open_slot_ist() -> str:
    with get_conn() as conn:
        rows = conn.execute("SELECT scheduled_for FROM videos WHERE status='SCHEDULED' AND scheduled_for IS NOT NULL").fetchall()
    taken = {r["scheduled_for"] for r in rows}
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


def check_two_hour_auto_schedule():
    ensure_extra_columns()
    now_utc = datetime.utcnow()
    with get_conn() as conn:
        pending = conn.execute("SELECT id, created_at FROM videos WHERE status='AWAITING_APPROVAL'").fetchall()
        for row in pending:
            try:
                if (now_utc - datetime.fromisoformat(row["created_at"])).total_seconds() >= 7200:
                    slot = next_open_slot_ist()
                    conn.execute("UPDATE videos SET status='SCHEDULED', scheduled_for=? WHERE id=?", (slot, row["id"]))
            except Exception:
                pass


@app.get("/")
@app.get("/api/index")
def home():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/manifest.json")
def pwa_manifest():
    return JSONResponse({
        "name": "RaatKiDhun 3D Lyric Studio",
        "short_name": "RaatKiDhun",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#070913",
        "theme_color": "#22d3ee",
    })


@app.get("/api/sessions/live")
def live_sessions():
    """Live Active Sessions: Local process + Real GitHub Actions in_progress/queued/recent runs."""
    active_list = []
    recent_list = []

    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        active_list.append({
            "id": "local",
            "source": "Laptop Local",
            "status": "in_progress",
            "name": local_proc.get("label") or "Local Video Render",
            "started_at": local_proc.get("started_at"),
            "url": "",
        })

    headers, repo = _gh_headers()
    if headers and repo:
        try:
            r = requests.get(
                f"https://api.github.com/repos/{repo}/actions/runs?per_page=5",
                headers=headers, timeout=10
            )
            if r.ok:
                for run in r.json().get("workflow_runs", []):
                    item = {
                        "id": run["id"],
                        "source": "GitHub Cloud",
                        "status": run["status"],
                        "conclusion": run.get("conclusion"),
                        "name": run.get("name", "Daily Video Pipeline"),
                        "started_at": run.get("created_at"),
                        "url": run.get("html_url", ""),
                    }
                    if run["status"] in ("in_progress", "queued", "waiting"):
                        active_list.append(item)
                    else:
                        recent_list.append(item)
        except Exception as e:
            error_logs.append(f"[{datetime.now(IST).strftime('%H:%M')}] GitHub status fetch: {e}")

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
        raise HTTPException(status_code=400, detail="Master Auto-Gen Switch OFF hai! Controls tab se ON karo.")

    # Quick Hinglish command mood/vibe parsing
    mood = req.mood
    vibe = req.audio_vibe
    if req.hinglish_cmd:
        cmd_l = req.hinglish_cmd.lower()
        if "sad" in cmd_l or "dard" in cmd_l:
            mood = "sad"
        elif "romantic" in cmd_l or "pyaar" in cmd_l or "love" in cmd_l:
            mood = "romantic"
        elif "slowed" in cmd_l or "reverb" in cmd_l or "lofi" in cmd_l:
            vibe = "slowed_reverb"

    headers, repo = _gh_headers()
    if headers and repo:
        r = requests.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/daily_lyrics.yml/dispatches",
            headers=headers,
            json={
                "ref": "main",
                "inputs": {
                    "custom_url": (req.url or "").strip(),
                    "mood_override": mood,
                    "audio_vibe": vibe,
                    "sync_offset": str(req.sync_offset),
                },
            },
            timeout=15,
        )
        if r.status_code in (200, 201, 204):
            return {"ok": True, "mode": "cloud", "message": f"Cloud Session Started ({mood.upper()} · {vibe})! Live monitor me track karo."}
        error_logs.append(f"GitHub trigger failed: {r.status_code}")
        raise HTTPException(status_code=500, detail=f"GitHub trigger error: {r.status_code}")

    if IS_VERCEL:
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN / GITHUB_REPO Vercel Env me set nahi hai!")

    if local_proc["proc"] is not None and local_proc["proc"].poll() is None:
        raise HTTPException(status_code=409, detail="Ek session already chal raha hai! Pehle STOP dabao.")

    cmd = [sys.executable, str(BASE_DIR / "main.py")]
    if req.url:
        cmd.append(req.url.strip())
    env = os.environ.copy()
    env["MOOD_OVERRIDE"] = mood
    env["AUDIO_VIBE"] = vibe
    env["SYNC_OFFSET_SEC"] = str(req.sync_offset)
    local_proc["proc"] = subprocess.Popen(cmd, cwd=str(BASE_DIR), env=env)
    local_proc["started_at"] = datetime.now(IST).strftime("%I:%M:%S %p IST")
    local_proc["label"] = f"Manual Run ({mood.upper()} · {vibe})"
    return {"ok": True, "mode": "local", "message": "Local Session Started! Bich me rokne ke liye STOP daba sakte ho."}


@app.post("/api/stop")
def stop_all_sessions():
    """EMERGENCY STOP: Beech me chal rahi Local ya GitHub Cloud session ko turant cancel karta hai."""
    stopped = []

    p = local_proc.get("proc")
    if p is not None and p.poll() is None:
        p.terminate()
        local_proc["proc"] = None
        stopped.append("Local Laptop Session")

    headers, repo = _gh_headers()
    if headers and repo:
        try:
            r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=8", headers=headers, timeout=10)
            if r.ok:
                for run in r.json().get("workflow_runs", []):
                    if run["status"] in ("in_progress", "queued", "waiting"):
                        cr = requests.post(
                            f"https://api.github.com/repos/{repo}/actions/runs/{run['id']}/cancel",
                            headers=headers, timeout=10
                        )
                        if cr.status_code in (200, 202):
                            stopped.append(f"GitHub Run #{run['id']}")
        except Exception as e:
            error_logs.append(f"Stop error: {e}")

    if not stopped:
        return {"ok": True, "message": "Koi active session chal nahi rahi thi."}
    return {"ok": True, "message": f"STOPPED Successfully: {', '.join(stopped)}"}


@app.get("/api/videos")
def list_videos():
    check_two_hour_auto_schedule()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM videos ORDER BY id DESC LIMIT 60").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        mp4 = Path(d.get("output_path") or "")
        d["media_url"] = f"/media/{mp4.name}" if mp4.name and (OUTPUT_DIR / mp4.name).exists() else ""
        try:
            d["seo"] = json.loads(d.get("seo_json") or "{}")
        except Exception:
            d["seo"] = {}
        d["viral_score"] = d.get("viral_score") or 92
        d["pinned_comment"] = f"Comment '🌙' agar '{(d.get('song_title') or 'ye song')[:28]}' dil pe laga! #raatkidhun"
        items.append(d)
    return {"videos": items}


class ActionReq(BaseModel):
    action: str


@app.post("/api/videos/{vid_id}/action")
def video_action(vid_id: int, req: ActionReq):
    ensure_extra_columns()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id=?", (vid_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Video not found")
        if req.action == "approve_post":
            conn.execute("UPDATE videos SET status='POSTED', scheduled_for='Posted Now (IG+YT+FB)' WHERE id=?", (vid_id,))
            return {"ok": True, "message": "Approved & Posted!"}
        elif req.action == "approve_schedule":
            slot = next_open_slot_ist()
            conn.execute("UPDATE videos SET status='SCHEDULED', scheduled_for=? WHERE id=?", (slot, vid_id))
            return {"ok": True, "message": f"Scheduled for {slot}!"}
        elif req.action == "posted":
            conn.execute("UPDATE videos SET status='POSTED', scheduled_for='Marked Posted' WHERE id=?", (vid_id,))
            return {"ok": True, "message": "Moved to Posted!"}
        elif req.action == "delete":
            conn.execute("DELETE FROM videos WHERE id=?", (vid_id,))
            return {"ok": True, "message": "Deleted!"}
        elif req.action == "regenerate":
            return trigger_pipeline(RunReq(url=row["source_url"]))
    raise HTTPException(status_code=400, detail="Unknown action")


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
        raise HTTPException(status_code=400, detail="TELEGRAM_BOT_TOKEN ya CHAT_ID set nahi hai!")
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": "✅ RaatKiDhun 3D Studio v2.0 — Telegram Live Connection 100% Working!"},
        timeout=12,
    )
    if r.ok:
        return {"ok": True, "message": "Telegram test message phone par bhej diya!"}
    raise HTTPException(status_code=500, detail="Telegram send failed")


@app.get("/api/insights")
def get_insights():
    ensure_extra_columns()
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) as c FROM videos").fetchone()["c"]
        pending = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='AWAITING_APPROVAL'").fetchone()["c"]
        sched = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='SCHEDULED'").fetchone()["c"]
        posted = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='POSTED'").fetchone()["c"]
    return {
        "total_videos": total, "pending": pending, "scheduled": sched, "posted": posted,
        "monetization": {"yt_subs": 0, "yt_subs_goal": 1000, "yt_views": 0, "yt_views_goal": 10000000, "fb_followers": 0, "fb_goal": 5000},
        "mood_balance": studio_settings["mood_balance"],
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "7860")))