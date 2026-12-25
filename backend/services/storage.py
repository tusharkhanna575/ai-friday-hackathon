"""SQLite storage for calendar events and schedules.

Suits one host. To run several, move this module to Postgres; nothing else
touches the database.
"""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year INTEGER NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL,
    equipment TEXT NOT NULL, status TEXT NOT NULL, emoji TEXT NOT NULL,
    time TEXT NOT NULL, durationMins INTEGER NOT NULL, fresh INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS events_by_month ON events (year, month);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week_number INTEGER NOT NULL, month_number INTEGER NOT NULL,
    day_number INTEGER NOT NULL, time TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _event(row: sqlite3.Row) -> dict:
    event = {k: row[k] for k in ("day", "equipment", "status", "emoji", "time", "durationMins")}
    return {"id": f"evt_{row['id']}", "fresh": bool(row["fresh"]), **event}


class Storage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:  # one transaction: commit, or roll back on error
                yield db
        finally:
            db.close()

    def events(self, year: int, month: int) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM events WHERE year=? AND month=? ORDER BY day, time", (year, month))
            return [_event(row) for row in rows]

    def add_events(self, year: int, month: int, events: list[dict]) -> list[dict]:
        created = []
        with self._connect() as db:
            for e in events:
                row = db.execute(
                    "INSERT INTO events (year, month, day, equipment, status, emoji, time, durationMins) "
                    "VALUES (?,?,?,?,?,?,?,?) RETURNING *",
                    (year, month, e["day"], e["equipment"], e["status"], e["emoji"], e["time"], e["durationMins"]),
                ).fetchone()
                created.append(_event(row))
        return created

    def update_event(self, event_id: str, year: int, month: int, day: int, time: str,
                     duration: int, equipment: Optional[str]) -> Optional[dict]:
        number = event_id.removeprefix("evt_")
        if not (number.isascii() and number.isdigit()) or len(number) > 18:
            return None
        with self._connect() as db:
            row = db.execute(
                "UPDATE events SET day=?, time=?, durationMins=?, equipment=COALESCE(?, equipment) "
                "WHERE id=? AND year=? AND month=? RETURNING *",
                (day, time, duration, equipment, int(number), year, month),
            ).fetchone()
            return _event(row) if row else None

    def schedules(self) -> list[dict]:
        with self._connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM schedules ORDER BY id")]

    def add_schedule(self, week: int, month: int, day: int, time: str) -> dict:
        with self._connect() as db:
            return dict(db.execute(
                "INSERT INTO schedules (week_number, month_number, day_number, time) VALUES (?,?,?,?) RETURNING *",
                (week, month, day, time),
            ).fetchone())

    def delete_schedule(self, schedule_id: int) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM schedules WHERE id=?", (schedule_id,)).rowcount > 0

    def get_state(self, name: str) -> Optional[dict]:
        with self._connect() as db:
            row = db.execute("SELECT value FROM state WHERE name=?", (name,)).fetchone()
            return json.loads(row["value"]) if row else None

    def set_state(self, name: str, value: dict) -> None:
        with self._connect() as db:
            db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                       (name, json.dumps(value)))
