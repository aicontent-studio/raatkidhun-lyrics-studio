import concurrent.futures
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

load_dotenv()

from modules.cloud_queue import (
    load_automation_config,
    load_cloud_queue,
    save_automation_config,
    save_cloud_queue,
)
from modules.telegram_notifier import delete_telegram_message

IST = timezone(timedelta(hours=5, minutes=30))
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DEFAULT_REPO = "aicontent-studio/raatkidhun-lyrics-studio"

app = FastAPI(title="RaatKiDhun Studio v5.0 Pro")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _gh_creds():
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or DEFAULT_REPO).strip()
    return token, repo


def _gh_headers(token: str):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _cancel_active_runs() -> int:
    token, repo = _gh_creds()
    if not token:
        return 0
    headers = _gh_headers(token)
    cancelled = 0
    for status in ("in_progress", "queued"):
        try:
            r = requests.get(
                f"https://api.github.com/repos/{repo}/actions/runs?status={status}&per_page=10",
                headers=headers,
                timeout=12,
            )
            if r.ok:
                for run in r.json().get("workflow_runs", []):
                    run_id = run.get("id")
                    cr = requests.post(
                        f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/cancel",
                        headers=headers,
                        timeout=10,
                    )
                    if cr.status_code in (200, 202):
                        cancelled += 1
        except Exception:
            pass
    return cancelled


def _next_open_ist_slot(existing_items: list) -> str:
    taken = {
        str(item.get("scheduled_for", ""))[:16]
        for item in existing_items
        if item.get("status") == "scheduled" and item.get("scheduled_for")
    }
    now = datetime.now(IST)
    slot_hours = [6, 12, 18]  # 6:00 AM, 12:00 PM, 6:00 PM IST
    for day_offset in range(0, 14):
        day = (now + timedelta(days=day_offset)).date()
        for hr in slot_hours:
            candidate = datetime(day.year, day.month, day.day, hr, 0, tzinfo=IST)
            if candidate <= now + timedelta(minutes=10):
                continue
            key = candidate.isoformat()[:16]
            if key not in taken:
                return candidate.isoformat()
    return (now + timedelta(hours=6)).isoformat()


def _dispatch_workflow(workflow_file: str, inputs: dict | None = None) -> tuple[bool, str]:
    token, repo = _gh_creds()
    if not token:
        return False, "GITHUB_TOKEN missing in Vercel Environment Variables."
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_file}/dispatches"
    payload = {"ref": "main"}
    if inputs:
        payload["inputs"] = {k: str(v) for k, v in inputs.items() if v is not None}

    r = requests.post(url, headers=_gh_headers(token), json=payload, timeout=15)
    if r.status_code in (200, 201, 204):
        return True, "Cloud engine started."

    # Retry cleanly without inputs if GitHub returns 422 input mismatch
    if r.status_code == 422 and inputs:
        r2 = requests.post(url, headers=_gh_headers(token), json={"ref": "main"}, timeout=15)
        if r2.status_code in (200, 201, 204):
            return True, "Cloud engine started."
        return False, f"GitHub API {r2.status_code}: {r2.text[:200]}"

    if r.status_code in (401, 403):
        return (
            False,
            f"GitHub Token permission error ({r.status_code}). Vercel me GITHUB_TOKEN ko 'repo' + 'workflow' scope ke saath update karo.",
        )
    if r.status_code == 404:
        return (
            False,
            f"Workflow '{workflow_file}' not found in '{repo}'. Check GITHUB_REPO in Vercel Env.",
        )
    return False, f"GitHub API {r.status_code}: {r.text[:200]}"


class GenerateRequest(BaseModel):
    category: str = "auto"
    content_mode: str = "monetize_safe"
    custom_url: str = ""


class ActionRequest(BaseModel):
    action: str


class MasterToggleRequest(BaseModel):
    paused: bool | None = None
    reason: str = ""


@app.get("/", response_class=HTMLResponse)
def serve_home():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return HTMLResponse("<h1>RaatKiDhun Studio</h1><p>static/index.html not found.</p>")


@app.get("/api/health")
def api_health():
    token, repo = _gh_creds()
    master_cfg, _ = load_automation_config()
    return {
        "ok": True,
        "repo": repo,
        "github_connected": bool(token),
        "telegram_connected": bool(os.getenv("TELEGRAM_BOT_TOKEN")),
        "youtube_connected": bool(
            os.getenv("YOUTUBE_CLIENT_ID")
            and os.getenv("YOUTUBE_CLIENT_SECRET")
            and os.getenv("YOUTUBE_REFRESH_TOKEN")
        ),
        "meta_connected": bool(os.getenv("META_ACCESS_TOKEN")),
        "master_paused": bool(master_cfg.get("paused", False)),
        "mode": "v5.0 Pro — 100% Monetize-Safe Original",
    }


@app.get("/api/master-status")
def get_master_status():
    cfg, _ = load_automation_config()
    return {
        "ok": True,
        "paused": bool(cfg.get("paused", False)),
        "config": cfg,
    }


@app.post("/api/master-toggle")
def toggle_master_stop(req: MasterToggleRequest | None = None):
    token, _ = _gh_creds()
    if not token:
        raise HTTPException(status_code=400, detail="GITHUB_TOKEN missing in Vercel Env.")

    current_cfg, _ = load_automation_config()
    current_paused = bool(current_cfg.get("paused", False))
    target_paused = (not current_paused) if (req is None or req.paused is None) else bool(req.paused)
    reason = (req.reason.strip() if (req and req.reason) else "")

    ok, new_cfg = save_automation_config(target_paused, reason=reason)
    if not ok:
        raise HTTPException(
            status_code=500,
            detail="Could not save automation_config.json to GitHub. Check GITHUB_TOKEN 'repo' write permission.",
        )

    cancelled = _cancel_active_runs() if target_paused else 0
    msg = (
        f"Master ALWAYS-STOP ON! Saare scheduled auto-generation aur auto-posting ruk gaye hain ({cancelled} active run cancel kiye)."
        if target_paused
        else "Automation RESUMED! Scheduled video generation aur auto-posting dobara active ho gayi hai."
    )
    return {
        "ok": True,
        "paused": target_paused,
        "cancelled": cancelled,
        "config": new_cfg,
        "message": msg,
    }


@app.post("/api/queue/clean-scheduled")
def clean_scheduled_queue():
    items, sha = load_cloud_queue()
    items = items if isinstance(items, list) else []
    scheduled_items = [it for it in items if str(it.get("status", "")).lower() == "scheduled"]
    if not scheduled_items:
        return {"ok": True, "removed": 0, "message": "Koi old scheduled reel nahi mili."}

    remaining = [it for it in items if str(it.get("status", "")).lower() != "scheduled"]
    ok = save_cloud_queue(remaining, sha, msg=f"Clear {len(scheduled_items)} old scheduled reels")
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to update queue.json on GitHub.")

    # Best-effort cleanup of Telegram preview messages for cleared items
    for it in scheduled_items[:20]:
        msg_id = it.get("telegram_message_id")
        if msg_id:
            try:
                delete_telegram_message(int(msg_id))
            except Exception:
                pass

    return {
        "ok": True,
        "removed": len(scheduled_items),
        "message": f"{len(scheduled_items)} old scheduled reels queue se clear kar di gayi hain.",
    }


@app.get("/api/queue")
def get_queue():
    try:
        items, sha = load_cloud_queue()
        items = items if isinstance(items, list) else []
        now_ist = datetime.now(IST)
        changed = False

        # Auto-promote pending videos older than 2 hours into next open IST scheduled slot
        for it in items:
            if str(it.get("status", "pending")).lower() == "pending":
                created_raw = it.get("auto_schedule_at") or it.get("created_at")
                if created_raw:
                    try:
                        dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=IST)
                        deadline = dt if it.get("auto_schedule_at") else (dt + timedelta(hours=2))
                        if now_ist >= deadline:
                            it["status"] = "scheduled"
                            it["scheduled_for"] = _next_open_ist_slot(items)
                            changed = True
                    except Exception:
                        pass

        if changed and sha:
            try:
                save_cloud_queue(items, sha, msg="Auto-schedule pending reels after 2 hours")
            except Exception:
                pass

        items_sorted = sorted(items, key=lambda x: str(x.get("created_at", "")), reverse=True)
        return {"ok": True, "items": items_sorted}
    except Exception as e:
        return JSONResponse(status_code=200, content={"ok": False, "items": [], "error": str(e)})


@app.post("/api/generate")
@app.post("/api/trigger")
def trigger_pipeline(req: GenerateRequest | None = None):
    category = (req.category if req else "auto") or "auto"
    ok, msg = _dispatch_workflow(
        "daily_lyrics.yml",
        {"category": category, "content_mode": "monetize_safe", "force_run": "true"},
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "category": category, "mode": "monetize_safe"}


@app.post("/api/stop")
def stop_cloud_runs():
    token, _ = _gh_creds()
    if not token:
        raise HTTPException(status_code=400, detail="GITHUB_TOKEN missing in Vercel Env.")
    cancelled = _cancel_active_runs()
    return {"ok": True, "cancelled": cancelled, "message": f"Stopped {cancelled} active cloud run(s)."}


@app.get("/api/pipeline/status")
def pipeline_status():
    token, repo = _gh_creds()
    now_ist = datetime.now(IST)
    gen_slots = [5, 8, 11, 14, 17, 20]
    post_slots = [6, 12, 18]

    def _next_slot_label(hours):
        for hr in hours:
            dt = now_ist.replace(hour=hr, minute=0, second=0, microsecond=0)
            if dt > now_ist:
                return dt.strftime("%I:%M %p IST")
        return f"Tomorrow {hours[0]}:00 AM IST"

    master_cfg, _ = load_automation_config()
    master_paused = bool(master_cfg.get("paused", False))

    schedule_info = {
        "now_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
        "next_gen": "PAUSED" if master_paused else _next_slot_label(gen_slots),
        "next_post": "PAUSED" if master_paused else _next_slot_label(post_slots),
        "gen_slots": ["5:00 AM", "8:00 AM", "11:00 AM", "2:00 PM", "5:00 PM", "8:00 PM"],
        "post_slots": ["6:00 AM", "12:00 PM", "6:00 PM"],
    }

    if not token:
        return {
            "ok": False,
            "active": False,
            "step": 0,
            "schedule": schedule_info,
            "session_name": "Idle",
            "master_paused": master_paused,
            "master_config": master_cfg,
        }

    try:
        r = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs?per_page=5",
            headers=_gh_headers(token),
            timeout=10,
        )
        runs = r.json().get("workflow_runs", []) if r.ok else []
        latest = runs[0] if runs else None
        if not latest:
            return {
                "ok": True,
                "active": False,
                "step": 0,
                "schedule": schedule_info,
                "session_name": "Ready",
                "master_paused": master_paused,
                "master_config": master_cfg,
            }

        status = latest.get("status", "completed")
        conclusion = latest.get("conclusion")
        active = status in ("queued", "in_progress")
        step = 6 if (not active and conclusion == "success") else 0

        if active:
            created = latest.get("created_at", "")
            try:
                started = datetime.fromisoformat(created.replace("Z", "+00:00"))
                elapsed = max(0, (datetime.now(timezone.utc) - started).total_seconds())
                if elapsed < 15:
                    step = 1
                elif elapsed < 35:
                    step = 2
                elif elapsed < 60:
                    step = 3
                elif elapsed < 90:
                    step = 4
                else:
                    step = 5
            except Exception:
                step = 2

        return {
            "ok": True,
            "active": active,
            "status": status,
            "conclusion": conclusion,
            "step": step,
            "session_name": latest.get("name", "RaatKiDhun Engine"),
            "run_url": latest.get("html_url", ""),
            "schedule": schedule_info,
            "master_paused": master_paused,
            "master_config": master_cfg,
        }
    except Exception as e:
        return {
            "ok": False,
            "active": False,
            "step": 0,
            "schedule": schedule_info,
            "master_paused": master_paused,
            "master_config": master_cfg,
            "error": str(e),
        }


@app.post("/api/video/{video_id}/action")
def video_action(video_id: str, req: ActionRequest):
    action = req.action.strip().lower()
    items, sha = load_cloud_queue()
    items = items if isinstance(items, list) else []

    idx = next((i for i, it in enumerate(items) if str(it.get("id")) == str(video_id)), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Video not found in queue.")

    item = items[idx]

    if action == "post":
        item["status"] = "posting"
        save_cloud_queue(items, sha, msg=f"Approve & Post video {video_id}")
        ok, msg = _dispatch_workflow("daily_poster.yml", {"target_video_id": str(video_id)})
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "message": "Posting to YouTube, Instagram & Facebook now!"}

    if action == "schedule":
        slot = _next_open_ist_slot(items)
        item["status"] = "scheduled"
        item["scheduled_for"] = slot
        save_cloud_queue(items, sha, msg=f"Schedule video {video_id} for {slot}")
        pretty = datetime.fromisoformat(slot).strftime("%d %b, %I:%M %p IST")
        return {"ok": True, "message": f"Scheduled for {pretty}", "scheduled_for": slot}

    if action == "delete":
        msg_id = item.get("telegram_message_id")
        items.pop(idx)
        save_cloud_queue(items, sha, msg=f"Delete video {video_id}")
        if msg_id:
            try:
                delete_telegram_message(int(msg_id))
            except Exception:
                pass
        return {"ok": True, "message": "Video deleted from queue & Telegram preview cleaned."}

    if action == "regenerate":
        cat = item.get("category") or "auto"
        msg_id = item.get("telegram_message_id")
        items.pop(idx)
        save_cloud_queue(items, sha, msg=f"Regenerate replacing video {video_id}")
        if msg_id:
            try:
                delete_telegram_message(int(msg_id))
            except Exception:
                pass
        ok, msg = _dispatch_workflow(
            "daily_lyrics.yml",
            {"category": cat, "content_mode": "monetize_safe", "force_run": "true"},
        )
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "message": "Fresh Monetize-Safe reel generation started!"}

    if action == "posted":
        item["status"] = "posted"
        save_cloud_queue(items, sha, msg=f"Mark video {video_id} posted")
        return {"ok": True, "message": "Marked as Posted."}

    raise HTTPException(status_code=400, detail=f"Unknown action: {action}")


@app.get("/api/media/{file_id}")
def stream_telegram_media(file_id: str, request: Request):
    bot_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not bot_token:
        raise HTTPException(status_code=500, detail="TELEGRAM_BOT_TOKEN not configured.")
    info = requests.get(
        f"https://api.telegram.org/bot{bot_token}/getFile",
        params={"file_id": file_id},
        timeout=12,
    )
    if not info.ok or not info.json().get("ok"):
        raise HTTPException(status_code=404, detail="Video file not found on Telegram.")

    file_path = info.json()["result"]["file_path"]
    tg_url = f"https://api.telegram.org/file/bot{bot_token}/{file_path}"

    headers = {}
    if "range" in request.headers:
        headers["Range"] = request.headers["range"]

    upstream = requests.get(tg_url, headers=headers, stream=True, timeout=30)
    resp_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=3600",
    }
    for h in ("Content-Length", "Content-Range"):
        if h in upstream.headers:
            resp_headers[h] = upstream.headers[h]

    return StreamingResponse(
        upstream.iter_content(chunk_size=131072),
        status_code=upstream.status_code,
        media_type="video/mp4",
        headers=resp_headers,
    )


# ============================================================
# REAL LIVE INSIGHTS ENGINE (YouTube + Instagram + Facebook)
# ============================================================

def _fetch_youtube_insights() -> dict:
    cid = (os.getenv("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (os.getenv("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (os.getenv("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        return {"connected": False, "error": "YouTube credentials missing in Vercel Env."}

    try:
        tok_r = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": cid,
                "client_secret": csec,
                "refresh_token": rtok,
                "grant_type": "refresh_token",
            },
            timeout=12,
        )
        if not tok_r.ok:
            return {"connected": False, "error": f"YouTube OAuth error: {tok_r.text[:160]}"}
        access_token = tok_r.json().get("access_token")
        headers = {"Authorization": f"Bearer {access_token}"}

        ch_r = requests.get(
            "https://www.googleapis.com/youtube/v3/channels",
            params={"part": "snippet,statistics,contentDetails", "mine": "true"},
            headers=headers,
            timeout=12,
        )
        items = ch_r.json().get("items", []) if ch_r.ok else []
        if not items:
            return {"connected": False, "error": "No YouTube channel found for this OAuth account."}

        ch = items[0]
        snippet = ch.get("snippet", {})
        stats = ch.get("statistics", {})
        subs = int(stats.get("subscriberCount", 0))
        total_views = int(stats.get("viewCount", 0))
        video_count = int(stats.get("videoCount", 0))
        uploads_pl = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")

        videos = []
        if uploads_pl:
            pl_r = requests.get(
                "https://www.googleapis.com/youtube/v3/playlistItems",
                params={"part": "contentDetails", "playlistId": uploads_pl, "maxResults": 10},
                headers=headers,
                timeout=12,
            )
            vids = [
                it["contentDetails"]["videoId"]
                for it in (pl_r.json().get("items", []) if pl_r.ok else [])
                if it.get("contentDetails", {}).get("videoId")
            ]
            if vids:
                v_r = requests.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={"part": "snippet,statistics", "id": ",".join(vids)},
                    headers=headers,
                    timeout=12,
                )
                for v in (v_r.json().get("items", []) if v_r.ok else []):
                    vs = v.get("statistics", {})
                    sn = v.get("snippet", {})
                    vw = int(vs.get("viewCount", 0))
                    lk = int(vs.get("likeCount", 0))
                    cm = int(vs.get("commentCount", 0))
                    eng = round(((lk + cm) / vw) * 100, 2) if vw > 0 else 0.0
                    videos.append({
                        "id": v["id"],
                        "title": sn.get("title", "Untitled"),
                        "published_at": sn.get("publishedAt", "")[:10],
                        "thumbnail": sn.get("thumbnails", {}).get("medium", {}).get("url", ""),
                        "views": vw,
                        "likes": lk,
                        "comments": cm,
                        "engagement": eng,
                        "url": f"https://youtube.com/shorts/{v['id']}",
                    })

        recent_views = sum(v["views"] for v in videos)
        recent_likes = sum(v["likes"] for v in videos)
        recent_comments = sum(v["comments"] for v in videos)
        avg_views = round(total_views / video_count, 1) if video_count > 0 else 0
        avg_eng = round(sum(v["engagement"] for v in videos) / len(videos), 2) if videos else 0.0

        return {
            "connected": True,
            "name": snippet.get("title", "RaatKiDhun"),
            "avatar": snippet.get("thumbnails", {}).get("default", {}).get("url", ""),
            "subscribers": subs,
            "total_views": total_views,
            "video_count": video_count,
            "avg_views": avg_views,
            "recent_views": recent_views,
            "recent_likes": recent_likes,
            "recent_comments": recent_comments,
            "avg_engagement": avg_eng,
            "monetization": {
                "subs_current": subs,
                "subs_target": 1000,
                "subs_pct": min(100, round((subs / 1000) * 100, 2)),
                "views_current": total_views,
                "views_target": 10000000,
                "views_pct": min(100, round((total_views / 10000000) * 100, 3)),
            },
            "videos": videos,
        }
    except Exception as e:
        return {"connected": False, "error": str(e)}


def _fetch_instagram_insights() -> dict:
    token = (os.getenv("META_ACCESS_TOKEN") or "").strip()
    ig_id = (os.getenv("IG_USER_ID") or "").strip()
    if not (token and ig_id):
        return {"connected": False, "error": "META_ACCESS_TOKEN or IG_USER_ID missing in Vercel Env."}

    try:
        prof_r = requests.get(
            f"https://graph.facebook.com/v21.0/{ig_id}",
            params={
                "fields": "username,name,followers_count,follows_count,media_count,profile_picture_url",
                "access_token": token,
            },
            timeout=12,
        )
        prof = prof_r.json()
        if "error" in prof:
            return {"connected": False, "error": prof["error"].get("message", "Meta API error")}

        media_r = requests.get(
            f"https://graph.facebook.com/v21.0/{ig_id}/media",
            params={
                "fields": "id,caption,media_type,media_product_type,timestamp,permalink,thumbnail_url,like_count,comments_count",
                "limit": 10,
                "access_token": token,
            },
            timeout=12,
        )
        raw_media = media_r.json().get("data", []) if media_r.ok else []

        videos = []
        for m in raw_media:
            mid = m["id"]
            views = 0
            reach = 0
            saved = 0
            shares = 0
            for metric_set in ("views,reach,saved,shares", "plays,reach,saved,shares"):
                try:
                    ir = requests.get(
                        f"https://graph.facebook.com/v21.0/{mid}/insights",
                        params={"metric": metric_set, "access_token": token},
                        timeout=6,
                    )
                    if ir.ok and "data" in ir.json():
                        for entry in ir.json()["data"]:
                            name = entry.get("name")
                            val = (entry.get("values") or [{}])[0].get("value", 0)
                            if name in ("views", "plays"):
                                views = int(val or 0)
                            elif name == "reach":
                                reach = int(val or 0)
                            elif name == "saved":
                                saved = int(val or 0)
                            elif name == "shares":
                                shares = int(val or 0)
                        break
                except Exception:
                    pass

            lk = int(m.get("like_count", 0))
            cm = int(m.get("comments_count", 0))
            denom = views or reach or 0
            eng = round(((lk + cm + saved + shares) / denom) * 100, 2) if denom > 0 else 0.0
            cap = (m.get("caption") or "Instagram Reel").split("\n")[0][:70]
            videos.append({
                "id": mid,
                "title": cap,
                "published_at": (m.get("timestamp") or "")[:10],
                "thumbnail": m.get("thumbnail_url", ""),
                "views": views,
                "reach": reach,
                "likes": lk,
                "comments": cm,
                "saved": saved,
                "shares": shares,
                "engagement": eng,
                "url": m.get("permalink", ""),
            })

        total_views = sum(v["views"] for v in videos)
        total_reach = sum(v["reach"] for v in videos)
        total_likes = sum(v["likes"] for v in videos)
        total_comments = sum(v["comments"] for v in videos)
        avg_eng = round(sum(v["engagement"] for v in videos) / len(videos), 2) if videos else 0.0

        return {
            "connected": True,
            "name": prof.get("username") or prof.get("name") or "Instagram",
            "avatar": prof.get("profile_picture_url", ""),
            "followers": int(prof.get("followers_count", 0)),
            "following": int(prof.get("follows_count", 0)),
            "media_count": int(prof.get("media_count", 0)),
            "recent_views": total_views,
            "recent_reach": total_reach,
            "recent_likes": total_likes,
            "recent_comments": total_comments,
            "avg_engagement": avg_eng,
            "videos": videos,
        }
    except Exception as e:
        return {"connected": False, "error": str(e)}


def _fetch_facebook_insights() -> dict:
    token = (os.getenv("META_ACCESS_TOKEN") or "").strip()
    fb_id = (os.getenv("FB_PAGE_ID") or "").strip()
    if not (token and fb_id):
        return {"connected": False, "error": "META_ACCESS_TOKEN or FB_PAGE_ID missing in Vercel Env."}

    try:
        pg_r = requests.get(
            f"https://graph.facebook.com/v21.0/{fb_id}",
            params={"fields": "name,followers_count,fan_count,picture{url}", "access_token": token},
            timeout=12,
        )
        pg = pg_r.json()
        if "error" in pg:
            return {"connected": False, "error": pg["error"].get("message", "Facebook API error")}

        vid_r = requests.get(
            f"https://graph.facebook.com/v21.0/{fb_id}/videos",
            params={
                "fields": "id,title,description,created_time,permalink_url,views,likes.summary(true),comments.summary(true),thumbnails",
                "limit": 10,
                "access_token": token,
            },
            timeout=12,
        )
        raw_vids = vid_r.json().get("data", []) if vid_r.ok else []

        videos = []
        for v in raw_vids:
            vw = int(v.get("views", 0) or 0)
            lk = int(v.get("likes", {}).get("summary", {}).get("total_count", 0) or 0)
            cm = int(v.get("comments", {}).get("summary", {}).get("total_count", 0) or 0)
            eng = round(((lk + cm) / vw) * 100, 2) if vw > 0 else 0.0
            title = (v.get("title") or v.get("description") or "Facebook Reel").split("\n")[0][:70]
            thumbs = v.get("thumbnails", {}).get("data", [])
            thumb_url = thumbs[0].get("uri", "") if thumbs else ""
            perm = v.get("permalink_url", "")
            full_url = perm if perm.startswith("http") else (f"https://facebook.com{perm}" if perm else "")
            videos.append({
                "id": v["id"],
                "title": title,
                "published_at": (v.get("created_time") or "")[:10],
                "thumbnail": thumb_url,
                "views": vw,
                "likes": lk,
                "comments": cm,
                "engagement": eng,
                "url": full_url,
            })

        total_views = sum(v["views"] for v in videos)
        total_likes = sum(v["likes"] for v in videos)
        total_comments = sum(v["comments"] for v in videos)
        avg_eng = round(sum(v["engagement"] for v in videos) / len(videos), 2) if videos else 0.0

        return {
            "connected": True,
            "name": pg.get("name", "Lyrics & Lofi"),
            "avatar": pg.get("picture", {}).get("data", {}).get("url", ""),
            "followers": int(pg.get("followers_count", 0) or 0),
            "fans": int(pg.get("fan_count", 0) or 0),
            "video_count": len(videos),
            "recent_views": total_views,
            "recent_likes": total_likes,
            "recent_comments": total_comments,
            "avg_engagement": avg_eng,
            "videos": videos,
        }
    except Exception as e:
        return {"connected": False, "error": str(e)}


@app.get("/api/insights")
def get_live_insights():
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_yt = pool.submit(_fetch_youtube_insights)
        f_ig = pool.submit(_fetch_instagram_insights)
        f_fb = pool.submit(_fetch_facebook_insights)
        yt = f_yt.result()
        ig = f_ig.result()
        fb = f_fb.result()

    total_audience = (
        (yt.get("subscribers", 0) if yt.get("connected") else 0)
        + (ig.get("followers", 0) if ig.get("connected") else 0)
        + (fb.get("followers", 0) if fb.get("connected") else 0)
    )
    total_views = (
        (yt.get("total_views", 0) if yt.get("connected") else 0)
        + (ig.get("recent_views", 0) if ig.get("connected") else 0)
        + (fb.get("recent_views", 0) if fb.get("connected") else 0)
    )
    total_videos = (
        (yt.get("video_count", 0) if yt.get("connected") else 0)
        + (ig.get("media_count", 0) if ig.get("connected") else 0)
        + (fb.get("video_count", 0) if fb.get("connected") else 0)
    )

    return {
        "ok": True,
        "updated_at": datetime.now(IST).strftime("%d %b %Y, %I:%M:%S %p IST"),
        "overview": {
            "total_audience": total_audience,
            "total_views": total_views,
            "total_videos": total_videos,
        },
        "youtube": yt,
        "instagram": ig,
        "facebook": fb,
    }