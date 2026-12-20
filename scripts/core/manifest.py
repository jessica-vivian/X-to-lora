"""SQLite 采集中间状态（断点续传）与 manifest 落盘。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class StateDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS works (
                work_id TEXT PRIMARY KEY,
                status TEXT,
                source_type TEXT,
                files_json TEXT,
                errors_json TEXT,
                payload_json TEXT,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.conn.commit()

    def get(self, work_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT status, source_type, files_json, errors_json, payload_json FROM works WHERE work_id=?",
            (work_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "status": row[0],
            "source_type": row[1],
            "files": json.loads(row[2] or "[]"),
            "errors": json.loads(row[3] or "[]"),
            "payload": json.loads(row[4] or "{}"),
        }

    def put(self, work_id: str, *, status: str, source_type: str = "", files: list[str] | None = None,
            errors: list[str] | None = None, payload: dict[str, Any] | None = None) -> None:
        self.conn.execute(
            """INSERT INTO works(work_id, status, source_type, files_json, errors_json, payload_json, updated_at)
               VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(work_id) DO UPDATE SET
                 status=excluded.status, source_type=excluded.source_type,
                 files_json=excluded.files_json, errors_json=excluded.errors_json,
                 payload_json=excluded.payload_json, updated_at=CURRENT_TIMESTAMP""",
            (work_id, status, source_type, json.dumps(files or [], ensure_ascii=False),
             json.dumps(errors or [], ensure_ascii=False), json.dumps(payload or {}, ensure_ascii=False)),
        )
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass