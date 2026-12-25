"""Хранилище на SQLite: один файл, без отдельного сервера."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels(
  id TEXT PRIMARY KEY, platform TEXT NOT NULL, login TEXT NOT NULL, name TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '', rights TEXT NOT NULL DEFAULT 'unknown',
  rights_note TEXT NOT NULL DEFAULT '', watch INTEGER NOT NULL DEFAULT 0, look TEXT NOT NULL DEFAULT '{}',
  created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots(
  channel_id TEXT NOT NULL, ts INTEGER NOT NULL, viewers INTEGER NOT NULL,
  title TEXT NOT NULL DEFAULT '', game TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(channel_id, ts));
CREATE TABLE IF NOT EXISTS viewer_clips(
  id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
  game TEXT NOT NULL DEFAULT '', views INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL,
  duration REAL NOT NULL DEFAULT 30, vod_id TEXT, vod_offset REAL, url TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS streams(
  id INTEGER PRIMARY KEY, channel_id TEXT NOT NULL, source TEXT NOT NULL, external_id TEXT,
  url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', game TEXT NOT NULL DEFAULT '',
  started_at INTEGER, duration REAL NOT NULL DEFAULT 0, video_path TEXT, audio_path TEXT, chat_path TEXT,
  status TEXT NOT NULL DEFAULT 'new', analysis TEXT, created_at INTEGER NOT NULL,
  UNIQUE(channel_id, external_id));
CREATE TABLE IF NOT EXISTS campaigns(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, advertiser TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL, rules TEXT NOT NULL, banner_path TEXT, label TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', checked_at TEXT,
  active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS moments(
  id INTEGER PRIMARY KEY, stream_id INTEGER NOT NULL REFERENCES streams(id) ON DELETE CASCADE,
  peak REAL NOT NULL, start REAL NOT NULL, end REAL NOT NULL, score REAL NOT NULL,
  reasons TEXT NOT NULL DEFAULT '[]', quote TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'new', edit TEXT NOT NULL DEFAULT '{}',
  campaign_id INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS renders(
  id INTEGER PRIMARY KEY, moment_id INTEGER NOT NULL REFERENCES moments(id) ON DELETE CASCADE,
  variant TEXT NOT NULL, path TEXT NOT NULL, duration REAL NOT NULL, spec TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL, UNIQUE(moment_id, variant));
CREATE TABLE IF NOT EXISTS pieces(
  moment_id INTEGER PRIMARY KEY REFERENCES moments(id) ON DELETE CASCADE,
  path TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL);
CREATE TABLE IF NOT EXISTS posts(
  id INTEGER PRIMARY KEY, moment_id INTEGER NOT NULL REFERENCES moments(id) ON DELETE CASCADE,
  platform TEXT NOT NULL, route TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned',
  at INTEGER NOT NULL, external_id TEXT, url TEXT, views INTEGER NOT NULL DEFAULT 0,
  error TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '', error TEXT, wanted_at INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL, started_at INTEGER, finished_at INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens(service TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS moments_status ON moments(status, score DESC);
CREATE INDEX IF NOT EXISTS posts_at ON posts(status, at);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, id);
"""

#: Столбцы, которых не было в первых версиях: в старую базу они добавляются при запуске.
LATER = {
    "campaigns": {"banner_video": "TEXT", "banner_seconds": "REAL NOT NULL DEFAULT 0"},
    "posts": {"claimed": "INTEGER NOT NULL DEFAULT 0"},
}

#: Поля, которые лежат в базе как JSON.
JSON_FIELDS = {"analysis", "rules", "reasons", "edit", "payload", "value", "look"}


def now() -> int:
    return int(time.time())


class Database:
    """Тонкая обёртка: своё соединение на поток, строки отдаёт словарями."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.connection.executescript(SCHEMA)
        for table, columns in LATER.items():
            known = {row["name"] for row in self.connection.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name not in known:
                    self.run(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    @property
    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=20, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    def all(self, sql: str, args: Iterable[Any] = ()) -> list[dict]:
        return [_decode(row) for row in self.connection.execute(sql, tuple(args))]

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict | None:
        row = self.connection.execute(sql, tuple(args)).fetchone()
        return _decode(row) if row else None

    def run(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self.connection.execute(sql, tuple(args))

    def insert(self, table: str, *, ignore: bool = False, **values: Any) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        verb = "INSERT OR IGNORE" if ignore else "INSERT"
        cur = self.run(f"{verb} INTO {table}({cols}) VALUES({marks})", _encode(values))
        return cur.lastrowid if cur.rowcount else 0

    def update(self, table: str, key: Any, *, by: str = "id", **values: Any) -> int:
        if not values:
            return 0
        sets = ", ".join(f"{col}=?" for col in values)
        return self.run(f"UPDATE {table} SET {sets} WHERE {by}=?", [*_encode(values), key]).rowcount

    def setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key=?", [key])
        return row["value"] if row else default

    def save_setting(self, key: str, value: Any) -> None:
        self.run(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            [key, json.dumps(value, ensure_ascii=False)],
        )


def _encode(values: dict[str, Any]) -> list[Any]:
    return [
        json.dumps(value, ensure_ascii=False) if key in JSON_FIELDS and value is not None else value
        for key, value in values.items()
    ]


def _decode(row: sqlite3.Row) -> dict:
    out = dict(row)
    for key in JSON_FIELDS & out.keys():
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out
