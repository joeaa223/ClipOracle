from contextlib import closing
import sqlite3
from datetime import datetime
from pathlib import Path

DEFAULT_NOTES_DB = "data/companion_notes.db"


class CompanionNotesStore:
    """伴看小窗观影笔记本地 SQLite 持久化存储"""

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

    def export_markdown(self, media_title: str) -> str:
        notes = list(reversed(self.get_notes(media_title)))
        lines = [f"# 🎬 Watch Notes: {media_title}\n"]
        if not notes:
            lines.append("_No notes yet._")
        else:
            for n in notes:
                lines.append(f"- **[{n['progress_label']}]** ({n['created_at']})  \n  {n['content']}\n")
        return "\n".join(lines)
