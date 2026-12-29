"""SQLite storage: chat memory and reminders."""
import sqlite3
import time

MAX_STORED_MESSAGES_PER_CHAT = 200


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                role    TEXT    NOT NULL,
                content TEXT    NOT NULL,
                ts      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);

            CREATE TABLE IF NOT EXISTS reminders (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                due_ts  REAL    NOT NULL,
                text    TEXT    NOT NULL,
                done    INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self.db.commit()

    # ---- chat memory -------------------------------------------------
    def add_message(self, chat_id: int, role: str, content: str) -> None:
        self.db.execute(
            "INSERT INTO messages (chat_id, role, content, ts) VALUES (?, ?, ?, ?)",
            (chat_id, role, content, time.time()),
        )
        self.db.execute(
            """DELETE FROM messages WHERE chat_id = ? AND id NOT IN
               (SELECT id FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?)""",
            (chat_id, chat_id, MAX_STORED_MESSAGES_PER_CHAT),
        )
        self.db.commit()

    def history(self, chat_id: int, limit: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limit),
        ).fetchall()
        messages = [{"role": role, "content": content} for role, content in reversed(rows)]
        # A conversation should start with a user message.
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        return messages

    def reset(self, chat_id: int) -> None:
        self.db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        self.db.commit()

    # ---- reminders ---------------------------------------------------
    def add_reminder(self, chat_id: int, due_ts: float, text: str) -> int:
        cur = self.db.execute(
            "INSERT INTO reminders (chat_id, due_ts, text) VALUES (?, ?, ?)",
            (chat_id, due_ts, text),
        )
        self.db.commit()
        return cur.lastrowid

    def due_reminders(self, now: float) -> list[tuple[int, int, str]]:
        return self.db.execute(
            "SELECT id, chat_id, text FROM reminders WHERE done = 0 AND due_ts <= ? ORDER BY due_ts",
            (now,),
        ).fetchall()

    def mark_done(self, reminder_id: int) -> None:
        self.db.execute("UPDATE reminders SET done = 1 WHERE id = ?", (reminder_id,))
        self.db.commit()

    def pending_reminders(self, chat_id: int) -> list[tuple[int, float, str]]:
        return self.db.execute(
            "SELECT id, due_ts, text FROM reminders WHERE chat_id = ? AND done = 0 ORDER BY due_ts",
            (chat_id,),
        ).fetchall()

    def cancel_reminder(self, chat_id: int, reminder_id: int) -> bool:
        cur = self.db.execute(
            "UPDATE reminders SET done = 1 WHERE id = ? AND chat_id = ? AND done = 0",
            (reminder_id, chat_id),
        )
        self.db.commit()
        return cur.rowcount > 0
