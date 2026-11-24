import base64
import json
import os
import requests
from dotenv import load_dotenv

load_dotenv()


def _gh():
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or "").strip()
    if not token or not repo:
        return None, None
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, repo


def load_cloud_queue() -> tuple[list, str | None]:
    headers, repo = _gh()
    if not headers or not repo:
        return [], None
    r = requests.get(f"https://api.github.com/repos/{repo}/contents/queue.json", headers=headers, timeout=12)
    if r.status_code == 200:
        data = r.json()
        raw = base64.b64decode(data["content"]).decode("utf-8")
        return json.loads(raw), data["sha"]
    return [], None


def save_cloud_queue(items: list, sha: str | None = None, msg: str = "Sync RaatKiDhun cloud queue"):
    headers, repo = _gh()
    if not headers or not repo:
        return False
    if sha is None:
        _, sha = load_cloud_queue()
    body = {
        "message": msg,
        "content": base64.b64encode(json.dumps(items[-60:], indent=2).encode("utf-8")).decode("utf-8"),
    }
    if sha:
        body["sha"] = sha
    r = requests.put(f"https://api.github.com/repos/{repo}/contents/queue.json", headers=headers, json=body, timeout=15)
    return r.status_code in (200, 201)


def append_to_cloud_queue(record: dict):
    try:
        items, sha = load_cloud_queue()
        record["id"] = max((x.get("id", 0) for x in items), default=100) + 1
        items.insert(0, record)
        save_cloud_queue(items, sha, f"Add video: {record.get('song_title', '')[:40]}")
    except Exception as e:
        print(f"      [Cloud Queue Warning] {e}")