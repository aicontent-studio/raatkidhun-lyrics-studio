import base64
import json
import os
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv

load_dotenv()

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_REPO = "aicontent-studio/raatkidhun-lyrics-studio"
CONFIG_FILE = "automation_config.json"


def _gh():
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or DEFAULT_REPO).strip()
    if not token or not repo:
        return None, None
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }, repo


def _load_json_file(path: str, default):
    headers, repo = _gh()
    if not headers or not repo:
        return default, None
    try:
        r = requests.get(
            f"https://api.github.com/repos/{repo}/contents/{path}",
            headers=headers,
            timeout=12,
        )
        if r.status_code == 200:
            data = r.json()
            raw = base64.b64decode(data["content"]).decode("utf-8")
            return json.loads(raw), data.get("sha")
    except Exception as e:
        print(f"      [Cloud Load Warning:{path}] {e}")
    return default, None


def _save_json_file(path: str, payload_obj, sha: str | None = None, msg: str = "Sync cloud state") -> bool:
    headers, repo = _gh()
    if not headers or not repo:
        return False
    if sha is None:
        _, sha = _load_json_file(path, None)
    body = {
        "message": msg,
        "content": base64.b64encode(
            json.dumps(payload_obj, indent=2, ensure_ascii=False).encode("utf-8")
        ).decode("utf-8"),
    }
    if sha:
        body["sha"] = sha
    r = requests.put(
        f"https://api.github.com/repos/{repo}/contents/{path}",
        headers=headers,
        json=body,
        timeout=15,
    )
    return r.status_code in (200, 201)


def load_automation_config() -> tuple[dict, str | None]:
    default = {"paused": False, "updated_at": "", "reason": "Active"}
    cfg, sha = _load_json_file(CONFIG_FILE, default)
    if not isinstance(cfg, dict):
        cfg = default
    return cfg, sha


def save_automation_config(paused: bool, reason: str = "") -> tuple[bool, dict]:
    cfg, sha = load_automation_config()
    new_cfg = {
        "paused": bool(paused),
        "updated_at": datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST"),
        "reason": reason or ("Master Always-Stop Enabled" if paused else "Automation Active"),
    }
    ok = _save_json_file(
        CONFIG_FILE,
        new_cfg,
        sha=sha,
        msg="Pause RaatKiDhun automation (Master Stop)" if paused else "Resume RaatKiDhun automation",
    )
    return ok, new_cfg


def is_automation_paused() -> bool:
    cfg, _ = load_automation_config()
    return bool(cfg.get("paused", False))


def prune_queue_items(items: list, max_total: int = 60, max_posted: int = 12) -> list:
    """Keeps newest pending/scheduled items intact and caps old posted history so storage stays tiny."""
    active = [x for x in items if str(x.get("status", "")).lower() != "posted"]
    posted = [x for x in items if str(x.get("status", "")).lower() == "posted"]
    posted_trimmed = posted[:max_posted]
    combined = active[: max(1, max_total - len(posted_trimmed))] + posted_trimmed
    return combined[:max_total]


def load_cloud_queue() -> tuple[list, str | None]:
    items, sha = _load_json_file("queue.json", [])
    return (items if isinstance(items, list) else []), sha


def save_cloud_queue(items: list, sha: str | None = None, msg: str = "Sync RaatKiDhun cloud queue") -> bool:
    # FIXED: Keep NEWEST items (items[:60] via prune_queue_items), NOT items[-60:] which deleted new videos!
    cleaned = prune_queue_items(items if isinstance(items, list) else [], max_total=60, max_posted=12)
    return _save_json_file("queue.json", cleaned, sha=sha, msg=msg)


def append_to_cloud_queue(record: dict):
    try:
        items, sha = load_cloud_queue()
        record["id"] = max((int(x.get("id", 0)) for x in items if str(x.get("id", "")).isdigit()), default=100) + 1
        items.insert(0, record)
        save_cloud_queue(items, sha, f"Add video: {record.get('song_title', '')[:40]}")
    except Exception as e:
        print(f"      [Cloud Queue Warning] {e}")