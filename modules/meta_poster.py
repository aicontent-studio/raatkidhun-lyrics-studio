import os
import time
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv()
GRAPH = "https://graph.facebook.com/v21.0"


def _meta_creds():
    token = (os.getenv("META_ACCESS_TOKEN") or "").strip()
    fb_page = (os.getenv("FB_PAGE_ID") or "").strip()
    ig_id = (os.getenv("IG_USER_ID") or "").strip()
    if not token:
        raise RuntimeError("META_ACCESS_TOKEN missing hai!")
    return token, fb_page, ig_id


def _raise_if_meta_error(resp_json: dict, context: str):
    if not isinstance(resp_json, dict):
        raise RuntimeError(f"{context}: unexpected non-JSON response")
    if "error" in resp_json:
        err = resp_json["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        code = err.get("code", "") if isinstance(err, dict) else ""
        raise RuntimeError(f"{context} (code {code}): {msg}")


def check_meta_connection() -> dict:
    """Facebook Page aur Instagram Business account ka live connection verify karta hai."""
    token, fb_page, ig_id = _meta_creds()
    out = {}
    if fb_page:
        r = requests.get(
            f"{GRAPH}/{fb_page}",
            params={"fields": "id,name,followers_count", "access_token": token},
            timeout=15,
        )
        out["facebook"] = r.json()
    if ig_id:
        r = requests.get(
            f"{GRAPH}/{ig_id}",
            params={"fields": "id,username,followers_count", "access_token": token},
            timeout=15,
        )
        out["instagram"] = r.json()
    return out


def upload_facebook_reel(video_path: Path, caption: str) -> dict:
    """3-Step Direct Resumable Upload — strict error validation ke saath Facebook Page Reel post karta hai."""
    token, fb_page, _ = _meta_creds()
    if not fb_page:
        raise RuntimeError("FB_PAGE_ID missing hai!")

    file_size = video_path.stat().st_size
    init_r = requests.post(
        f"{GRAPH}/{fb_page}/video_reels",
        data={"upload_phase": "start", "access_token": token},
        timeout=20,
    ).json()
    _raise_if_meta_error(init_r, "FB Reel init failed")

    video_id = init_r.get("video_id")
    upload_url = init_r.get("upload_url")
    if not video_id or not upload_url:
        raise RuntimeError(f"FB Reel init missing video_id/upload_url: {init_r}")

    with open(video_path, "rb") as vf:
        video_bytes = vf.read()

    up_r = requests.post(
        upload_url,
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
        data=video_bytes,
        timeout=120,
    )
    if not up_r.ok:
        raise RuntimeError(f"FB binary upload failed ({up_r.status_code}): {up_r.text[:200]}")

    fin_r = requests.post(
        f"{GRAPH}/{fb_page}/video_reels",
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": caption[:2000],
            "access_token": token,
        },
        timeout=30,
    ).json()
    _raise_if_meta_error(fin_r, "FB Reel publish failed")
    if not (fin_r.get("success") or fin_r.get("post_id") or video_id):
        raise RuntimeError(f"FB Reel publish returned unconfirmed response: {fin_r}")

    return {"video_id": str(fin_r.get("post_id") or video_id), "response": fin_r}


def upload_instagram_reel(video_path: Path, caption: str) -> dict:
    """Direct Resumable Upload — strict error validation & retry ke saath Instagram Reels post karta hai."""
    token, _, ig_id = _meta_creds()
    if not ig_id:
        raise RuntimeError("IG_USER_ID missing hai!")

    file_size = video_path.stat().st_size
    init_r = requests.post(
        f"{GRAPH}/{ig_id}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=20,
    ).json()
    _raise_if_meta_error(init_r, "IG Reel container init failed")

    container_id = init_r.get("id")
    upload_uri = init_r.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v21.0/{container_id}"
    if not container_id:
        raise RuntimeError(f"IG Reel container ID missing: {init_r}")

    with open(video_path, "rb") as vf:
        video_bytes = vf.read()

    # Retry resumable upload up to 2 times with clean octet-stream header
    last_err = None
    for attempt in range(2):
        up_r = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=video_bytes,
            timeout=120,
        )
        if up_r.ok:
            last_err = None
            break
        last_err = f"IG binary upload failed ({up_r.status_code}): {up_r.text[:200]}"
        time.sleep(3)
    if last_err:
        raise RuntimeError(last_err)

    # Wait until Meta finishes processing container
    status_ok = False
    for _ in range(24):
        st = requests.get(
            f"{GRAPH}/{container_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=15,
        ).json()
        _raise_if_meta_error(st, "IG status poll failed")
        code = st.get("status_code")
        if code == "FINISHED":
            status_ok = True
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing failed: {st}")
        time.sleep(5)

    if not status_ok:
        raise RuntimeError(f"IG container {container_id} timed out before FINISHED")

    pub_r = requests.post(
        f"{GRAPH}/{ig_id}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=30,
    ).json()
    _raise_if_meta_error(pub_r, "IG media_publish failed")
    media_id = pub_r.get("id")
    if not media_id:
        raise RuntimeError(f"IG media_publish returned no id: {pub_r}")

    return {"media_id": str(media_id), "response": pub_r}


if __name__ == "__main__":
    print("Checking Meta (FB + IG) Live Connection...")
    print(check_meta_connection())