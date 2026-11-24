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


def check_meta_connection() -> dict:
    """Facebook Page aur Instagram Business account ka live connection verify karta hai."""
    token, fb_page, ig_id = _meta_creds()
    out = {}
    if fb_page:
        r = requests.get(f"{GRAPH}/{fb_page}", params={"fields": "id,name,followers_count", "access_token": token}, timeout=15)
        out["facebook"] = r.json()
    if ig_id:
        r = requests.get(f"{GRAPH}/{ig_id}", params={"fields": "id,username,followers_count", "access_token": token}, timeout=15)
        out["instagram"] = r.json()
    return out


def upload_facebook_reel(video_path: Path, caption: str) -> dict:
    """3-Step Direct Resumable Upload — bina kisi external storage ke Facebook Page Reel post karta hai."""
    token, fb_page, _ = _meta_creds()
    if not fb_page:
        raise RuntimeError("FB_PAGE_ID missing hai!")

    file_size = video_path.stat().st_size
    # Step 1: Initialize upload session
    init_r = requests.post(
        f"{GRAPH}/{fb_page}/video_reels",
        data={"upload_phase": "start", "access_token": token},
        timeout=20,
    ).json()
    video_id = init_r.get("video_id")
    upload_url = init_r.get("upload_url")
    if not video_id or not upload_url:
        raise RuntimeError(f"FB Reel init failed: {init_r}")

    # Step 2: Upload binary MP4 directly to Meta
    with open(video_path, "rb") as vf:
        up_r = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=vf,
            timeout=120,
        )
    up_r.raise_for_status()

    # Step 3: Publish Reel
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
    return {"video_id": video_id, "response": fin_r}


def upload_instagram_reel(video_path: Path, caption: str) -> dict:
    """Direct Resumable Upload — bina external URL ke Instagram Reels post karta hai."""
    token, _, ig_id = _meta_creds()
    if not ig_id:
        raise RuntimeError("IG_USER_ID missing hai!")

    file_size = video_path.stat().st_size
    # Step 1: Create resumable Reels container
    init_r = requests.post(
        f"{GRAPH}/{ig_id}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption[:2200],
            "access_token": token,
        },
        timeout=20,
    ).json()
    container_id = init_r.get("id")
    upload_uri = init_r.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v21.0/{container_id}"
    if not container_id:
        raise RuntimeError(f"IG Reel container failed: {init_r}")

    # Step 2: Upload MP4 directly
    with open(video_path, "rb") as vf:
        up_r = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=vf,
            timeout=120,
        )
    up_r.raise_for_status()

    # Step 3: Wait until Meta finishes processing container
    for _ in range(20):
        st = requests.get(
            f"{GRAPH}/{container_id}",
            params={"fields": "status_code", "access_token": token},
            timeout=15,
        ).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"IG processing error: {st}")
        time.sleep(5)

    # Step 4: Publish Reel
    pub_r = requests.post(
        f"{GRAPH}/{ig_id}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=30,
    ).json()
    return {"media_id": pub_r.get("id"), "response": pub_r}


if __name__ == "__main__":
    print("Checking Meta (FB + IG) Live Connection...")
    print(check_meta_connection())