"""Простое хранилище подписок на SQLite."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass
class User:
    chat_id: int
    region: str | None
    grp: str | None
    notify: bool
    remind_min: int


class Storage:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                chat_id INTEGER PRIMARY KEY,
                region TEXT, grp TEXT,
                notify INTEGER NOT NULL DEFAULT 1,
                remind_min INTEGER NOT NULL DEFAULT 30);
            CREATE TABLE IF NOT EXISTS sched_hash(
                region TEXT, grp TEXT, day TEXT, hash TEXT,
                PRIMARY KEY(region, grp, day));
            CREATE TABLE IF NOT EXISTS sent(
                chat_id INTEGER, key TEXT, day TEXT,
                PRIMARY KEY(chat_id, key));
            """
        )
        self.db.commit()

    def get_user(self, chat_id: int) -> User | None:
        r = self.db.execute(
            "SELECT chat_id, region, grp, notify, remind_min FROM users WHERE chat_id=?", (chat_id,)
        ).fetchone()
        return User(r[0], r[1], r[2], bool(r[3]), r[4]) if r else None

    def set_group(self, chat_id: int, region: str, grp: str):
        self.db.execute(
            "INSERT INTO users(chat_id, region, grp) VALUES(?,?,?) "
            "ON CONFLICT(chat_id) DO UPDATE SET region=excluded.region, grp=excluded.grp",
            (chat_id, region, grp),
        )
        self.db.commit()

    def update(self, chat_id: int, **fields):
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE users SET {cols} WHERE chat_id=?", (*fields.values(), chat_id))
        self.db.commit()

    def delete_user(self, chat_id: int):
        self.db.execute("DELETE FROM users WHERE chat_id=?", (chat_id,))
        self.db.commit()

    def subscribers(self) -> list[User]:
        rows = self.db.execute(
            "SELECT chat_id, region, grp, notify, remind_min FROM users WHERE region IS NOT NULL AND grp IS NOT NULL"
        ).fetchall()
        return [User(r[0], r[1], r[2], bool(r[3]), r[4]) for r in rows]

    # --- отслеживание изменений графика ---
    def get_hash(self, region: str, grp: str, day: str) -> str | None:
        r = self.db.execute(
            "SELECT hash FROM sched_hash WHERE region=? AND grp=? AND day=?", (region, grp, day)
        ).fetchone()
        return r[0] if r else None

    def has_any_hash(self, region: str, grp: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM sched_hash WHERE region=? AND grp=? LIMIT 1", (region, grp)
        ).fetchone() is not None

    def set_hash(self, region: str, grp: str, day: str, h: str):
        self.db.execute("INSERT OR REPLACE INTO sched_hash VALUES(?,?,?,?)", (region, grp, day, h))
        self.db.commit()

    # --- уже отправленные напоминания ---
    def mark_sent(self, chat_id: int, key: str, day: str) -> bool:
        """True, если раньше не отправляли (и теперь отмечено)."""
        cur = self.db.execute("INSERT OR IGNORE INTO sent VALUES(?,?,?)", (chat_id, key, day))
        self.db.commit()
        return cur.rowcount == 1

    def cleanup(self, before_day: str):
        self.db.execute("DELETE FROM sent WHERE day < ?", (before_day,))
        self.db.execute("DELETE FROM sched_hash WHERE day < ?", (before_day,))
        self.db.commit()
