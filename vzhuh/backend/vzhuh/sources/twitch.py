"""Twitch: кто в эфире, какие клипы разлетаются и что пишут в чате прямо сейчас."""

from __future__ import annotations

import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from ..chat import Message
from . import SourceError

API = "https://api.twitch.tv/helix"
TOKEN = "https://id.twitch.tv/oauth2/token"


def _stamp(text: str) -> int:
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


class Twitch:
    """Helix API с ключом приложения: только чтение открытых данных."""

    def __init__(self, client_id: str, secret: str, http: httpx.Client | None = None):
        self.client_id = client_id
        self.secret = secret
        self.http = http or httpx.Client(timeout=20)
        self._token = ""
        self._until = 0.0

    def _get(self, path: str, params: list[tuple[str, str]]) -> dict:
        for attempt in range(3):
            if time.time() > self._until:
                self._login()
            reply = self.http.get(
                f"{API}/{path}",
                params=params,
                headers={"Client-Id": self.client_id, "Authorization": f"Bearer {self._token}"},
            )
            if reply.status_code == 401 and attempt == 0:
                self._until = 0
                continue
            if reply.status_code == 429:
                wait = float(reply.headers.get("Ratelimit-Reset", time.time() + 5)) - time.time()
                time.sleep(min(max(wait, 1), 30))
                continue
            if reply.is_error:
                raise SourceError(f"Twitch ответил {reply.status_code}: {reply.text[:200]}")
            return reply.json()
        raise SourceError("Twitch не отвечает: слишком много запросов")

    def _login(self) -> None:
        reply = self.http.post(
            TOKEN, data={"client_id": self.client_id, "client_secret": self.secret, "grant_type": "client_credentials"}
        )
        if reply.is_error:
            raise SourceError("Twitch не принял ключи. Проверь TWITCH_CLIENT_ID и TWITCH_CLIENT_SECRET")
        data = reply.json()
        self._token = data["access_token"]
        self._until = time.time() + data.get("expires_in", 3600) - 60

    def live(self, *, language: str = "ru", limit: int = 200) -> list[dict]:
        """Русскоязычные эфиры по убыванию онлайна."""
        out: list[dict] = []
        cursor = ""
        while len(out) < limit:
            params = [("language", language), ("first", "100"), ("type", "live")]
            if cursor:
                params.append(("after", cursor))
            page = self._get("streams", params)
            out += [
                {
                    "id": s["user_id"],
                    "login": s["user_login"],
                    "name": s["user_name"],
                    "title": s["title"],
                    "game": s["game_name"],
                    "viewers": s["viewer_count"],
                    "started_at": _stamp(s["started_at"]),
                }
                for s in page["data"]
            ]
            cursor = page.get("pagination", {}).get("cursor", "")
            if not cursor or not page["data"]:
                break
        return out[:limit]

    def user(self, login: str) -> dict:
        data = self._get("users", [("login", login.lower())])["data"]
        if not data:
            raise SourceError(f"На Twitch нет канала {login}")
        return {"id": data[0]["id"], "login": data[0]["login"], "name": data[0]["display_name"]}

    def clips(self, user_id: str, *, hours: int = 48, limit: int = 60) -> list[dict]:
        """Клипы, которые зрители нарезали сами, вместе с местом в записи."""
        since = (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = self._get(
            "clips", [("broadcaster_id", user_id), ("started_at", since), ("first", str(min(limit, 100)))]
        )["data"]
        return [
            {
                "id": c["id"],
                "title": c["title"],
                "game": c.get("game_id", ""),
                "views": c["view_count"],
                "created_at": _stamp(c["created_at"]),
                "duration": c["duration"],
                "url": c["url"],
                "vod_id": c.get("video_id") or None,
                "vod_offset": c.get("vod_offset"),
            }
            for c in data
        ]

    def videos(self, user_id: str, limit: int = 5) -> list[dict]:
        data = self._get("videos", [("user_id", user_id), ("type", "archive"), ("first", str(limit))])["data"]
        return [
            {
                "id": v["id"],
                "title": v["title"],
                "url": v["url"],
                "created_at": _stamp(v["created_at"]),
                "duration": _seconds(v["duration"]),
            }
            for v in data
        ]


def _seconds(text: str) -> int:
    """«3h8m33s» в секунды."""
    unit = {"h": 3600, "m": 60, "s": 1}
    return sum(int(n) * unit[u] for n, u in re.findall(r"(\d+)([hms])", text))


LINE = re.compile(r"^(?:@(?P<tags>\S+) )?:(?P<nick>[^!\s]+)!\S+ PRIVMSG #\S+ :(?P<text>.*)$")


def parse_irc(line: str) -> tuple[str, str, float | None] | None:
    """Достаёт автора, текст и время сервера из строки чата."""
    if not (found := LINE.match(line)):
        return None
    tags = dict(t.split("=", 1) for t in (found["tags"] or "").split(";") if "=" in t)
    sent = tags.get("tmi-sent-ts")
    text = re.sub(r"^\x01ACTION (.*)\x01$", r"\1", found["text"])
    return tags.get("display-name") or found["nick"], text, int(sent) / 1000 if sent else None


class LiveChat(threading.Thread):
    """Пишет чат живого эфира в файл. Время считается от начала трансляции, как в записи."""

    def __init__(self, login: str, started_at: int, out: Path, *, connect: Callable[[], socket.socket] | None = None):
        super().__init__(daemon=True, name=f"chat-{login}")
        self.login = login.lower()
        self.started_at = started_at
        self.out = out
        self.stop = threading.Event()
        self.count = 0
        self._connect = connect or self._twitch

    @staticmethod
    def _twitch() -> socket.socket:
        raw = socket.create_connection(("irc.chat.twitch.tv", 6697), timeout=20)
        return ssl.create_default_context().wrap_socket(raw, server_hostname="irc.chat.twitch.tv")

    def run(self) -> None:
        pause = 2
        while not self.stop.is_set():
            try:
                self._session()
                pause = 2
            except OSError:
                self.stop.wait(pause)
                pause = min(pause * 2, 120)

    def _session(self) -> None:
        import json

        self.out.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as sock, self.out.open("a", encoding="utf-8") as fh:
            sock.settimeout(5)
            # Анонимный вход только на чтение: ни аккаунта, ни ключа не нужно.
            sock.sendall(b"CAP REQ :twitch.tv/tags\r\nNICK justinfan31337\r\n")
            sock.sendall(f"JOIN #{self.login}\r\n".encode())
            rest = b""
            while not self.stop.is_set():
                try:
                    data = sock.recv(65536)
                except TimeoutError:
                    continue
                if not data:
                    raise ConnectionError("чат закрыл соединение")
                *lines, rest = (rest + data).split(b"\r\n")
                for line in lines:
                    if line.startswith(b"PING"):
                        sock.sendall(line.replace(b"PING", b"PONG", 1) + b"\r\n")
                    elif parsed := parse_irc(line.decode("utf-8", "replace")):
                        user, text, sent = parsed
                        at = (sent or time.time()) - self.started_at
                        msg = Message(round(max(at, 0), 2), user, text)
                        fh.write(
                            json.dumps({"t": msg.t, "user": msg.user, "text": msg.text}, ensure_ascii=False) + "\n"
                        )
                        self.count += 1
                fh.flush()
