"""Вход в аккаунты площадок. Токены лежат в локальной базе и наружу не отдаются."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from .config import Config
from .db import Database
from .publish import PublishError, why


@dataclass(frozen=True)
class Provider:
    auth: str
    token: str
    scope: str
    id_field: str = "client_id"
    #: TikTok ждёт отпечаток кода в hex, остальные в base64url.
    hex_challenge: bool = False
    extra: dict = field(default_factory=dict)


PROVIDERS = {
    "youtube": Provider(
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "https://www.googleapis.com/auth/youtube.upload",
        extra={"access_type": "offline", "prompt": "consent"},
    ),
    # https://developers.tiktok.com/docs/en/login-kit-desktop
    "tiktok": Provider(
        "https://www.tiktok.com/v2/auth/authorize/",
        "https://open.tiktokapis.com/v2/oauth/token/",
        "user.info.basic,video.upload",
        id_field="client_key",
        hex_challenge=True,
    ),
}


class Accounts:
    def __init__(self, config: Config, db: Database, http: httpx.Client | None = None):
        self.config = config
        self.db = db
        self.http = http or httpx.Client(timeout=30)

    def _keys(self, service: str) -> tuple[str, str]:
        return {
            "youtube": (self.config.google_id, self.config.google_secret),
            "tiktok": (self.config.tiktok_key, self.config.tiktok_secret),
        }[service]

    def _redirect(self, service: str) -> str:
        return f"{self.config.public_url}/oauth/{service}/callback"

    def signed_in(self, service: str) -> bool:
        return self.db.one("SELECT 1 AS yes FROM tokens WHERE service=?", [service]) is not None

    def sign_out(self, service: str) -> None:
        self.db.run("DELETE FROM tokens WHERE service=?", [service])

    def start(self, service: str) -> str:
        """Ссылка на страницу входа. state и verifier не дают подсунуть чужой вход."""
        provider = PROVIDERS[service]
        client, secret = self._keys(service)
        if not client or not secret:
            raise PublishError("Сначала впиши ключи приложения в .env")
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
        digest = hashlib.sha256(verifier.encode())
        challenge = (
            digest.hexdigest()
            if provider.hex_challenge
            else (base64.urlsafe_b64encode(digest.digest()).decode().rstrip("="))
        )
        self.db.save_setting(f"oauth:{service}", {"state": state, "verifier": verifier, "until": time.time() + 600})
        return (
            provider.auth
            + "?"
            + urlencode(
                {
                    provider.id_field: client,
                    "response_type": "code",
                    "scope": provider.scope,
                    "redirect_uri": self._redirect(service),
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    **provider.extra,
                }
            )
        )

    def finish(self, service: str, code: str, state: str) -> None:
        wait = self.db.setting(f"oauth:{service}") or {}
        self.db.run("DELETE FROM settings WHERE key=?", [f"oauth:{service}"])
        if (
            not wait
            or time.time() > wait["until"]
            or not secrets.compare_digest(wait["state"].encode(), state.encode())
        ):
            raise PublishError("Вход устарел или начат не отсюда. Попробуй ещё раз")
        self._store(
            service,
            self._exchange(
                service,
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self._redirect(service),
                    "code_verifier": wait["verifier"],
                },
            ),
        )

    def token(self, service: str) -> str:
        """Живой токен доступа, при необходимости обновлённый."""
        row = self.db.one("SELECT value FROM tokens WHERE service=?", [service])
        if not row:
            raise PublishError("Аккаунт не подключён: зайди в настройки")
        saved = row["value"]
        if saved["until"] > time.time() + 60:
            return saved["access"]
        if not saved.get("refresh"):
            raise PublishError("Вход истёк, подключи аккаунт заново")
        fresh = self._exchange(service, {"grant_type": "refresh_token", "refresh_token": saved["refresh"]})
        return self._store(service, {"refresh_token": saved["refresh"], **fresh})

    def _exchange(self, service: str, data: dict) -> dict:
        client, secret = self._keys(service)
        provider = PROVIDERS[service]
        reply = self.http.post(provider.token, data={provider.id_field: client, "client_secret": secret, **data})
        body = reply.json() if reply.headers.get("content-type", "").startswith("application/json") else {}
        if reply.is_error or "access_token" not in body:
            raise PublishError(f"Площадка не выдала доступ: {why(reply)}")
        return body

    def _store(self, service: str, body: dict) -> str:
        value = {
            "access": body["access_token"],
            "refresh": body.get("refresh_token", ""),
            "until": time.time() + float(body.get("expires_in") or 3600),
        }
        self.db.run(
            "INSERT INTO tokens(service, value) VALUES(?, ?) ON CONFLICT(service) DO UPDATE SET value=excluded.value",
            [service, json.dumps(value)],
        )
        return value["access"]
