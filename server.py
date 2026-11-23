import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from database import init_db, get_conn, BASE_DIR

IST = timezone(timedelta(hours=5, minutes=30))
POST_HOURS_IST = [6, 12, 18]  # 06:00 AM, 12:00 PM, 06:00 PM IST
IS_VERCEL = bool(os.getenv("VERCEL"))

app = FastAPI(title="RaatKiDhun 3D Lyric Studio")
STATIC_DIR = Path(__file__).resolve().parent / "static"
OUTPUT_DIR = Path("/tmp/output") if IS_VERCEL else (BASE_DIR / "output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

app.mount("/media", StaticFiles(directory=str(OUTPUT_DIR)), name="media")

pipeline_state = {"running": False, "step": 0, "message": "Idle", "last_error": None}


def ensure_extra_columns():
    init_db()
    with get_conn() as conn:
        for col in ["seo_json TEXT", "thumb_path TEXT", "pov_hook TEXT", "scheduled_for TEXT"]:
            try:
                conn.execute(f"ALTER TABLE videos ADD COLUMN {col}")
            except Exception:
                pass


def trigger_github_workflow() -> bool:
    """Cloud mode: FFmpeg server par nahi chalata — seedha GitHub Actions trigger karta hai (0 MB RAM!)."""
    gh_token = (os.getenv("GITHUB_TOKEN") or "").strip()
    gh_repo = (os.getenv("GITHUB_REPO") or "").strip()
    if not gh_token or not gh_repo:
        return False
    r = requests.post(
        f"https://api.github.com/repos/{gh_repo}/actions/workflows/daily_lyrics.yml/dispatches",
        headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
        json={"ref": "main"},
        timeout=15,
    )
    return r.status_code in (200, 201, 204)


def next_open_slot_ist() -> str:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT scheduled_for FROM videos WHERE status = 'SCHEDULED' AND scheduled_for IS NOT NULL"
        ).fetchall()
    taken = {r["scheduled_for"] for r in rows}

    now = datetime.now(IST)
    for day_offset in range(0, 30):
        day = (now + timedelta(days=day_offset)).date()
        for hr in POST_HOURS_IST:
            slot_dt = datetime(day.year, day.month, day.day, hr, 0, tzinfo=IST)
            if slot_dt <= now + timedelta(minutes=5):
                continue
            slot_str = slot_dt.strftime("%Y-%m-%d %I:%M %p IST")
            if slot_str not in taken:
                return slot_str
    return (now + timedelta(hours=6)).strftime("%Y-%m-%d %I:%M %p IST")


def check_two_hour_auto_schedule():
    ensure_extra_columns()
    now_utc = datetime.utcnow()
    with get_conn() as conn:
        pending = conn.execute(
            "SELECT id, created_at FROM videos WHERE status = 'AWAITING_APPROVAL'"
        ).fetchall()
        for row in pending:
            try:
                created = datetime.fromisoformat(row["created_at"])
                if (now_utc - created).total_seconds() >= 7200:
                    slot = next_open_slot_ist()
                    conn.execute(
                        "UPDATE videos SET status = 'SCHEDULED', scheduled_for = ? WHERE id = ?",
                        (slot, row["id"])
                    )
            except Exception:
                pass


@app.get("/")
def home():
    return FileResponse(str(STATIC_DIR / "index.html"))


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
        items.append(d)
    return {"videos": items}


@app.get("/api/status")
def get_status():
    return pipeline_state


class RunReq(BaseModel):
    url: str | None = None


@app.post("/api/run")
def trigger_pipeline(req: RunReq):
    if trigger_github_workflow():
        return {"ok": True, "message": "GitHub Cloud Pipeline Triggered! (Video 2-3 min me Telegram par aayegi)"}

    if IS_VERCEL:
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN ya GITHUB_REPO Vercel Env Variables me missing hai!")

    if pipeline_state["running"]:
        raise HTTPException(status_code=409, detail="Pipeline already running!")

    def _job():
        from main import run_pipeline
        from modules.telegram_notifier import send_error_alert
        pipeline_state.update({"running": True, "step": 1, "message": "Scanning viral songs...", "last_error": None})
        try:
            run_pipeline(req.url.strip() if req.url else None)
            pipeline_state.update({"running": False, "step": 6, "message": "Video Ready & Sent to Telegram!"})
        except Exception as e:
            pipeline_state.update({"running": False, "step": 0, "message": "Failed", "last_error": str(e)})
            send_error_alert("WEB_DASHBOARD_RUN", str(e))

    threading.Thread(target=_job, daemon=True).start()
    return {"ok": True, "message": "3D Pipeline Started!"}


class ActionReq(BaseModel):
    action: str


@app.post("/api/videos/{vid_id}/action")
def video_action(vid_id: int, req: ActionReq):
    ensure_extra_columns()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (vid_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Video not found")

        if req.action == "approve_post":
            conn.execute("UPDATE videos SET status = 'POSTED', scheduled_for = 'Posted Now' WHERE id = ?", (vid_id,))
            return {"ok": True, "message": "Approved & Posted!"}
        elif req.action == "approve_schedule":
            slot = next_open_slot_ist()
            conn.execute("UPDATE videos SET status = 'SCHEDULED', scheduled_for = ? WHERE id = ?", (slot, vid_id))
            return {"ok": True, "message": f"Scheduled for {slot}!"}
        elif req.action == "posted":
            conn.execute("UPDATE videos SET status = 'POSTED', scheduled_for = 'Marked Posted' WHERE id = ?", (vid_id,))
            return {"ok": True, "message": "Marked as Posted!"}
        elif req.action == "delete":
            mp4 = Path(row["output_path"] or "")
            if mp4.exists():
                try:
                    mp4.unlink()
                except Exception:
                    pass
            conn.execute("DELETE FROM videos WHERE id = ?", (vid_id,))
            return {"ok": True, "message": "Video Deleted!"}
        elif req.action == "regenerate":
            if trigger_github_workflow():
                return {"ok": True, "message": "Regenerate triggered on GitHub Cloud!"}
            from main import run_pipeline
            threading.Thread(target=run_pipeline, args=(row["source_url"],), daemon=True).start()
            return {"ok": True, "message": "Regenerating fresh version!"}

    raise HTTPException(status_code=400, detail="Unknown action")


@app.get("/api/insights")
def get_insights():
    ensure_extra_columns()
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) as c FROM videos").fetchone()["c"]
        pending = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='AWAITING_APPROVAL'").fetchone()["c"]
        sched = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='SCHEDULED'").fetchone()["c"]
        posted = conn.execute("SELECT COUNT(*) as c FROM videos WHERE status='POSTED'").fetchone()["c"]
    return {"total_videos": total, "pending": pending, "scheduled": sched, "posted": posted}


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7860"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)