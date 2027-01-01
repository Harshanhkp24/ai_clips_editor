from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from services.api.app.core.config import DB_PATH


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def initialize() -> None:
    with connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                source_path TEXT NOT NULL,
                duration REAL NOT NULL,
                width INTEGER,
                height INTEGER,
                fps TEXT,
                video_codec TEXT,
                audio_codec TEXT,
                status TEXT NOT NULL,
                settings_json TEXT NOT NULL,
                transcript_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                start_time REAL NOT NULL,
                end_time REAL NOT NULL,
                title TEXT NOT NULL,
                hook TEXT NOT NULL,
                summary TEXT NOT NULL,
                transcript TEXT NOT NULL,
                score_json TEXT NOT NULL,
                captions_srt TEXT NOT NULL DEFAULT '',
                rendered_path TEXT,
                status TEXT NOT NULL DEFAULT 'suggested'
            );
            CREATE INDEX IF NOT EXISTS clips_project_id_idx ON clips(project_id);
            CREATE TABLE IF NOT EXISTS project_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                step TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS project_logs_project_id_idx ON project_logs(project_id, id);
            """
        )


def insert_project(data: dict) -> None:
    with connection() as conn:
        conn.execute(
            """INSERT INTO projects(id,name,source_path,duration,width,height,fps,video_codec,audio_codec,status,settings_json,created_at,updated_at)
               VALUES(:id,:name,:source_path,:duration,:width,:height,:fps,:video_codec,:audio_codec,:status,:settings_json,:created_at,:updated_at)""",
            {**data, "settings_json": json.dumps(data["settings"], ensure_ascii=False)},
        )


def get_project(project_id: str) -> dict | None:
    with connection() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    return dict(row) if row else None


def list_projects() -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    return [dict(row) for row in rows]


def update_project(project_id: str, **fields) -> None:
    if not fields:
        return
    fields["updated_at"] = now_iso()
    assignments = ",".join(f"{key}=?" for key in fields)
    with connection() as conn:
        conn.execute(f"UPDATE projects SET {assignments} WHERE id=?", (*fields.values(), project_id))


def add_log(project_id: str, step: str, status: str, message: str) -> None:
    with connection() as conn:
        conn.execute(
            "INSERT INTO project_logs(project_id,step,status,message,created_at) VALUES(?,?,?,?,?)",
            (project_id, step, status, message, now_iso()),
        )


def get_logs(project_id: str) -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM project_logs WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
    return [dict(row) for row in rows]


def replace_clips(project_id: str, clips: list[dict]) -> None:
    with connection() as conn:
        conn.execute("DELETE FROM clips WHERE project_id=?", (project_id,))
        for clip in clips:
            conn.execute(
                """INSERT INTO clips(id,project_id,start_time,end_time,title,hook,summary,transcript,score_json,captions_srt,status)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (clip["id"], project_id, clip["start_time"], clip["end_time"], clip["title"], clip["hook"], clip["summary"], clip["transcript"], json.dumps(clip["score"]), clip["captions_srt"], "suggested"),
            )


def get_clips(project_id: str) -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM clips WHERE project_id=? ORDER BY start_time", (project_id,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["score"] = json.loads(item.pop("score_json"))
        result.append(item)
    return result


def get_clip(clip_id: str) -> dict | None:
    with connection() as conn:
        row = conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
    if row is None:
        return None
    item = dict(row)
    item["score"] = json.loads(item.pop("score_json"))
    return item


def update_clip_render(clip_id: str, rendered_path: str) -> None:
    with connection() as conn:
        conn.execute("UPDATE clips SET rendered_path=?,status='rendered' WHERE id=?", (rendered_path, clip_id))


def update_clip(clip_id: str, fields: dict) -> None:
    allowed = {"start_time", "end_time", "title", "status"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if not updates:
        return
    assignments = ",".join(f"{key}=?" for key in updates)
    with connection() as conn:
        conn.execute(f"UPDATE clips SET {assignments} WHERE id=?", (*updates.values(), clip_id))


def set_transcript(project_id: str, transcript: list[dict]) -> None:
    with connection() as conn:
        conn.execute("UPDATE projects SET transcript_json=?,updated_at=? WHERE id=?", (json.dumps(transcript, ensure_ascii=False), now_iso(), project_id))
