from contextlib import closing
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DEFAULT_NOTES_DB = "data/companion_notes.db"


class CompanionNotesStore:
    """伴看小窗观影笔记、问答记录与观看历史本地 SQLite 持久化存储"""

    def __init__(self, db_path: str = DEFAULT_NOTES_DB):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), check_same_thread=False)

    def _init_db(self):
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watch_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    media_title TEXT NOT NULL,
                    progress_label TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS companion_chats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    media_title TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    progress_label TEXT NOT NULL,
                    progress_seconds REAL NOT NULL DEFAULT 0,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    subs_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watch_sessions (
                    media_title TEXT PRIMARY KEY,
                    media_type TEXT NOT NULL,
                    last_progress_label TEXT NOT NULL,
                    last_progress_seconds REAL NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def add_note(self, media_title: str, progress_label: str, content: str) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO watch_notes (media_title, progress_label, content, created_at) VALUES (?, ?, ?, ?)",
                (media_title.strip(), progress_label.strip(), content.strip(), now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_notes(self, media_title: str | None = None) -> list[dict]:
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            if media_title:
                rows = conn.execute(
                    "SELECT id, media_title, progress_label, content, created_at "
                    "FROM watch_notes WHERE media_title = ? ORDER BY id DESC",
                    (media_title.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, media_title, progress_label, content, created_at "
                    "FROM watch_notes ORDER BY id DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_note(self, note_id: int):
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM watch_notes WHERE id = ?", (note_id,))
            conn.commit()

    def upsert_watch_session(
        self,
        media_title: str,
        media_type: str,
        progress_label: str,
        progress_seconds: float,
    ):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO watch_sessions (media_title, media_type, last_progress_label, last_progress_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(media_title) DO UPDATE SET
                    media_type = excluded.media_type,
                    last_progress_label = excluded.last_progress_label,
                    last_progress_seconds = excluded.last_progress_seconds,
                    updated_at = excluded.updated_at
                """,
                (media_title.strip(), media_type, progress_label.strip(), float(progress_seconds), now),
            )
            conn.commit()

    def add_chat_message(
        self,
        media_title: str,
        media_type: str,
        progress_label: str,
        progress_seconds: float,
        role: str,
        content: str,
        subs: list[dict] | None = None,
    ):
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        subs_json = json.dumps(subs or [], ensure_ascii=False)
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO companion_chats
                    (media_title, media_type, progress_label, progress_seconds, role, content, subs_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_title.strip(),
                    media_type,
                    progress_label.strip(),
                    float(progress_seconds),
                    role,
                    content,
                    subs_json,
                    now,
                ),
            )
            conn.commit()
        self.upsert_watch_session(media_title, media_type, progress_label, progress_seconds)

    def get_chat_history(self, media_title: str) -> list[dict]:
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, media_title, media_type, progress_label, progress_seconds, role, content, subs_json, created_at "
                "FROM companion_chats WHERE media_title = ? ORDER BY id ASC",
                (media_title.strip(),),
            ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            try:
                subs = json.loads(d.get("subs_json") or "[]")
            except json.JSONDecodeError:
                subs = []
            items.append(
                {
                    "role": d["role"],
                    "content": d["content"],
                    "progress": d["progress_label"],
                    "subs": subs,
                    "created_at": d["created_at"],
                }
            )
        return items

    def clear_chat_history(self, media_title: str):
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM companion_chats WHERE media_title = ?", (media_title.strip(),))
            conn.commit()

    def get_watch_history(self) -> list[dict]:
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            sessions = conn.execute(
                "SELECT media_title, media_type, last_progress_label, last_progress_seconds, updated_at "
                "FROM watch_sessions ORDER BY updated_at DESC"
            ).fetchall()
            result = []
            for s in sessions:
                title = s["media_title"]
                chat_cnt = conn.execute(
                    "SELECT COUNT(*) FROM companion_chats WHERE media_title = ? AND role = 'user'",
                    (title,),
                ).fetchone()[0]
                note_cnt = conn.execute(
                    "SELECT COUNT(*) FROM watch_notes WHERE media_title = ?",
                    (title,),
                ).fetchone()[0]
                d = dict(s)
                d["qa_count"] = chat_cnt
                d["note_count"] = note_cnt
                result.append(d)
            return result

    def delete_watch_history(self, media_title: str):
        title = media_title.strip()
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM watch_sessions WHERE media_title = ?", (title,))
            conn.execute("DELETE FROM companion_chats WHERE media_title = ?", (title,))
            conn.execute("DELETE FROM watch_notes WHERE media_title = ?", (title,))
            conn.commit()

    def export_txt(self, media_title: str) -> str:
        notes = list(reversed(self.get_notes(media_title)))
        lines = [f"Watch Notes: {media_title}", "=" * 40, ""]
        if not notes:
            lines.append("No notes yet.")
        else:
            for n in notes:
                lines.append(f"[{n['progress_label']}] ({n['created_at']})")
                lines.append(n["content"])
                lines.append("-" * 30)
        return "\n".join(lines)

    def export_markdown(self, media_title: str) -> str:
        notes = list(reversed(self.get_notes(media_title)))
        lines = [f"# 🎬 Watch Notes: {media_title}\n"]
        if not notes:
            lines.append("_No notes yet._")
        else:
            for n in notes:
                lines.append(f"- **[{n['progress_label']}]** ({n['created_at']})  \n  {n['content']}\n")
        return "\n".join(lines)
