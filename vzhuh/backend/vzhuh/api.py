"""HTTP-интерфейс: JSON для сайта, видео с перемоткой и вход в аккаунты площадок."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import shutil
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, campaigns, layout, policy, seed, speech
from .captions import CaptionError
from .config import PROJECT, Config
from .db import Database
from .jobs import NAMES, Jobs
from .media import MediaError
from .overlay import OverlayError
from .publish import ROUTE_NAMES, ROUTES, PublishError
from .service import WAITING, NotFound, Service, ServiceError
from .sources import SourceError

VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".ts", ".flv", ".m4v"}
WEB = PROJECT / "frontend" / "dist"
COOKIE = "vzhuh"


class Link(BaseModel):
    url: str = Field(max_length=500)


class Login(BaseModel):
    password: str = Field(max_length=200)


class Cut(BaseModel):
    start: float
    end: float


class MomentPatch(BaseModel):
    status: str | None = None
    start: float | None = None
    end: float | None = None
    campaign_id: int | None = None
    edit: dict[str, Any] | None = None


class ChannelPatch(BaseModel):
    rights: str | None = None
    rights_note: str | None = Field(None, max_length=500)
    watch: bool | None = None


class ChannelNew(BaseModel):
    platform: str
    login: str = Field(pattern=r"^[\w.-]{2,60}$")


class PostNew(BaseModel):
    platform: str
    route: str | None = None
    at: int | None = None


class PostPatch(BaseModel):
    views: int | None = None
    url: str | None = Field(None, max_length=300)
    at: int | None = None
    route: str | None = None
    live: bool | None = None


def create_app(config: Config) -> FastAPI:
    # Адреса запросов к Telegram содержат токен бота, поэтому журнал httpx молчит.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db = Database(config.db)
    service = Service(config, db)
    jobs = Jobs(service)
    session = hmac.new(secrets.token_bytes(32), config.password.encode(), hashlib.sha256).hexdigest()
    hosts = {"127.0.0.1", "localhost", "::1", "testserver", urlsplit(config.public_url).hostname}

    def entered(request: Request) -> bool:
        return not config.password or hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), session.encode())

    @asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        if config.demo:
            seed.fill(service)
        jobs.start()
        yield
        jobs.close()

    app = FastAPI(
        title="Вжух", version=__version__, lifespan=life, docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.state.service, app.state.jobs = service, jobs

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """Пускает только свои страницы: чужой сайт не должен управлять программой на этом компьютере."""
        if request.url.hostname not in hosts:
            return JSONResponse({"error": "Неизвестный адрес. Укажи его в VZHUH_PUBLIC_URL"}, 421)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            foreign = origin and urlsplit(origin).netloc != request.headers.get("host")
            if foreign or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
                return JSONResponse({"error": "Запрос с чужого сайта отклонён"}, 403)
        private = request.url.path.startswith(("/api/", "/media/", "/oauth/"))
        if private and request.url.path not in ("/api/login", "/api/hello") and not entered(request):
            return JSONResponse({"error": "Нужен пароль"}, 401)
        reply = await call_next(request)
        reply.headers["X-Content-Type-Options"] = "nosniff"
        reply.headers["Referrer-Policy"] = "same-origin"
        reply.headers["X-Frame-Options"] = "SAMEORIGIN"
        return reply

    def said(code: int):
        async def handler(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse({"error": str(exc)}, code)

        return handler

    for error, code in (
        (NotFound, 404),
        (ServiceError, 400),
        (OverlayError, 400),
        (SourceError, 502),
        (CaptionError, 502),
        (PublishError, 502),
        (MediaError, 422),
    ):
        app.add_exception_handler(error, said(code))

    # ---------- вход и общее состояние ----------

    @app.get("/api/hello")
    def hello(request: Request) -> dict:
        return {"locked": not entered(request), "demo": config.demo}

    @app.post("/api/login")
    def login(body: Login) -> JSONResponse:
        time.sleep(0.7)  # перебирать пароль становится невыгодно
        if not hmac.compare_digest(body.password.encode(), config.password.encode()):
            return JSONResponse({"error": "Пароль не подошёл"}, 401)
        reply = JSONResponse({"ok": True})
        reply.set_cookie(
            COOKIE,
            session,
            httponly=True,
            samesite="strict",
            max_age=30 * 86_400,
            secure=config.public_url.startswith("https"),
        )
        return reply

    @app.get("/api/state")
    def state() -> dict:
        count = lambda sql: db.one(sql)["n"]  # noqa: E731
        return {
            "demo": config.demo,
            "version": __version__,
            "fresh": count(
                "SELECT count(*) AS n FROM moments m JOIN streams s ON s.id=m.stream_id "
                f"WHERE s.status!='past' AND {WAITING}"
            ),
            "drafts": count("SELECT count(*) AS n FROM posts WHERE status='draft'"),
            "failed": count("SELECT count(*) AS n FROM posts WHERE status='failed'"),
            "planned": count("SELECT count(*) AS n FROM posts WHERE status='planned'"),
            "jobs": [
                {**j, "name": NAMES[j["kind"]]}
                for j in db.all(
                    "SELECT id, kind, payload, status, progress, note FROM jobs WHERE status IN ('running','queued') "
                    "ORDER BY status='running' DESC, id LIMIT 30"
                )
            ],
            "broken": [
                {**j, "name": NAMES[j["kind"]]}
                for j in db.all(
                    "SELECT id, kind, payload, error, finished_at FROM jobs "
                    "WHERE status='failed' ORDER BY id DESC LIMIT 5"
                )
            ],
        }

    @app.get("/api/settings")
    def settings() -> dict:
        ready = config.connections()
        return {
            "values": service.settings(),
            "connections": {
                **ready,
                "speech": speech.available(),
                "youtube_signed": service.accounts.signed_in("youtube"),
                "tiktok_signed": service.accounts.signed_in("tiktok"),
            },
            "routes": ROUTES,
            "route_names": ROUTE_NAMES,
            "platforms": {k: {"name": p.name, "ui": p.ui} for k, p in policy.PLATFORMS.items()},
            "layouts": layout.LAYOUTS,
            "categories": campaigns.CATEGORIES,
            "risky": policy.RISKY,
            "presets": campaigns.PRESETS,
        }

    @app.patch("/api/settings")
    def save_settings(patch: dict[str, Any]) -> dict:
        return service.save_settings(patch)

    # ---------- радар ----------

    @app.get("/api/radar")
    def radar() -> dict:
        return service.radar()

    @app.post("/api/radar/refresh")
    def refresh() -> dict:
        if config.demo:
            raise ServiceError("В демо радар не обновляется: данные выдуманы")
        if not (config.connections()["twitch"] or config.connections()["youtube_data"]):
            raise ServiceError("Подключи Twitch или YouTube в настройках")
        return {"job": jobs.add("scan")}

    @app.post("/api/channels")
    def add_channel(body: ChannelNew) -> dict:
        if body.platform not in ("twitch", "youtube", "kick"):
            raise ServiceError("Такую площадку пока не умею")
        root = {"twitch": "https://www.twitch.tv/", "youtube": "https://www.youtube.com/@", "kick": "https://kick.com/"}
        key = service.save_channel(body.platform, body.login, body.login, root[body.platform] + body.login, watch=1)
        return service.channel(key)

    @app.patch("/api/channels/{channel_id}")
    def edit_channel(channel_id: str, patch: ChannelPatch) -> dict:
        return service.edit_channel(channel_id, patch.model_dump(exclude_none=True))

    # ---------- эфиры и моменты ----------

    @app.get("/api/streams")
    def streams() -> list[dict]:
        return service.streams()

    @app.post("/api/streams")
    def add_stream(body: Link) -> dict:
        return {"id": service.add_link(body.url)}

    @app.post("/api/streams/file")
    def add_file(
        video: Annotated[UploadFile, File()],
        streamer: Annotated[str, Form(max_length=80)] = "",
        chat: Annotated[UploadFile | None, File()] = None,
    ) -> dict:
        kind = Path(video.filename or "").suffix.lower()
        if kind not in VIDEO:
            raise ServiceError("Нужен видеофайл: mp4, mkv, mov, webm, ts или flv")
        folder = config.media / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{secrets.token_hex(8)}{kind}"
        log_path = None
        try:
            with path.open("wb") as out:
                shutil.copyfileobj(video.file, out, 1024 * 1024)
            if chat and chat.filename:
                log_path = path.with_suffix(".chat.json")
                with log_path.open("wb") as out:
                    shutil.copyfileobj(chat.file, out, 1024 * 1024)
            return {"id": service.add_file(path, video.filename or "Запись", streamer, log_path)}
        except Exception:
            path.unlink(missing_ok=True)
            if log_path:
                log_path.unlink(missing_ok=True)
            raise

    @app.post("/api/streams/{stream_id}/again")
    def again(stream_id: int) -> dict:
        service._need("streams", stream_id, "Эфир")
        return {"job": jobs.add("ingest", stream_id=stream_id)}

    @app.delete("/api/streams/{stream_id}")
    def drop_stream(stream_id: int) -> dict:
        service.drop_stream(stream_id)
        return {"ok": True}

    @app.post("/api/streams/{stream_id}/cut")
    def cut(stream_id: int, body: Cut) -> dict:
        return service.moment(service.add_moment(stream_id, body.start, body.end))

    @app.get("/api/moments")
    def moments(status: str | None = None, stream: int | None = None) -> list[dict]:
        return service.moments(status=status, stream_id=stream)

    @app.get("/api/moments/{moment_id}")
    def moment(moment_id: int) -> dict:
        return service.moment(moment_id)

    @app.patch("/api/moments/{moment_id}")
    def edit_moment(moment_id: int, patch: MomentPatch) -> dict:
        return service.edit_moment(moment_id, patch.model_dump(exclude_unset=True))

    @app.post("/api/moments/{moment_id}/want")
    def want(moment_id: int) -> dict:
        jobs.want(moment_id)
        return {"ok": True}

    @app.post("/api/moments/{moment_id}/words")
    def rewrite(moment_id: int) -> dict:
        return service.rewrite(moment_id)

    @app.post("/api/moments/{moment_id}/build")
    def build(moment_id: int, body: PostNew) -> dict:
        service._need("moments", moment_id, "Момент")
        return {"job": jobs.add("build", moment_id=moment_id, platform=body.platform)}

    @app.post("/api/moments/{moment_id}/post")
    def post(moment_id: int, body: PostNew) -> dict:
        return service.schedule(moment_id, body.platform, at=body.at, route=body.route)

    # ---------- кампании ----------

    @app.get("/api/campaigns")
    def list_campaigns() -> list[dict]:
        return service.campaigns()

    @app.post("/api/campaigns")
    def new_campaign(body: dict[str, Any]) -> dict:
        return service.save_campaign(body)

    @app.patch("/api/campaigns/{campaign_id}")
    def edit_campaign(campaign_id: int, body: dict[str, Any]) -> dict:
        return service.save_campaign(body, campaign_id)

    @app.post("/api/campaigns/{campaign_id}/banner")
    def banner(campaign_id: int, image: Annotated[UploadFile, File()]) -> dict:
        temp = config.media / "uploads" / f"{secrets.token_hex(8)}.img"
        temp.parent.mkdir(parents=True, exist_ok=True)
        try:
            with temp.open("wb") as out:
                shutil.copyfileobj(image.file, out, 1024 * 1024)
            return service.set_banner(campaign_id, temp)
        finally:
            temp.unlink(missing_ok=True)

    # ---------- выпуск и деньги ----------

    @app.get("/api/posts")
    def posts() -> list[dict]:
        return service.posts()

    @app.patch("/api/posts/{post_id}")
    def edit_post(post_id: int, patch: PostPatch) -> dict:
        return service.edit_post(post_id, patch.model_dump(exclude_none=True))

    @app.post("/api/posts/{post_id}/now")
    def publish_now(post_id: int) -> dict:
        service._need("posts", post_id, "Выпуск")
        return {"job": jobs.add("publish", post_id=post_id)}

    @app.delete("/api/posts/{post_id}")
    def drop_post(post_id: int) -> dict:
        service.drop_post(post_id)
        return {"ok": True}

    @app.get("/api/money")
    def money() -> dict:
        return service.money()

    # ---------- файлы ----------

    def stored(path: str | None, kind: str, name: str | None = None) -> FileResponse:
        if not path or not Path(path).is_file():
            raise NotFound("Файл ещё не готов")
        return FileResponse(
            path, media_type=kind, filename=name, content_disposition_type="attachment" if name else "inline"
        )

    @app.get("/media/piece/{moment_id}")
    def piece(moment_id: int) -> FileResponse:
        row = db.one("SELECT path FROM pieces WHERE moment_id=?", [moment_id])
        return stored(row and row["path"], "video/mp4")

    @app.get("/media/frame/{moment_id}")
    def frame(moment_id: int) -> FileResponse:
        row = service._need("moments", moment_id, "Момент")
        return stored(str(service._folder(row["stream_id"]) / f"frame-{moment_id}.jpg"), "image/jpeg")

    @app.get("/media/clip/{render_id}")
    def clip(render_id: int, save: bool = False) -> FileResponse:
        row = service._need("renders", render_id, "Ролик")
        name = f"vzhuh-{row['moment_id']}-{row['variant']}.mp4" if save else None
        return stored(row["path"], "video/mp4", name)

    @app.get("/media/banner/{campaign_id}")
    def banner_image(campaign_id: int) -> FileResponse:
        return stored(service._need("campaigns", campaign_id, "Кампания")["banner_path"], "image/png")

    # ---------- аккаунты площадок ----------

    @app.get("/oauth/{name}/start")
    def oauth_start(name: str) -> RedirectResponse:
        if name not in ("youtube", "tiktok"):
            raise NotFound("Такой площадки нет")
        return RedirectResponse(service.accounts.start(name))

    @app.get("/oauth/{name}/callback")
    def oauth_done(name: str, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
        if name not in ("youtube", "tiktok"):
            raise NotFound("Такой площадки нет")
        if error or not code:
            return RedirectResponse("/#settings-denied")
        service.accounts.finish(name, code, state)
        return RedirectResponse("/#settings-ok")

    @app.delete("/api/accounts/{name}")
    def oauth_out(name: str) -> dict:
        service.accounts.sign_out(name)
        return {"ok": True}

    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
