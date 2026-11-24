import os
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

load_dotenv()


def _get_youtube_service():
    client_id = (os.getenv("YOUTUBE_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("YOUTUBE_CLIENT_SECRET") or "").strip()
    refresh_token = (os.getenv("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("YouTube API secrets (.env / GitHub Secrets) missing hain!")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=[
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ],
    )
    return build("youtube", "v3", credentials=creds)


def get_channel_stats() -> dict:
    """Live YouTube Subscribers aur Total Views fetch karta hai (Insights Dashboard ke liye)."""
    yt = _get_youtube_service()
    res = yt.channels().list(part="snippet,statistics", mine=True).execute()
    items = res.get("items", [])
    if not items:
        return {"channel": "Not Found", "subscribers": 0, "views": 0, "videos": 0}
    info = items[0]
    stats = info.get("statistics", {})
    return {
        "channel": info.get("snippet", {}).get("title", "RaatKiDhun"),
        "subscribers": int(stats.get("subscriberCount", 0)),
        "views": int(stats.get("viewCount", 0)),
        "videos": int(stats.get("videoCount", 0)),
    }


def upload_youtube_short(video_path: Path, title: str, description: str, tags: list[str], privacy: str = "public") -> dict:
    """MP4 ko automatically RaatKiDhun YouTube Shorts par SEO metadata ke saath upload karta hai."""
    yt = _get_youtube_service()
    clean_title = title.strip()[:95]
    if "#shorts" not in clean_title.lower():
        clean_title = (clean_title[:86] + " #shorts").strip()

    body = {
        "snippet": {
            "title": clean_title,
            "description": description[:4500],
            "tags": [t.replace("#", "").strip() for t in (tags or [])][:15],
            "categoryId": "10",  # Music
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = req.execute()
    vid_id = resp.get("id", "")
    return {"video_id": vid_id, "url": f"https://youtube.com/shorts/{vid_id}"}


if __name__ == "__main__":
    print("Checking YouTube API Live Connection...")
    print(get_channel_stats())