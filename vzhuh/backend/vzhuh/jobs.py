"""Очередь задач и часы: всё, что сайт делает сам, пока человек занят другим."""

from __future__ import annotations

import logging
import threading
import time

from .db import now
from .publish import PublishError
from .publish.telegram import Poller
from .service import Service
from .sources.twitch import LiveChat

log = logging.getLogger(__name__)

NAMES = {
    "ingest": "Разбор эфира",
    "prepare": "Загрузка куска",
    "build": "Сборка ролика",
    "publish": "Публикация",
    "scan": "Обновление радара",
    "views": "Обновление просмотров",
}
#: Тяжёлые задачи грузят процессор, лёгкие ждут сеть. Полосы раздельные, чтобы сборка не задерживала выпуск.
LANES = {"heavy": ("ingest", "prepare", "build"), "light": ("publish", "scan", "views")}
#: Порядок внутри полосы: сборка по кнопке, разбор эфира, куски для просмотра, последними сборки автопилота.
#: Среди кусков первым идёт тот, на который человек посмотрел последним.
URGENT = """CASE kind WHEN 'build' THEN iif(json_extract(payload, '$.auto'), 3, 0)
  WHEN 'ingest' THEN 1 ELSE 2 END"""
RETRIES = 3


class Jobs:
    def __init__(self, service: Service):
        self.service = service
        self.db = service.db
        self.stop = threading.Event()
        self.wake = {lane: threading.Event() for lane in LANES}
        self.threads: list[threading.Thread] = []
        self.chats: dict[str, LiveChat] = {}
        service.enqueue = self.add

    # ---------- очередь ----------

    def add(self, kind: str, **payload) -> int:
        """Ставит задачу. Такая же уже ждёт - второй раз не ставит."""
        same = self.db.all("SELECT id, payload FROM jobs WHERE kind=? AND status='queued'", [kind])
        for row in same:
            if row["payload"] == payload:
                return row["id"]
        job = self.db.insert("jobs", kind=kind, payload=payload, created_at=now())
        lane = next(name for name, kinds in LANES.items() if kind in kinds)
        self.wake[lane].set()
        return job

    def want(self, moment_id: int) -> None:
        """Человек открыл момент, а кусок записи ещё в очереди: пропускаем его вперёд."""
        last = self.db.one("SELECT max(wanted_at) AS at FROM jobs")["at"] or 0
        self.db.run(
            "UPDATE jobs SET wanted_at=? WHERE status='queued' AND kind='prepare' "
            "AND json_extract(payload, '$.moment_id')=?",
            [last + 1, moment_id],
        )

    def step(self, lane: str) -> bool:
        """Берёт одну задачу и выполняет. False - очередь пуста."""
        kinds = LANES[lane]
        marks = ",".join("?" for _ in kinds)
        job = self.db.one(
            f"SELECT * FROM jobs WHERE status='queued' AND kind IN ({marks}) "
            f"ORDER BY {URGENT}, wanted_at DESC, id LIMIT 1",
            kinds,
        )
        if not job:
            return False
        self.db.update("jobs", job["id"], status="running", started_at=now(), progress=0, note="", error=None)
        last = 0.0

        def report(part: float, note: str = "") -> None:
            nonlocal last
            if part >= 1 or time.monotonic() - last > 0.4:
                last = time.monotonic()
                self.db.update("jobs", job["id"], progress=round(min(part, 1), 3), note=note)

        try:
            self.run(job, report)
        except Exception as exc:
            log.exception("%s %s", job["kind"], job["payload"])
            self.db.update("jobs", job["id"], status="failed", error=str(exc)[:500], finished_at=now())
            self._retry(job, exc)
        else:
            self.db.update("jobs", job["id"], status="done", progress=1, finished_at=now())
        return True

    def run(self, job: dict, report) -> None:
        kind, data = job["kind"], job["payload"]
        if kind == "ingest":
            self.service.ingest(data["stream_id"], report)
        elif kind == "prepare":
            self.service.prepare(data["moment_id"], report)
        elif kind == "build":
            clip = self.service.build(data["moment_id"], data["platform"], report)
            try:
                self.service.ask(data["moment_id"], clip)
            except PublishError as exc:
                log.warning("telegram: %s", exc)
        elif kind == "publish":
            self.service.publish(data["post_id"], report)
        elif kind == "scan":
            self.service.scan(report)
        elif kind == "views":
            self.service.refresh_views()

    def _retry(self, job: dict, exc: Exception) -> None:
        """Сеть моргнула - пробуем ещё, но не вечно и не если площадка отказала по делу."""
        if job["kind"] != "publish" or not getattr(exc, "retry", False):
            return
        tries = job["payload"].get("tries", 0) + 1
        if tries < RETRIES:
            self.db.update(
                "posts",
                job["payload"]["post_id"],
                status="planned",
                at=now() + 600 * tries,
                error=f"{exc}. Попробую ещё раз",
            )

    # ---------- часы ----------

    def tick(self) -> None:
        """Раз в минуту: что пора выпустить, что обновить, что решит автопилот."""
        for post in self.db.all("SELECT id FROM posts WHERE status='planned' AND at<=?", [now()]):
            self.add("publish", post_id=post["id"])
        if not self.service.config.demo:
            connected = self.service.config.connections()
            if connected["twitch"] or connected["youtube_data"]:
                self._every("scan", 600)
            if connected["youtube_data"]:
                self._every("views", 3600)
            self._record_chats()
        self.service.autopilot()

    def _every(self, kind: str, seconds: int) -> None:
        last = self.db.one("SELECT max(created_at) AS at FROM jobs WHERE kind=?", [kind])["at"] or 0
        if now() - last >= seconds:
            self.add(kind)

    def _record_chats(self) -> None:
        """Пишет чат каналов под слежением, пока они в эфире."""
        watched = {r["login"] for r in self.db.all("SELECT login FROM channels WHERE platform='twitch' AND watch=1")}
        live = {k: v for k, v in self.service.live.items() if k in watched}
        for login, chat in list(self.chats.items()):
            if login not in live or not chat.is_alive():
                chat.stop.set()
                del self.chats[login]
        for login, began in live.items():
            if login not in self.chats:
                out = self.service.config.media / "live" / f"{login}-{began}.jsonl"
                self.chats[login] = LiveChat(login, began, out)
                self.chats[login].start()

    # ---------- запуск ----------

    def start(self) -> None:
        self.recover()
        for lane in LANES:
            self._thread(lane, lambda lane=lane: self._loop(lane))
        self._thread("clock", self._clock)
        if self.service.bot.on and not self.service.config.demo:
            poller = Poller(self.service.bot, self.service.answer)
            poller.stop = self.stop
            poller.start()

    def recover(self) -> None:
        """После перезапуска: прерванную работу повторить, прерванную отправку не повторять."""
        self.db.run("UPDATE jobs SET status='queued' WHERE status='running' AND kind!='publish'")
        self.db.run("UPDATE jobs SET status='failed', error='Прервано перезапуском' WHERE status='running'")
        self.db.run(
            "UPDATE posts SET status='failed', error='Отправка прервалась. Проверь на площадке, "
            "не вышел ли ролик, и только потом отправляй снова' WHERE status='sending'"
        )
        self.db.run("DELETE FROM jobs WHERE status IN ('done', 'failed') AND finished_at<?", [now() - 7 * 86_400])

    def _thread(self, name: str, target) -> None:
        thread = threading.Thread(target=target, daemon=True, name=f"vzhuh-{name}")
        self.threads.append(thread)
        thread.start()

    def _loop(self, lane: str) -> None:
        while not self.stop.is_set():
            try:
                busy = self.step(lane)
            except Exception:  # поломка одной задачи не должна останавливать полосу
                log.exception("очередь %s", lane)
                busy = False
            if not busy:
                self.wake[lane].wait(3)
                self.wake[lane].clear()

    def _clock(self) -> None:
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("часы")
            self.stop.wait(20 if not self.service.config.demo else 5)

    def close(self) -> None:
        self.stop.set()
        for event in self.wake.values():
            event.set()
        for chat in self.chats.values():
            chat.stop.set()
