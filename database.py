import os
import sqlite3
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(os.getenv("BASE_DIR", ".")).resolve()
DB_PATH = BASE_DIR / "app.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                song_title TEXT NOT NULL,
                source_url TEXT UNIQUE,
                mood TEXT,
                typography_style TEXT,
                hook_start REAL,
                hook_end REAL,
                lyrics_text TEXT,
                anime_prompts TEXT,
                video_mode_used TEXT,
                output_path TEXT,
                status TEXT DEFAULT 'PENDING',
                error_log TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS analytics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL,
                platform TEXT NOT NULL,
                views INTEGER DEFAULT 0,
                retention_pct REAL DEFAULT 0.0,
                likes INTEGER DEFAULT 0,
                shares INTEGER DEFAULT 0,
                checked_at TEXT NOT NULL,
                FOREIGN KEY (video_id) REFERENCES videos(id)
            );
        """)
    print(f"Database Ready! Path: {DB_PATH}")


def log_video(song_title, source_url, mood, typography_style, hook_start, hook_end,
              lyrics_text, anime_prompts, video_mode_used, output_path, status="DONE", error_log=None):
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO videos (
                song_title, source_url, mood, typography_style, hook_start, hook_end,
                lyrics_text, anime_prompts, video_mode_used, output_path, status, error_log, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            song_title, source_url, mood, typography_style, hook_start, hook_end,
            lyrics_text, anime_prompts, video_mode_used, str(output_path), status, error_log,
            datetime.utcnow().isoformat()
        ))


def get_recent_styles(limit=3):
    """Pichle videos ke styles return karta hai taaki har video naye design me bane."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT typography_style FROM videos ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [r["typography_style"] for r in rows if r["typography_style"]]


if __name__ == "__main__":
    init_db()