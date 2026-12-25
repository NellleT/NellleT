"""Сценарии сайта: разобрать эфир, собрать ролик, выпустить, посчитать деньги."""

from __future__ import annotations

import contextlib
import logging
import re
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import adclip, campaigns, captions, highlights, layout, media, overlay, planner, policy, render, speech, trends
from . import chat as chat_mod
from .config import Config
from .db import Database, now
from .oauth import Accounts
from .policy import Rect
from .publish import ROUTES, PublishError, Sent
from .publish.telegram import Telegram, TelegramRoute
from .publish.tiktok import TikTokRoute
from .publish.uploadpost import UploadPostRoute
from .publish.youtube import YouTubeRoute
from .sources import Source, SourceError
from .sources.demo import DemoSource
from .sources.web import FileSource, WebSource, platform_of

log = logging.getLogger(__name__)
Report = Callable[[float, str], None]
PAD = 20  # запас вокруг момента, чтобы границы можно было двигать без новой загрузки

DEFAULTS = {
    "autopilot": 1,  # 0 - только показывать, 1 - собирать и спрашивать, 2 - выпускать самому
    "score_from": 60,
    "per_stream": 3,
    "platforms": ["youtube", "tiktok"],
    "routes": {"youtube": "manual", "tiktok": "manual"},
    "slots": ["12:10", "16:40", "19:20", "21:50"],
    "audience_tz": "Europe/Moscow",
    "fresh": {"youtube": None, "tiktok": None},  # с какого дня разгоняем новый аккаунт
    "subtitles": True,
    "beep": True,
    "usd_rub": 82.05,
    "usd_rub_at": "2026-12-25",
}


class ServiceError(ValueError):
    """Так сделать нельзя; текст показывается человеку."""


class NotFound(ServiceError):
    pass


#: Сколько чужих плашек можно заклеить на одном кадре.
MAX_COVERS = 6


def _spot(box: dict, least: float, error: str) -> dict:
    """Рамка на исходном кадре в долях от его сторон."""
    out = {k: min(max(float(box[k]), 0), 1) for k in "xywh"}
    if min(out["w"], out["h"]) < least or out["x"] + out["w"] > 1.001 or out["y"] + out["h"] > 1.001:
        raise ServiceError(error)
    return out


# Человек ещё не решил: свежие моменты и то, что автопилот собрал, но никуда не поставил.
WAITING = "(m.status='new' OR (m.status='kept' AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.moment_id=m.id)))"


def quiet(_: float, __: str = "") -> None:
    """Отчёт о ходе работы, который никому не нужен."""


class Service:
    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db
        self.accounts = Accounts(config, db)
        self.bot = Telegram(config)
        #: Очередь подставляет сюда свою функцию; в тестах задачи можно выполнять на месте.
        self.enqueue: Callable[..., int] = lambda kind, **payload: 0
        #: Кто из Twitch в эфире сейчас и с какого времени.
        self.live: dict[str, int] = {}

    # ---------- настройки ----------

    def settings(self) -> dict:
        return {**DEFAULTS, **(self.db.setting("main") or {})}

    def save_settings(self, patch: dict) -> dict:
        new = {**self.settings(), **{k: v for k, v in patch.items() if k in DEFAULTS}}
        new["autopilot"] = min(max(int(new["autopilot"]), 0), 2)
        new["score_from"] = min(max(int(new["score_from"]), 0), 100)
        new["per_stream"] = min(max(int(new["per_stream"]), 1), 20)
        new["usd_rub"] = float(new["usd_rub"])
        if new["usd_rub"] <= 0:
            raise ServiceError("Курс должен быть больше нуля")
        new["platforms"] = [p for p in policy.PLATFORMS if p in new["platforms"]]
        if not new["platforms"]:
            raise ServiceError("Оставь хотя бы одну площадку")
        for platform, route in new["routes"].items():
            if platform not in ROUTES or route not in ROUTES[platform]:
                raise ServiceError("Неизвестный способ публикации")
        slots = sorted(set(new["slots"]))
        if not slots or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", s) for s in slots):
            raise ServiceError("Время пиши как 19:20")
        new["slots"] = slots
        try:
            ZoneInfo(new["audience_tz"])
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ServiceError("Не знаю такого часового пояса") from exc
        try:
            fresh = new["fresh"] or {}
            new["fresh"] = {p: str(date.fromisoformat(fresh[p])) if fresh.get(p) else None for p in policy.PLATFORMS}
        except (TypeError, ValueError) as exc:
            raise ServiceError("День начала разгона пиши как 2026-12-25") from exc
        self.db.save_setting("main", new)
        return new

    @property
    def fx(self) -> dict[str, float]:
        return {"RUB": 1.0, "USD": self.settings()["usd_rub"], "USDT": self.settings()["usd_rub"]}

    # ---------- каналы ----------

    def channel(self, channel_id: str) -> dict:
        return self._need("channels", channel_id, "Канал")

    def save_channel(self, platform: str, login: str, name: str, url: str = "", **more) -> str:
        key = f"{platform}:{login.lower()}"
        self.db.insert(
            "channels",
            ignore=True,
            id=key,
            platform=platform,
            login=login.lower(),
            name=name,
            url=url,
            created_at=now(),
        )
        self.db.update("channels", key, name=name, **({"url": url} if url else {}), **more)
        return key

    def watch(self, platform: str, login: str, name: str | None = None) -> str:
        """Добавляет канал на радар и следит за его эфирами."""
        roots = {
            "twitch": "https://www.twitch.tv/",
            "youtube": "https://www.youtube.com/@",
            "kick": "https://kick.com/",
        }
        if platform not in roots:
            raise ServiceError("Такую площадку пока не умею")
        if not re.fullmatch(r"[\w.-]{2,60}", login):
            raise ServiceError("Проверь имя канала")
        return self.save_channel(platform, login, name or login, roots[platform] + login, watch=1)

    def edit_channel(self, channel_id: str, patch: dict) -> dict:
        self.channel(channel_id)
        allowed = {k: patch[k] for k in ("rights", "rights_note", "watch", "look") if patch.get(k) is not None}
        if allowed.get("rights", "unknown") not in planner.RIGHTS:
            raise ServiceError("Неизвестный статус разрешения")
        if "watch" in allowed:
            allowed["watch"] = int(bool(allowed["watch"]))
        self.db.update("channels", channel_id, **allowed)
        return self.channel(channel_id)

    def radar(self) -> dict:
        """Каналы по порядку, в котором за них стоит браться."""
        at, conf = now(), self.settings()
        snaps, clips = {}, {}
        for row in self.db.all("SELECT * FROM snapshots WHERE ts>? ORDER BY ts", [at - 8 * campaigns.DAY]):
            snaps.setdefault(row["channel_id"], []).append(row)
        all_clips = self.db.all("SELECT * FROM viewer_clips WHERE created_at>?", [at - 8 * campaigns.DAY])
        for row in all_clips:
            clips.setdefault(row["channel_id"], []).append(row)
        perf = planner.performance(
            self.db.all(
                "SELECT p.*, s.channel_id FROM posts p JOIN moments m ON m.id=p.moment_id "
                "JOIN streams s ON s.id=m.stream_id"
            )
        )
        offers = self.campaigns()
        out = []
        for ch in self.db.all("SELECT * FROM channels"):
            info = trends.heat(snaps.get(ch["id"], []), clips.get(ch["id"], []), at)
            offer = planner.best_campaign(offers, ch["id"], conf["platforms"], self.fx)
            rights = self._rights(ch, offer)
            rub = planner.income(offer, conf["platforms"], self.fx)
            out.append(
                {
                    **ch,
                    **info,
                    "rights_now": rights,
                    "performance": perf.get(ch["id"]),
                    "rub_per_1000": round(rub, 2),
                    "campaign": offer["name"] if offer else None,
                    "priority": planner.priority(info["heat"], rights, perf.get(ch["id"], 1.0), rub),
                }
            )
        out.sort(key=lambda r: (-r["priority"], -r["heat"]))
        return {"channels": out, "topics": trends.topics(all_clips, at)}

    # ---------- эфиры ----------

    def source(self, stream: dict) -> Source:
        if stream["source"] == "demo":
            return DemoSource(self.config)
        return FileSource(self.config) if stream["source"] == "file" else WebSource(self.config)

    def add_link(self, url: str) -> int:
        url = url.strip()
        if url.startswith("demo:"):
            source, maker = "demo", DemoSource(self.config)
        else:
            platform_of(url)
            source, maker = "web", WebSource(self.config)
        info = maker.info(url)
        channel = self.save_channel(info.platform, info.login, info.name)
        known = self.db.one("SELECT id FROM streams WHERE channel_id=? AND external_id=?", [channel, info.external_id])
        if known:
            return known["id"]
        stream_id = self.db.insert(
            "streams",
            channel_id=channel,
            source=source,
            external_id=info.external_id,
            url=info.url,
            title=info.title,
            game=info.game,
            started_at=info.started_at,
            duration=info.duration,
            status="queued",
            created_at=now(),
        )
        self.enqueue("ingest", stream_id=stream_id)
        return stream_id

    def add_file(self, video: Path, name: str, streamer: str, chat: Path | None = None) -> int:
        info = media.probe(video, self.config.ffprobe)
        if not info.width or info.duration < 5:
            raise ServiceError("В файле нет видео или оно короче 5 секунд")
        login = re.sub(r"\W+", "_", streamer.strip().lower()) or "bez_imeni"
        channel = self.save_channel("file", login, streamer.strip() or "Без имени")
        stream_id = self.db.insert(
            "streams",
            channel_id=channel,
            source="file",
            external_id=video.stem,
            title=Path(name).stem,
            duration=info.duration,
            video_path=str(video),
            chat_path=str(chat) if chat else None,
            status="queued",
            created_at=now(),
        )
        self.enqueue("ingest", stream_id=stream_id)
        return stream_id

    def drop_stream(self, stream_id: int) -> None:
        self._need("streams", stream_id, "Эфир")
        if self.db.one(
            "SELECT 1 AS yes FROM posts p JOIN moments m ON m.id=p.moment_id WHERE m.stream_id=?", [stream_id]
        ):
            raise ServiceError("По этому эфиру уже есть выпуски, без них сломается счёт денег")
        self.db.run("DELETE FROM streams WHERE id=?", [stream_id])
        shutil.rmtree(self._folder(stream_id), ignore_errors=True)

    def _folder(self, stream_id: int) -> Path:
        return self.config.media / f"stream-{int(stream_id)}"

    def ingest(self, stream_id: int, report: Report = quiet) -> None:
        """Чат и звук, поиск моментов, черновые подписи. Видео ещё не качается."""
        stream = self._need("streams", stream_id, "Эфир")
        source, folder = self.source(stream), self._folder(stream_id)
        self.db.update("streams", stream_id, status="working")
        try:
            report(0.05, "Беру чат")
            path = self._recorded_chat(stream) or source.chat(stream, folder)
            messages = chat_mod.load(path) if path else []
            report(0.3, "Слушаю звук")
            loud = source.loudness(stream, folder)
            if not messages and loud is None:
                raise ServiceError("Нет ни чата, ни звука: искать моменты не по чему")
            report(0.8, "Ищу моменты")
            found = highlights.detect(
                messages,
                stream["duration"],
                loud=loud,
                clips=self._viewer_clips(stream),
                hot_words=[t["word"] for t in self.radar()["topics"]],
            )
        except Exception:
            self.db.update("streams", stream_id, status="failed")
            raise
        self.db.run("DELETE FROM moments WHERE stream_id=? AND status='new'", [stream_id])
        for moment in found.moments:
            self._add_moment(stream, asdict(moment), messages)
        analysis = found.as_dict()
        analysis.pop("moments")
        self.db.update("streams", stream_id, status="ready", analysis=analysis, chat_path=str(path) if path else None)
        for row in self.db.all(
            "SELECT id FROM moments WHERE stream_id=? AND status='new' ORDER BY score DESC", [stream_id]
        ):
            self.enqueue("prepare", moment_id=row["id"])
        report(1, f"Нашёл моментов: {len(found.moments)}")

    def _recorded_chat(self, stream: dict) -> Path | None:
        """Чат, который сайт сам записал во время эфира: начало трансляции должно совпасть с началом записи."""
        login = stream["channel_id"].split(":", 1)[1]
        for path in (self.config.media / "live").glob(f"{login}-*.jsonl"):
            began = int(path.stem.rsplit("-", 1)[1])
            if stream["started_at"] and abs(began - stream["started_at"]) < 600 and path.stat().st_size:
                return path
        return None

    def _viewer_clips(self, stream: dict) -> list[highlights.ViewerClip]:
        rows = self.db.all(
            "SELECT * FROM viewer_clips WHERE channel_id=? AND vod_id=? AND vod_offset IS NOT NULL",
            [stream["channel_id"], stream["external_id"]],
        )
        return [highlights.ViewerClip(r["vod_offset"], r["duration"], r["views"]) for r in rows]

    # ---------- моменты ----------

    def _add_moment(self, stream: dict, moment: dict, messages: list | None = None, status: str = "new") -> int:
        ch = self.channel(stream["channel_id"])
        near = [m.text for m in messages or [] if moment["peak"] <= m.t <= moment["peak"] + 20]
        facts = captions.Facts(
            name=ch["name"],
            game=stream["game"],
            stream_title=stream["title"],
            quote=moment["quote"],
            reasons=moment["reasons"],
            chat=near,
        )
        text = captions.template(facts)
        conf = self.settings()
        offer = planner.best_campaign(self.campaigns(), ch["id"], conf["platforms"], self.fx)
        look = ch["look"] or {}
        edit = {
            "layout": look.get("layout") or ("split" if look.get("cam") else "blur"),
            "cam": look.get("cam"),
            "focus": None,
            "hook": text.hook,
            "titles": text.titles,
            "title": text.titles[0],
            "tags": text.tags,
            "author": text.author,
            "subs": conf["subtitles"],
            "beep": conf["beep"],
            "words": [],
            "banner": None,
            "cover": look.get("cover"),
            "chat": near[:40],
        }
        return self.db.insert(
            "moments",
            stream_id=stream["id"],
            peak=moment["peak"],
            start=moment["start"],
            end=moment["end"],
            score=moment["score"],
            reasons=moment["reasons"],
            quote=moment["quote"],
            status=status,
            edit=self._place(edit, offer, moment),
            campaign_id=offer["id"] if offer else None,
            created_at=now(),
        )

    def add_moment(self, stream_id: int, start: float, end: float) -> int:
        """Кусок, который человек вырезал сам."""
        stream = self._need("streams", stream_id, "Эфир")
        start, end = self._borders(stream, start, end)
        path = stream.get("chat_path")
        messages = chat_mod.load(Path(path)) if path and Path(path).is_file() else []
        inside = [m for m in messages if start <= m.t < end + 10]
        moment = {
            "peak": (start + end) / 2,
            "start": start,
            "end": end,
            "score": 0,
            "reasons": [{"kind": "manual", "text": "Вырезано руками"}],
            "quote": chat_mod.top_quote(inside),
        }
        moment_id = self._add_moment(stream, moment, messages, status="kept")
        self.enqueue("prepare", moment_id=moment_id)
        return moment_id

    @staticmethod
    def _borders(stream: dict, start: float, end: float) -> tuple[float, float]:
        start, end = max(float(start), 0), min(float(end), stream["duration"] or float(end))
        if end - start < 3:
            raise ServiceError("Кусок короче трёх секунд")
        if end - start > 180:
            raise ServiceError("Длиннее трёх минут Shorts не примет")
        return round(start, 2), round(end, 2)

    def edit_moment(self, moment_id: int, patch: dict) -> dict:
        moment, stream, ch, _ = self._context(moment_id)
        values: dict = {}
        if patch.get("status"):
            if patch["status"] not in ("new", "kept", "trash"):
                raise ServiceError("Неизвестное решение")
            values["status"] = patch["status"]
        if patch.get("start") is not None or patch.get("end") is not None:
            values["start"], values["end"] = self._borders(
                stream,
                patch.get("start") if patch.get("start") is not None else moment["start"],
                patch.get("end") if patch.get("end") is not None else moment["end"],
            )
        if "campaign_id" in patch:
            values["campaign_id"] = patch["campaign_id"]
        edit = {**moment["edit"], **self._clean_edit(patch.get("edit") or {})}
        offer = self.campaign(values.get("campaign_id", moment["campaign_id"]))
        values["edit"] = self._place(edit, offer, {**moment, **values})
        self.db.update("moments", moment_id, **values)
        # Вебка и реклама у стримера стоят на одном месте: рамки достаточно показать один раз.
        shown = {k: edit[k] for k in ("cam", "layout", "cover") if k in (patch.get("edit") or {})}
        if shown:
            self.db.update("channels", ch["id"], look={**(ch["look"] or {}), **shown})
        if "cover" in shown:
            self._cover_others(ch["id"], moment, edit["cover"])
        if values.get("start", moment["start"]) != moment["start"] or values.get("end", moment["end"]) != moment["end"]:
            piece = self.db.one("SELECT * FROM pieces WHERE moment_id=?", [moment_id])
            if piece and (values["start"] < piece["start"] or values["end"] > piece["end"]):
                self.enqueue("prepare", moment_id=moment_id)
        return self.moment(moment_id)

    def _cover_others(self, channel_id: str, seen: dict, cover: list | None) -> None:
        """Та же реклама висит и на соседних моментах. Уже поставленные в выпуск ролики не трогает."""
        rows = self.db.all(
            "SELECT m.id, m.edit FROM moments m JOIN streams s ON s.id=m.stream_id WHERE s.channel_id=? AND m.id!=? "
            "AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.moment_id=m.id)",
            [channel_id, seen["id"]],
        )
        before = seen["edit"].get("cover")
        for row in rows:
            if row["edit"].get("cover") in (None, before):
                self.db.update("moments", row["id"], edit={**row["edit"], "cover": cover})

    @staticmethod
    def _clean_edit(edit: dict) -> dict:
        keys = ("layout", "cam", "cover", "focus", "hook", "title", "tags", "subs", "beep", "banner", "words")
        out = {k: v for k, v in edit.items() if k in keys}
        if out.get("layout", "blur") not in layout.LAYOUTS:
            raise ServiceError("Неизвестная раскладка")
        for text, limit in (("hook", 80), ("title", 150)):
            if text in out:
                out[text] = " ".join(str(out[text]).split())[:limit]
        if "hook" in out:
            out["hook"] = overlay.drawable(out["hook"])
        if "tags" in out:
            out["tags"] = [t for t in (captions.TAG.sub("", str(t).lower()) for t in out["tags"]) if t][:8]
        if out.get("cam"):
            out["cam"] = _spot(out["cam"], 0.04, "Рамка вебки выходит за кадр или слишком мала")
        if out.get("cover"):
            if len(out["cover"]) > MAX_COVERS:
                raise ServiceError(f"Больше {MAX_COVERS} пятен на кадр не ставлю")
            out["cover"] = [_spot(c, 0.02, "Пятно выходит за кадр или слишком мало") for c in out["cover"]]
        if out.get("focus") is not None and "focus" in out:
            out["focus"] = min(max(float(out["focus"]), 0), 1)
        if out.get("banner"):
            spot = out["banner"]
            wide = min(max(float(spot["w"]), 0.2), 1)
            out["banner"] = {
                "w": wide,
                "h": min(max(float(spot["h"]), 0.01), 0.6),
                "x": min(max(float(spot["x"]), 0), 1 - wide),
                "y": min(max(float(spot["y"]), 0), 0.95),
                "from": min(max(float(spot.get("from", render.HOOK_SECONDS)), 0), 10),
                "moved": bool(spot.get("moved")),
                "at": min(max(float(spot.get("at") or 0), 0), 180),
                "at_set": bool(spot.get("at_set")),
                "modes": {
                    p: mode if (mode := (spot.get("modes") or {}).get(p)) in ("card", "insert") else "overlay"
                    for p in policy.PLATFORMS
                },
            }
        if "words" in out:
            out["words"] = [
                {"t": round(float(w["t"]), 2), "d": round(float(w["d"]), 2), "w": str(w["w"])[:40]}
                for w in (out["words"] or [])[:2000]
            ]
        return out

    def _place(self, edit: dict, offer: dict | None, moment: dict) -> dict:
        """Ставит баннер сам, пока человек не подвинул его руками."""
        cam = Rect(**edit["cam"]) if edit.get("cam") else None
        if edit["layout"] == "split" and not cam:
            edit["layout"] = "blur"
        if not offer or not offer["banner_path"]:
            edit["banner"] = None
            return edit
        spot, need = edit.get("banner") or {}, offer["rules"].get("banner") or {}
        window = need.get("insert")
        if bool(window) != ("insert" in (spot.get("modes") or {}).values()):
            spot = {}  # баннер и вставка стоят по-разному, прошлое место не подходит
        if window:
            if not spot.get("moved"):
                spot = {**spot, **layout.place_insert(self._banner_aspect(offer, 0.9))}
            length = moment["end"] - moment["start"]
            if not spot.get("at_set"):
                # Прямо перед развязкой: досмотреть хочется сильнее всего.
                first, last = campaigns.insert_window(window, length)
                spot["at"] = min(max(moment["peak"] - moment["start"] - 1, first), last)
            spot["at"] = round(min(max(spot["at"], 0.5), length - 0.5), 2)
            edit["banner"] = {**spot, "modes": dict.fromkeys(policy.PLATFORMS, "insert"), "from": 0}
            return edit
        if not spot.get("moved"):
            focus = edit["focus"] if edit.get("focus") is not None else layout.focus_past(cam, edit["layout"], 16 / 9)
            place = layout.place_banner(
                edit["layout"],
                self._banner_aspect(offer, 0.8),
                list(policy.PLATFORMS),
                cam=cam,
                focus=focus,
                least=need.get("width") or 0,
            )
            spot = {**spot, **place}
        spot.setdefault("modes", {"youtube": "overlay" if need.get("whole_clip") else "card", "tiktok": "overlay"})
        spot.setdefault("from", min(need.get("from") or render.HOOK_SECONDS, render.HOOK_SECONDS))
        edit["banner"] = spot
        return edit

    @staticmethod
    def _banner_aspect(offer: dict, width: float) -> float:
        """Соотношение сторон баннера вместе с полоской пометки под ним."""
        from PIL import Image

        with Image.open(offer["banner_path"]) as img:
            return img.width / (img.height + overlay.BAR * img.width / (policy.WIDTH * width))

    def prepare(self, moment_id: int, report: Report = quiet) -> None:
        """Качает кусок видео под момент, снимает кадр и расшифровывает речь."""
        moment, stream, _, _ = self._context(moment_id)
        piece = self.db.one("SELECT * FROM pieces WHERE moment_id=?", [moment_id])
        covered = piece and piece["start"] <= moment["start"] and piece["end"] >= moment["end"]
        if not covered or not Path(piece["path"]).is_file():
            report(0.05, "Качаю кусок записи")
            start = max(moment["start"] - PAD, 0)
            end = min(moment["end"] + PAD, stream["duration"] or moment["end"] + PAD)
            out = self._folder(stream["id"]) / f"piece-{moment_id}-{start:.0f}-{end:.0f}.mp4"
            path, start, end = self.source(stream).piece(stream, start, end, out)
            self.db.run(
                "INSERT OR REPLACE INTO pieces(moment_id, path, start, end) VALUES(?, ?, ?, ?)",
                [moment_id, str(path), start, end],
            )
            self._forget(piece, path)
            piece = {"path": str(path), "start": start, "end": end}
        report(0.7, "Снимаю кадр")
        at = min(max(moment["peak"], moment["start"]), moment["end"]) + 0.6 - piece["start"]
        media.frame(
            Path(piece["path"]), at, self._folder(stream["id"]) / f"frame-{moment_id}.jpg", ffmpeg=self.config.ffmpeg
        )
        edit = moment["edit"]
        if not edit.get("words") and self.settings()["subtitles"]:
            report(0.75, "Расшифровываю речь")
            edit["words"] = self._listen(stream, piece)
            self.db.update("moments", moment_id, edit=edit)
        report(1, "Готово")

    def _listen(self, stream: dict, piece: dict) -> list[dict]:
        """Слова со временем от начала эфира: тогда границы можно двигать, не распознавая заново."""
        if stream["source"] == "demo":
            from .sources import demo

            show = demo.show_of(stream)
            return [w for e in show.events if piece["start"] <= e.at <= piece["end"] for w in demo.speech(show, e)]
        if not speech.available():
            return []
        words = speech.transcribe(
            Path(piece["path"]), 0, piece["end"] - piece["start"], self.config.whisper_model, self.config.ffmpeg
        )
        return [{"t": round(w.t + piece["start"], 2), "d": w.d, "w": w.w} for w in words]

    def rewrite(self, moment_id: int) -> dict:
        """Новые подписи: Claude, если подключён, иначе шаблоны."""
        moment, stream, ch, _ = self._context(moment_id)
        edit = moment["edit"]
        best = self.db.all(
            "SELECT m.edit, p.views FROM posts p JOIN moments m ON m.id=p.moment_id JOIN streams s ON s.id=m.stream_id "
            "WHERE s.channel_id=? AND p.status='live' ORDER BY p.views DESC LIMIT 5",
            [ch["id"]],
        )
        inside = [w["w"] for w in edit.get("words") or [] if moment["start"] <= w["t"] <= moment["end"]]
        facts = captions.Facts(
            name=ch["name"],
            game=stream["game"],
            stream_title=stream["title"],
            quote=moment["quote"],
            reasons=moment["reasons"],
            speech=" ".join(inside),
            chat=edit.get("chat") or [],
            best_titles=[r["edit"].get("title", "") for r in best],
            shown=edit.get("offered") or edit.get("titles") or [],
        )
        text = (
            captions.with_claude(facts, self.config.claude_model)
            if self.config.claude_model
            else captions.template(facts)
        )
        # Следующее нажатие покажет другое, а когда шаблоны кончатся, пойдёт по кругу.
        again = set(text.titles) & set(facts.shown)
        edit |= {
            "offered": text.titles if again else [*facts.shown, *text.titles][-30:],
            "titles": text.titles,
            "title": text.titles[0],
            "hook": text.hook,
            "tags": text.tags,
            "author": text.author,
        }
        self.db.update("moments", moment_id, edit=edit)
        return self.moment(moment_id)

    # ---------- сборка ----------

    def _spec(self, moment: dict, offer: dict | None, platform: str) -> str:
        edit = moment["edit"]
        used = {k: edit.get(k) for k in ("layout", "cam", "focus", "hook", "subs", "beep")}
        used["cover"] = edit.get("cover") or []
        spot = edit.get("banner") or {}
        mode = (spot.get("modes") or {}).get(platform, "overlay")
        # Кто и как поставил баннер, на картинку не влияет: важно только место и время показа.
        when = {"overlay": ["from"], "insert": ["at"]}.get(mode, [])
        spot = spot and [mode, *(spot.get(k) for k in ("x", "y", "w", "h", *when))]
        words = (
            edit.get("words") if edit.get("subs") else [w for w in edit.get("words") or [] if speech.is_swear(w["w"])]
        )
        stamp = (
            Path(offer["banner_path"]).stat().st_mtime
            if offer and offer["banner_path"] and Path(offer["banner_path"]).is_file()
            else 0
        )
        return render.fingerprint(
            start=moment["start"],
            end=moment["end"],
            edit=used,
            words=words,
            # Площадки отличаются только показом баннера и верхним полем. Совпали - файл подойдёт обеим.
            banner=spot,
            top=policy.PLATFORMS[platform].ui[0],
            campaign=offer and offer["id"],
            stamp=stamp,
            label=offer and self._label(offer),
        )

    @staticmethod
    def _label(offer: dict) -> str:
        return offer["label"] or "Реклама"

    def build(self, moment_id: int, platform: str, report: Report = quiet) -> dict:
        """Готовый ролик под площадку. Если правок не было, берёт уже собранный."""
        if platform not in policy.PLATFORMS:
            raise ServiceError("Неизвестная площадка")
        moment, stream, _, offer = self._context(moment_id)
        spec = self._spec(moment, offer, platform)
        ready = self._ready(moment_id, platform, spec)
        if ready:
            return ready
        self.prepare(moment_id, lambda part, note="": report(part * 0.25, note))
        moment = self.db.one("SELECT * FROM moments WHERE id=?", [moment_id])
        spec = self._spec(moment, offer, platform)
        piece = self.db.one("SELECT * FROM pieces WHERE moment_id=?", [moment_id])
        edit, spot = moment["edit"], moment["edit"].get("banner") or {}
        info = media.probe(Path(piece["path"]), self.config.ffprobe)
        frame = info.width / info.height
        cam = Rect(**edit["cam"]) if edit.get("cam") else None
        focus = edit["focus"] if edit.get("focus") is not None else layout.focus_past(cam, edit["layout"], frame)
        length = moment["end"] - moment["start"]
        words = [
            speech.Word(max(w["t"] - moment["start"], 0), w["d"], w["w"])
            for w in edit.get("words") or []
            if moment["start"] - 0.1 <= w["t"] < moment["end"]
        ]
        job = render.Job(
            source=Path(piece["path"]),
            start=moment["start"] - piece["start"],
            duration=length,
            platform=platform,
            kind=edit["layout"],
            cam=cam,
            focus=focus,
            hook=edit.get("hook") or "",
            words=words if edit.get("subs") else [w for w in words if speech.is_swear(w.w)],
            draw_words=bool(edit.get("subs")),
            beep=bool(edit.get("beep")),
            banner=Path(offer["banner_path"]) if offer and spot else None,
            banner_box=spot or None,
            banner_mode=(spot.get("modes") or {}).get(platform, "overlay"),
            banner_from=float(spot.get("from", render.HOOK_SECONDS)),
            banner_video=Path(offer["banner_video"]) if offer and spot and offer["banner_video"] else None,
            insert_at=float(spot.get("at") or 0),
            insert_seconds=float(offer["banner_seconds"]) if offer else 0,
            label=self._label(offer) if offer else "",
            cover=[Rect(**c) for c in edit.get("cover") or []],
        )
        out = self._folder(stream["id"]) / f"clip-{moment_id}-{platform}-{spec}.mp4"
        twin = self.db.one("SELECT * FROM renders WHERE moment_id=? AND spec=?", [moment_id, spec])
        if twin and Path(twin["path"]).is_file():
            shutil.copyfile(twin["path"], out)
            return self._save_render(moment_id, platform, out, twin["duration"], spec)
        report(0.3, "Собираю ролик")
        made = render.run(
            job,
            out,
            ffmpeg=self.config.ffmpeg,
            ffprobe=self.config.ffprobe,
            preset=self.config.x264_preset,
            progress=lambda part: report(0.3 + 0.7 * part, "Собираю ролик"),
        )
        return self._save_render(moment_id, platform, out, made.duration, spec)

    @staticmethod
    def _forget(old: dict | None, new: Path) -> None:
        """Убирает прошлую версию файла.

        У каждой версии своё имя: старая может играть в браузере, и Windows не дала бы её заменить.
        Свою запись, загруженную с диска, не трогаем никогда.
        """
        path = Path(old["path"]) if old else new
        if path != new and path.name.startswith(("piece-", "clip-")):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)

    def _save_render(self, moment_id: int, platform: str, path: Path, duration: float, spec: str) -> dict:
        old = self.db.one("SELECT path FROM renders WHERE moment_id=? AND variant=?", [moment_id, platform])
        self.db.run(
            "INSERT OR REPLACE INTO renders(moment_id, variant, path, duration, spec, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            [moment_id, platform, str(path), duration, spec, now()],
        )
        self._forget(old, path)
        return self._ready(moment_id, platform, spec) or {}

    def _ready(self, moment_id: int, platform: str, spec: str) -> dict | None:
        row = self.db.one("SELECT * FROM renders WHERE moment_id=? AND variant=?", [moment_id, platform])
        return row if row and row["spec"] == spec and Path(row["path"]).is_file() else None

    # ---------- проверка и показ ----------

    @staticmethod
    def _rights(ch: dict, offer: dict | None) -> str:
        """Платная кампания самого стримера заодно и есть разрешение."""
        paid = offer and offer["category"] == "streamer" and ch["id"] in (offer["rules"].get("channels") or [])
        return "campaign" if paid and ch["rights"] in ("unknown", "asked") else ch["rights"]

    def checks(self, moment: dict, stream: dict, ch: dict, offer: dict | None, platform: str) -> list[campaigns.Check]:
        spot = moment["edit"].get("banner")
        mode = ((spot or {}).get("modes") or {}).get(platform, "overlay")
        out = campaigns.check(
            offer,
            campaigns.ClipFacts(
                platform=platform,
                duration=moment["end"] - moment["start"],
                created_at=stream["started_at"] or stream["created_at"],
                rights=self._rights(ch, offer),
                banner=bool(spot),
                banner_mode=mode,
                banner_from=float((spot or {}).get("from", 0)),
                banner_width=float((spot or {}).get("w", 1)),
                insert_at=float((spot or {}).get("at") or 0),
                insert_seconds=float(offer["banner_seconds"]) if offer and mode == "insert" else 0,
                ads_seen=moment["edit"].get("cover") is not None,
            ),
        )
        twin = self.db.one(
            "SELECT m.id FROM moments m JOIN posts p ON p.moment_id=m.id AND p.platform=? AND p.status!='failed' "
            "WHERE m.stream_id=? AND m.id!=? AND min(m.end, ?) - max(m.start, ?) > 0.5 * (? - ?)",
            [platform, stream["id"], moment["id"], moment["end"], moment["start"], moment["end"], moment["start"]],
        )
        if twin:
            out.append(campaigns.Check("stop", "duplicate", "Почти такой же кусок уже выпущен на этой площадке"))
        if {r["kind"] for r in moment["reasons"]} == {"voice"}:
            # Громким бывает и крик, и реклама с музыкой. Без реакции людей автопилот такое не выпускает.
            out.append(campaigns.Check("warn", "loud_only", "Найдено только по громкости, реакции зрителей не видно"))
        return out

    def moment(self, moment_id: int) -> dict:
        moment, stream, ch, offer = self._context(moment_id)
        return self._view(moment, stream, ch, offer)

    def _view(self, moment: dict, stream: dict, ch: dict, offer: dict | None) -> dict:
        folder = self._folder(stream["id"])
        piece = self.db.one("SELECT start, end FROM pieces WHERE moment_id=?", [moment["id"]])
        versions = {}
        for key in self.settings()["platforms"]:
            found = self.checks(moment, stream, ch, offer, key)
            ready = self._ready(moment["id"], key, self._spec(moment, offer, key))
            versions[key] = {
                "checks": [asdict(c) for c in found],
                "verdict": campaigns.verdict(found),
                "render": ready["id"] if ready else None,
                "text": self._text(moment["edit"], key, ch["name"], ch["url"], offer),
            }
        return {
            **moment,
            "channel": {k: ch[k] for k in ("id", "name", "platform", "rights", "url")},
            "stream": {k: stream[k] for k in ("id", "title", "game", "duration", "started_at", "source")},
            "campaign": {
                **{k: offer[k] for k in ("id", "name", "category")},
                "label": self._label(offer),
                "seconds": offer["banner_seconds"],
                # У каждой загрузки своё имя файла: по нему страница узнаёт, что баннер заменили.
                "file": Path(offer["banner_path"]).stem if offer["banner_path"] else "",
            }
            if offer
            else None,
            "piece": piece,
            "frame": (folder / f"frame-{moment['id']}.jpg").is_file(),
            "versions": versions,
            "posts": self.db.all(
                "SELECT id, platform, status, at, views, url FROM posts WHERE moment_id=?", [moment["id"]]
            ),
        }

    def moments(self, *, status: str | None = None, stream_id: int | None = None) -> list[dict]:
        where, args = ["1=1"], []
        if status:
            where.append("m.status=?")
            args.append(status)
        if stream_id:
            where.append("m.stream_id=?")
            args.append(stream_id)
        rows = self.db.all(
            f"SELECT m.* FROM moments m JOIN streams s ON s.id=m.stream_id "
            f"WHERE s.status!='past' AND {' AND '.join(where)} ORDER BY m.stream_id, m.start",
            args,
        )
        streams = {s["id"]: s for s in self.db.all("SELECT * FROM streams")}
        chans = {c["id"]: c for c in self.db.all("SELECT * FROM channels")}
        offers = {c["id"]: c for c in self.campaigns()}
        return [
            self._view(
                m, streams[m["stream_id"]], chans[streams[m["stream_id"]]["channel_id"]], offers.get(m["campaign_id"])
            )
            for m in rows
        ]

    def streams(self) -> list[dict]:
        return self.db.all(
            "SELECT s.id, s.title, s.game, s.duration, s.status, s.started_at, s.created_at, s.source, s.url, "
            "s.analysis, c.name AS channel, c.platform, c.id AS channel_id, "
            f"(SELECT count(*) FROM moments m WHERE m.stream_id=s.id AND {WAITING}) AS fresh, "
            "(SELECT count(*) FROM moments m WHERE m.stream_id=s.id AND EXISTS "
            "(SELECT 1 FROM posts p WHERE p.moment_id=m.id)) AS kept, "
            "(SELECT j.error FROM jobs j WHERE j.kind='ingest' AND json_extract(j.payload, '$.stream_id')=s.id "
            "ORDER BY j.id DESC LIMIT 1) AS error "
            "FROM streams s JOIN channels c ON c.id=s.channel_id WHERE s.status!='past' ORDER BY s.id DESC"
        )

    # ---------- кампании ----------

    def campaigns(self) -> list[dict]:
        return self.db.all("SELECT * FROM campaigns ORDER BY active DESC, id")

    def campaign(self, campaign_id: int | None) -> dict | None:
        return self._need("campaigns", campaign_id, "Кампания") if campaign_id else None

    def save_campaign(self, data: dict, campaign_id: int | None = None) -> dict:
        fields = {
            k: data[k]
            for k in ("name", "advertiser", "category", "rules", "label", "link", "note", "checked_at", "active")
            if k in data
        }
        if not campaign_id and not (fields.get("name") and fields.get("category") and fields.get("rules")):
            raise ServiceError("Нужны название, тип и условия")
        if "name" in fields and not str(fields["name"]).strip():
            raise ServiceError("Дай кампании название")
        if fields.get("category", "brand") not in campaigns.CATEGORIES:
            raise ServiceError("Неизвестный тип кампании")
        if "rules" in fields:
            try:
                fields["rules"] = campaigns.clean(fields["rules"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ServiceError(str(exc) if isinstance(exc, campaigns.RulesError) else "Проверь условия") from exc
        if fields.get("link") and not str(fields["link"]).startswith("https://"):
            raise ServiceError("Ссылка должна начинаться с https://")
        if "active" in fields:
            fields["active"] = int(bool(fields["active"]))
        if campaign_id:
            self._need("campaigns", campaign_id, "Кампания")
            self.db.update("campaigns", campaign_id, **fields)
        else:
            campaign_id = self.db.insert("campaigns", created_at=now(), **fields)
            if payer := data.get("channel"):
                # Стример сам платит за нарезки: сразу следим за его эфирами.
                key = self.watch(payer["platform"], payer["login"], payer.get("name"))
                log.info("campaign %s: watching %s", campaign_id, key)
        self._replace_banners(campaign_id)
        return self._need("campaigns", campaign_id, "Кампания")

    def set_banner(self, campaign_id: int, upload: Path) -> dict:
        """Картинка или видео. У каждой загрузки свои имена файлов: старые может держать открытыми браузер."""
        old = self._need("campaigns", campaign_id, "Кампания")
        folder = self.config.media / "banners"
        name = f"banner-{int(campaign_id)}-{secrets.token_hex(4)}"
        picture, movie = folder / f"{name}.png", folder / f"{name}.mov"
        seconds = 0.0
        if overlay.is_picture(upload):
            overlay.accept_banner(upload, picture)
        else:
            preview = movie.with_suffix(".webm")
            made = adclip.accept(
                upload, movie, picture, preview, ffmpeg=self.config.ffmpeg, ffprobe=self.config.ffprobe
            )
            seconds = made.seconds
        self.db.update(
            "campaigns",
            campaign_id,
            banner_path=str(picture),
            banner_video=str(movie) if seconds else None,
            banner_seconds=seconds,
        )
        if old["banner_path"]:
            for suffix in (".png", ".mov", ".webm"):
                with contextlib.suppress(OSError):
                    Path(old["banner_path"]).with_suffix(suffix).unlink(missing_ok=True)
        self._replace_banners(campaign_id)
        return self._need("campaigns", campaign_id, "Кампания")

    def _replace_banners(self, campaign_id: int) -> None:
        offer = self.campaign(campaign_id)
        for row in self.db.all("SELECT id, peak, start, end, edit FROM moments WHERE campaign_id=?", [campaign_id]):
            if "layout" in row["edit"]:
                self.db.update("moments", row["id"], edit=self._place(row["edit"], offer, row))

    # ---------- выпуск ----------

    def schedule(self, moment_id: int, platform: str, *, at: int | None = None, route: str | None = None) -> dict:
        moment, stream, ch, offer = self._context(moment_id)
        conf = self.settings()
        route = route or conf["routes"].get(platform, "manual")
        if platform not in policy.PLATFORMS or route not in ROUTES[platform]:
            raise ServiceError("Неизвестная площадка или способ публикации")
        found = self.checks(moment, stream, ch, offer, platform)
        if campaigns.verdict(found) == "stop":
            raise ServiceError(next(c.text for c in found if c.level == "stop"))
        if self.db.one(
            "SELECT 1 AS yes FROM posts WHERE moment_id=? AND platform=? AND status!='failed'", [moment_id, platform]
        ):
            raise ServiceError("Этот ролик уже стоит в выпуске на этой площадке")
        if at is None:
            at = planner.next_slot(
                self.db.all("SELECT platform, status, at FROM posts"),
                platform,
                conf["slots"],
                conf["audience_tz"],
                now(),
                conf["fresh"].get(platform),
            )
        self.db.update("moments", moment_id, status="kept")
        post = self.db.insert(
            "posts", moment_id=moment_id, platform=platform, route=route, at=int(at), created_at=now()
        )
        self.enqueue("build", moment_id=moment_id, platform=platform)
        return self._need("posts", post, "Выпуск")

    def route(self, name: str, platform: str, post_id: int):
        return {
            "youtube": lambda: YouTubeRoute(self.accounts),
            "tiktok": lambda: TikTokRoute(self.accounts),
            "uploadpost": lambda: UploadPostRoute(self.config, platform),
            "telegram": lambda: TelegramRoute(self.bot, post_id),
        }[name]()

    def publish(self, post_id: int, report: Report = quiet) -> dict:
        post = self._need("posts", post_id, "Выпуск")
        if post["status"] not in ("planned", "failed"):
            return post
        moment, stream, ch, offer = self._context(post["moment_id"])
        found = [c for c in self.checks(moment, stream, ch, offer, post["platform"]) if c.level == "stop"]
        if found:
            self.db.update("posts", post_id, status="failed", error=found[0].text)
            return self._need("posts", post_id, "Выпуск")
        clip = self.build(post["moment_id"], post["platform"], lambda p, n="": report(p * 0.6, n))
        text = self._text(moment["edit"], post["platform"], ch["name"], ch["url"], offer)
        # Отметка ставится до отправки: если процесс упадёт посередине, ролик не уйдёт второй раз сам.
        self.db.update("posts", post_id, status="sending", error=None)
        try:
            if self.config.demo or post["route"] == "manual":
                sent = Sent("draft", note="Ролик и подпись готовы, выложи и нажми «Выложил»")
            else:
                sent = self.route(post["route"], post["platform"], post_id).send(
                    Path(clip["path"]),
                    text,
                    paid=offer is not None,
                    progress=lambda p: report(0.6 + 0.4 * p, "Отправляю"),
                )
        except PublishError as exc:
            self.db.update("posts", post_id, status="failed", error=str(exc))
            raise
        self.db.update(
            "posts",
            post_id,
            status=sent.status,
            external_id=sent.external_id,
            url=sent.url or None,
            error=sent.note or None,
            **({"at": now()} if sent.status == "live" else {}),
        )
        return self._need("posts", post_id, "Выпуск")

    def edit_post(self, post_id: int, patch: dict) -> dict:
        post = self._need("posts", post_id, "Выпуск")
        values: dict = {}
        if patch.get("views") is not None:
            values["views"] = max(int(patch["views"]), 0)
        if patch.get("url"):
            if not re.match(r"https://([\w-]+\.)*(youtube\.com|youtu\.be|tiktok\.com)/", str(patch["url"])):
                raise ServiceError("Нужна ссылка на ролик в YouTube или TikTok")
            values["url"] = patch["url"]
        if patch.get("at") is not None:
            if post["status"] not in ("planned", "failed"):
                raise ServiceError("Ролик уже ушёл, время не поменять")
            values |= {"at": int(patch["at"]), "status": "planned", "error": None}
        if patch.get("route"):
            if patch["route"] not in ROUTES[post["platform"]]:
                raise ServiceError("Так на эту площадку не отправить")
            values["route"] = patch["route"]
        if patch.get("live"):
            values |= {"status": "live", "error": None, "at": min(post["at"], now())}
        if patch.get("claimed") is not None:
            values["claimed"] = int(bool(patch["claimed"]))
        self.db.update("posts", post_id, **values)
        return self._need("posts", post_id, "Выпуск")

    def drop_post(self, post_id: int) -> None:
        post = self._need("posts", post_id, "Выпуск")
        if post["status"] in ("live", "sending"):
            raise ServiceError("Ролик уже вышел: из выпуска его не убрать, удали на самой площадке")
        self.db.run("DELETE FROM posts WHERE id=?", [post_id])

    def posts(self) -> list[dict]:
        rows = self.db.all(
            "SELECT p.*, m.edit, m.stream_id, m.start, m.end, m.campaign_id, s.channel_id, c.name AS channel, "
            "c.url AS channel_url, (SELECT r.id FROM renders r WHERE r.moment_id=p.moment_id "
            "AND r.variant=p.platform) AS render "
            "FROM posts p JOIN moments m ON m.id=p.moment_id JOIN streams s ON s.id=m.stream_id "
            "JOIN channels c ON c.id=s.channel_id ORDER BY p.at"
        )
        offers = {c["id"]: c for c in self.campaigns()}
        for row in rows:
            edit, offer = row.pop("edit"), offers.get(row["campaign_id"])
            row["title"] = edit.get("title", "")
            row["campaign"] = offer["name"] if offer else None
            row["frame"] = (self._folder(row["stream_id"]) / f"frame-{row['moment_id']}.jpg").is_file()
            row["payout"] = campaigns.payout(offer["rules"], row["platform"], row["views"]) if offer else None
            row["claim"] = campaigns.claim(offer["rules"], row) if offer else None
            if offer and campaigns.too_late(row["claim"], row["payout"], now()):
                row["payout"] |= {"state": "late", "expected": 0}
            address = row.pop("channel_url")
            if row["status"] != "live":
                row["text"] = self._text(edit, row["platform"], row["channel"], address, offer)["text"]
        return rows

    def _text(self, edit: dict, platform: str, name: str, url: str, offer: dict | None) -> dict:
        return captions.compose(
            edit,
            platform,
            name=name,
            url=url,
            label=self._label(offer) if offer else "",
            link=offer["link"] if offer else "",
            must=offer["rules"].get("must") if offer else None,
        )

    # ---------- деньги ----------

    def money(self) -> dict:
        """Заработано, ждёт порога и кому до порога осталось чуть-чуть. Всё в рублях по курсу из настроек."""
        fx, posts = self.fx, [p for p in self.posts() if p["status"] == "live"]
        by_offer: dict[str, dict] = {}
        by_channel: dict[str, dict] = {}
        weeks: dict[int, float] = {}
        near = []
        for post in posts:
            pay = post["payout"] or {"state": "none", "amount": 0, "expected": 0, "currency": "RUB", "left": 0}
            rub = pay["amount"] * fx[pay["currency"]]
            wait = pay["expected"] * fx[pay["currency"]] if pay["state"] == "below" else 0
            for table, key in ((by_offer, post["campaign"] or "Без баннера"), (by_channel, post["channel"])):
                row = table.setdefault(key, {"name": key, "rub": 0.0, "waiting": 0.0, "views": 0, "posts": 0})
                row["rub"] += rub
                row["waiting"] += wait
                row["views"] += post["views"]
                row["posts"] += 1
            week = (post["at"] // campaigns.DAY + 3) // 7
            weeks[week] = weeks.get(week, 0) + rub
            if pay["state"] == "below":
                near.append(
                    {
                        "id": post["id"],
                        "title": post["title"],
                        "platform": post["platform"],
                        "views": post["views"],
                        "left": pay["left"],
                        "rub": round(wait),
                    }
                )
        unclaimed = [p for p in posts if p["claim"] and p["claim"]["due"]]
        last = max(weeks, default=0)
        order = sorted(by_offer.values(), key=lambda r: -r["rub"]), sorted(by_channel.values(), key=lambda r: -r["rub"])
        for row in (*order[0], *order[1]):
            row["rub"], row["waiting"] = round(row["rub"]), round(row["waiting"])
        return {
            "rub": sum(r["rub"] for r in order[0]),
            "waiting": sum(r["waiting"] for r in order[0]),
            "views": sum(p["views"] for p in posts),
            "posts": len(posts),
            "campaigns": order[0],
            "channels": order[1],
            "weeks": [
                {"at": ((w * 7) - 3) * campaigns.DAY, "rub": round(weeks.get(w, 0))} for w in range(last - 7, last + 1)
            ]
            if weeks
            else [],
            "near": sorted(near, key=lambda r: r["left"])[:6],
            "claims": {
                "posts": len(unclaimed),
                "rub": round(sum(p["payout"]["amount"] * fx[p["payout"]["currency"]] for p in unclaimed)),
            },
            "hours": planner.best_hours(posts, self.settings()["audience_tz"]),
        }

    # ---------- автопилот ----------

    def autopilot(self) -> dict:
        """Один шаг: отобрать лучшее, собрать, а на верхнем уровне и поставить в выпуск."""
        conf = self.settings()
        done = {"kept": 0, "planned": 0}
        if not conf["autopilot"]:
            return done
        for stream in self.db.all("SELECT * FROM streams WHERE status='ready'"):
            ch = self.channel(stream["channel_id"])
            taken = self.db.one(
                "SELECT count(*) AS n FROM moments WHERE stream_id=? AND status='kept'", [stream["id"]]
            )["n"]
            rows = self.db.all(
                "SELECT * FROM moments WHERE stream_id=? AND status='new' AND score>=? ORDER BY score DESC",
                [stream["id"], conf["score_from"]],
            )
            for moment in rows[: max(conf["per_stream"] - taken, 0)]:
                offer = self.campaign(moment["campaign_id"])
                if self._rights(ch, offer) not in planner.SAFE:
                    break
                self.db.update("moments", moment["id"], status="kept")
                for platform in conf["platforms"]:
                    self.enqueue("build", moment_id=moment["id"], platform=platform, auto=True)
                done["kept"] += 1
        if conf["autopilot"] < 2:
            return done
        for moment in self.db.all(
            "SELECT m.id FROM moments m JOIN streams s ON s.id=m.stream_id "
            "WHERE m.status='kept' AND s.status='ready' ORDER BY m.score DESC"
        ):
            row, stream, ch, offer = self._context(moment["id"])
            if self._rights(ch, offer) not in planner.SAFE:
                continue
            for platform in conf["platforms"]:
                # Сам выпускает только то, к чему нет ни одного замечания.
                clean = campaigns.verdict(self.checks(row, stream, ch, offer, platform)) == "ok"
                known = self.db.one(
                    "SELECT 1 AS yes FROM posts WHERE moment_id=? AND platform=?", [row["id"], platform]
                )
                if clean and not known and self._ready(row["id"], platform, self._spec(row, offer, platform)):
                    self.schedule(row["id"], platform)
                    done["planned"] += 1
        return done

    def ask(self, moment_id: int, clip: dict) -> bool:
        """Присылает собранный автопилотом ролик в Telegram и ждёт решения кнопкой."""
        moment, _, ch, offer = self._context(moment_id)
        if self.settings()["autopilot"] != 1 or not self.bot.on or moment["edit"].get("asked"):
            return False
        why = "\n".join(r["text"] for r in moment["reasons"])
        text = f"{moment['edit']['title']}\n{ch['name']}\n\n{why}"
        if offer:
            text += f"\n\nКампания: {offer['name']}"
        self.bot.video(Path(clip["path"]), text, [("Выпускаем", f"ok:{moment_id}"), ("Выкинуть", f"no:{moment_id}")])
        self.db.update("moments", moment_id, edit={**moment["edit"], "asked": True})
        return True

    def answer(self, action: str, number: int) -> str:
        """Решение, принятое кнопкой в Telegram."""
        if action == "done":
            self.edit_post(number, {"live": True})
            return "Отметил: ролик вышел"
        if action == "ok":
            planned = 0
            for platform in self.settings()["platforms"]:
                try:
                    self.schedule(number, platform)
                    planned += 1
                except ServiceError as exc:
                    log.info("telegram: %s", exc)
            return f"Поставил в выпуск: {planned}" if planned else "Не прошёл проверку, глянь на сайте"
        if action == "no":
            self.edit_moment(number, {"status": "trash"})
            return "Выкинул"
        return "Не понял кнопку"

    # ---------- мелочи ----------

    def _need(self, table: str, key, what: str) -> dict:
        row = self.db.one(f"SELECT * FROM {table} WHERE id=?", [key])
        if not row:
            raise NotFound(f"{what}: не нашёл")
        return row

    def _context(self, moment_id: int) -> tuple[dict, dict, dict, dict | None]:
        moment = self._need("moments", moment_id, "Момент")
        stream = self._need("streams", moment["stream_id"], "Эфир")
        offer = (
            self.db.one("SELECT * FROM campaigns WHERE id=?", [moment["campaign_id"]])
            if moment["campaign_id"]
            else None
        )
        return moment, stream, self.channel(stream["channel_id"]), offer

    def scan(self, report: Report = quiet) -> None:
        """Обновляет радар по открытым данным Twitch и YouTube."""
        from .sources.twitch import Twitch
        from .sources.youtube import YouTube

        at = int(time.time() // 600 * 600)
        if self.config.twitch_id and self.config.twitch_secret:
            report(0.1, "Смотрю эфиры Twitch")
            api = Twitch(self.config.twitch_id, self.config.twitch_secret)
            live = api.live()
            self.live = {r["login"]: r["started_at"] for r in live}
            keys = {}
            for row in live:
                url = f"https://www.twitch.tv/{row['login']}"
                keys[row["id"]] = self._seen("twitch", row, url, at)
            watched = {
                c["login"] for c in self.db.all("SELECT login FROM channels WHERE platform='twitch' AND watch=1")
            }
            first = sorted(live, key=lambda r: (r["login"] not in watched, -r["viewers"]))[:40]
            for i, row in enumerate(first):
                report(0.2 + 0.5 * i / max(len(first), 1), "Смотрю клипы зрителей")
                self._save_clips(keys[row["id"]], api.clips(row["id"]))
            for login in watched:
                user = api.user(login)
                for video in api.videos(user["id"], 2):
                    fresh = now() - video["created_at"] < 2 * campaigns.DAY
                    over = video["created_at"] + video["duration"] < now() - 900
                    if fresh and over and self.settings()["autopilot"]:
                        self.add_link(video["url"])
        if self.config.youtube_key and at % 1800 == 0:
            report(0.8, "Смотрю эфиры YouTube")
            for row in YouTube(self.config.youtube_key).live():
                self._seen("youtube", row, f"https://www.youtube.com/channel/{row['id']}", at)
        self.db.run("DELETE FROM snapshots WHERE ts<?", [at - 30 * campaigns.DAY])
        report(1, "Радар обновлён")

    def _seen(self, platform: str, row: dict, url: str, at: int) -> str:
        key = self.save_channel(platform, row["login"], row["name"], url)
        self.db.run(
            "INSERT OR REPLACE INTO snapshots(channel_id, ts, viewers, title, game) VALUES(?, ?, ?, ?, ?)",
            [key, at, row["viewers"], row["title"], row["game"]],
        )
        return key

    def _save_clips(self, channel_id: str, clips: list[dict]) -> None:
        for c in clips:
            self.db.run(
                "INSERT INTO viewer_clips(id, channel_id, title, game, views, created_at, duration, vod_id, "
                "vod_offset, url) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET views=excluded.views, vod_offset=excluded.vod_offset",
                [
                    c["id"],
                    channel_id,
                    c["title"],
                    c["game"],
                    c["views"],
                    c["created_at"],
                    c["duration"],
                    c["vod_id"],
                    c["vod_offset"],
                    c["url"],
                ],
            )

    def refresh_views(self) -> int:
        """Просмотры вышедших Shorts. Для TikTok число вписывается руками."""
        from .sources.youtube import YouTube

        rows = self.db.all(
            "SELECT id, external_id FROM posts WHERE platform='youtube' AND status='live' AND external_id!='' AND at>?",
            [now() - 95 * campaigns.DAY],
        )
        if not rows or not self.config.youtube_key:
            return 0
        views = YouTube(self.config.youtube_key).views([r["external_id"] for r in rows])
        for row in rows:
            if row["external_id"] in views:
                self.db.update("posts", row["id"], views=views[row["external_id"]])
        return len(views)


__all__ = ["DEFAULTS", "NotFound", "Service", "ServiceError", "SourceError"]
