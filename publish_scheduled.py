import json
from pathlib import Path
from database import init_db, get_conn
from main import run_pipeline, ensure_extra_columns
from modules.auto_poster import publish_to_all_platforms


def run_scheduled_post():
    init_db()
    ensure_extra_columns()

    # Check if a local pre-rendered scheduled video exists; otherwise generate fresh viral video on cloud runner
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE status IN ('SCHEDULED', 'AWAITING_APPROVAL') ORDER BY id ASC LIMIT 1"
        ).fetchone()

    mp4_path = Path(row["output_path"]) if (row and row["output_path"]) else None
    if not row or not mp4_path or not mp4_path.exists():
        print("[Auto-Poster] Cloud runner fresh hai — generating fresh viral video now...")
        run_pipeline()
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM videos ORDER BY id DESC LIMIT 1").fetchone()
        mp4_path = Path(row["output_path"])

    seo_kit = json.loads(row["seo_json"] or "{}")
    print(f"[Auto-Poster] Publishing '{row['song_title']}' to YouTube + Instagram + Facebook...")
    results = publish_to_all_platforms(mp4_path, row["song_title"], seo_kit)

    # Agar kam se kam 1 platform par post ho gaya to POSTED mark karo, warna next slot me auto-shift rahega
    any_ok = any("Failed" not in str(v) for v in results.values())
    new_status = "POSTED" if any_ok else "SCHEDULED"
    with get_conn() as conn:
        conn.execute("UPDATE videos SET status = ?, scheduled_for = ? WHERE id = ?",
                     (new_status, "Posted via Auto-Pilot" if any_ok else "Auto-Shifted Next Slot", row["id"]))
    print(f"[Auto-Poster] Done! Status: {new_status} | Results: {results}")


if __name__ == "__main__":
    run_scheduled_post()