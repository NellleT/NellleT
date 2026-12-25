"""Вся цепочка на демо-эфире: разбор, правка, сборка, выпуск, деньги."""

import dataclasses
import json
import sqlite3
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vzhuh import config as config_mod
from vzhuh import layout, media, seed
from vzhuh.api import create_app
from vzhuh.db import SCHEMA, Database, now
from vzhuh.sources import demo


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    config = dataclasses.replace(
        config_mod.load(),
        data=tmp_path_factory.mktemp("data"),
        demo=True,
        password="",
        x264_preset="ultrafast",
        claude_model="",
    )
    app = create_app(config)
    # Без контекста фоновые потоки не стартуют: задачи выполняем сами и по порядку.
    return TestClient(app), app.state.service, app.state.jobs


@pytest.fixture(scope="module")
def ready(world):
    client, service, jobs = world
    seed.fill(service)
    while job := service.db.one("SELECT id FROM jobs WHERE status='queued' AND kind='ingest'"):
        jobs.step("heavy")
        assert service.db.one("SELECT error FROM jobs WHERE id=?", [job["id"]])["error"] is None
    service.db.run("DELETE FROM jobs WHERE kind='prepare'")
    return world


def best(client):
    rows = client.get("/api/moments", params={"status": "new"}).json()
    return max((m for m in rows if m["channel"]["id"] == "twitch:kefirych"), key=lambda m: m["score"])


def test_radar_ranks_and_explains(ready):
    client, *_ = ready
    data = client.get("/api/radar").json()
    names = [c["name"] for c in data["channels"]]
    assert names[0] in ("Тихий Дед", "Кефирыч")
    assert names[-1] == "Бабушка Онлайн"  # запретила нарезки, хотя и горячая
    top = data["channels"][0]
    assert top["reasons"] and top["rub_per_1000"] > 0 and top["campaign"]
    assert any(t["channels"] >= 2 for t in data["topics"])


def test_streams_are_analysed(ready):
    client, *_ = ready
    rows = client.get("/api/streams").json()
    assert {r["status"] for r in rows} == {"ready"} and len(rows) == 3
    assert all(len(r["analysis"]["curve"]) >= 1700 and r["fresh"] >= 4 for r in rows)


def test_moment_becomes_a_real_vertical_clip(ready):
    client, service, jobs = ready
    moment = best(client)
    assert moment["reasons"] and moment["edit"]["titles"] and moment["edit"]["banner"]["w"]
    assert client.post(f"/api/moments/{moment['id']}/build", json={"platform": "youtube"}).status_code == 200
    jobs.step("heavy")
    assert service.db.one("SELECT error FROM jobs ORDER BY id DESC LIMIT 1")["error"] is None
    done = client.get(f"/api/moments/{moment['id']}").json()
    render_id = done["versions"]["youtube"]["render"]
    assert render_id and done["frame"] and done["edit"]["words"]
    row = service.db.one("SELECT * FROM renders WHERE id=?", [render_id])
    info = media.probe(row["path"])
    assert (info.width, info.height, info.has_audio) == (1080, 1920, True)
    assert abs(info.duration - (done["end"] - done["start"])) < 0.3
    # Цвет баннера доезжает до ролика без сдвига.
    spot = done["edit"]["banner"]
    x, y = int((spot["x"] + spot["w"] * 0.93) * 1080), int((spot["y"] + spot["h"] * 0.4) * 1920)
    look = f"scale=in_color_matrix=bt709,format=rgb24,crop=8:8:{x}:{y}"
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "8", "-i", row["path"], "-frames:v", "1", "-vf", look, "-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    assert all(abs(got - want) <= 6 for got, want in zip(raw[:3], (255, 210, 0)))
    part = client.get(f"/media/clip/{render_id}", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100

    # Для TikTok версия такая же: второй раз не собираем, а копируем.
    began = Path(row["path"]).stat().st_size
    assert service.build(moment["id"], "tiktok")["path"] != row["path"]
    assert Path(service.db.one("SELECT path FROM renders WHERE variant='tiktok'")["path"]).stat().st_size == began

    # Баннер вернули туда, где он и стоял: картинка та же, пересобирать нечего.
    same = client.patch(f"/api/moments/{moment['id']}", json={"edit": {"banner": {**spot, "moved": False}}}).json()
    assert same["versions"]["youtube"]["render"] == render_id

    # Любая правка делает старый файл непригодным для выпуска.
    fixed = client.patch(f"/api/moments/{moment['id']}", json={"edit": {"hook": "Другой крючок"}}).json()
    assert fixed["versions"]["youtube"]["render"] is None


def test_new_versions_never_overwrite_open_files(ready, tmp_path):
    _, service, _ = ready
    moment = service.db.one("SELECT id FROM moments ORDER BY id DESC LIMIT 1")["id"]
    first, second, own = tmp_path / "clip-1.mp4", tmp_path / "clip-2.mp4", tmp_path / "моя запись.mp4"
    for path in (first, second, own):
        path.write_bytes(b"video")
    service._save_render(moment, "tiktok", first, 10, "раз")
    service._save_render(moment, "tiktok", second, 10, "два")
    assert second.is_file() and not first.exists()
    service._forget({"path": str(own)}, second)
    assert own.is_file()
    service.db.run("DELETE FROM renders WHERE moment_id=? AND variant='tiktok'", [moment])


def test_edits_are_validated(ready):
    client, *_ = ready
    moment = best(client)
    url = f"/api/moments/{moment['id']}"
    assert client.patch(url, json={"start": 100, "end": 101}).status_code == 400
    assert client.patch(url, json={"edit": {"layout": "круг"}}).status_code == 400
    assert client.patch(url, json={"edit": {"cam": {"x": 0.9, "y": 0, "w": 0.3, "h": 0.3}}}).status_code == 400
    assert client.patch(url, json={"status": "съесть"}).status_code == 400
    kept = client.patch(url, json={"edit": {"tags": ["#Топ клип!", "прыг"], "path": "/etc/passwd"}}).json()
    assert kept["edit"]["tags"] == ["топклип", "прыг"] and "path" not in kept["edit"]
    assert client.get("/api/moments/99999").status_code == 404


def test_the_piece_you_look_at_comes_first(ready):
    _, _, jobs = ready
    for moment in (901, 902, 903):
        jobs.add("prepare", moment_id=moment)
    jobs.want(902)
    jobs.want(903)
    order = "SELECT payload FROM jobs WHERE status='queued' AND kind='prepare' ORDER BY wanted_at DESC, id"
    assert [r["payload"]["moment_id"] for r in jobs.db.all(order)][:3] == [903, 902, 901]
    jobs.db.run("DELETE FROM jobs WHERE status='queued' AND json_extract(payload, '$.moment_id')>900")


def test_schedule_publish_and_duplicates(ready):
    client, service, jobs = ready
    moment = best(client)
    first = client.post(f"/api/moments/{moment['id']}/post", json={"platform": "youtube"}).json()
    assert first["at"] > now() and first["status"] == "planned"
    again = client.post(f"/api/moments/{moment['id']}/post", json={"platform": "youtube"})
    assert again.status_code == 400 and "уже" in again.json()["error"]

    twin = client.post(
        f"/api/streams/{moment['stream_id']}/cut", json={"start": moment["start"] + 2, "end": moment["end"]}
    ).json()
    assert twin["versions"]["youtube"]["verdict"] == "stop"
    assert "duplicate" in {c["code"] for c in twin["versions"]["youtube"]["checks"]}

    service.db.run("DELETE FROM jobs WHERE status='queued'")
    client.post(f"/api/posts/{first['id']}/now")
    jobs.step("light")
    post = service.db.one("SELECT * FROM posts WHERE id=?", [first["id"]])
    assert post["status"] == "draft"  # в демо наружу ничего не уходит
    assert client.patch(f"/api/posts/{first['id']}", json={"url": "https://evil.example/x"}).status_code == 400
    live = client.patch(f"/api/posts/{first['id']}", json={"live": True, "views": 61_000}).json()
    assert live["status"] == "live" and live["views"] == 61_000
    assert client.delete(f"/api/posts/{first['id']}").status_code == 400


def test_money_adds_up(ready):
    client, *_ = ready
    data = client.get("/api/money").json()
    assert (
        data["rub"]
        == sum(c["rub"] for c in data["campaigns"])
        == pytest.approx(sum(c["rub"] for c in data["channels"]), abs=3)
    )
    assert data["near"] == sorted(data["near"], key=lambda r: r["left"])
    assert len(data["weeks"]) == 8


def test_autopilot_respects_rights(ready):
    client, service, _ = ready
    client.patch("/api/settings", json={"autopilot": 0})
    assert service.autopilot() == {"kept": 0, "planned": 0}

    def kept():
        rows = client.get("/api/moments", params={"status": "kept"}).json()
        return Counter(m["channel"]["name"] for m in rows)

    before = kept()
    # Кефирыч не разрешал, а Землекопы сами платят за нарезки: это и есть разрешение.
    service.db.run("UPDATE channels SET rights='unknown' WHERE id IN ('twitch:kefirych', 'twitch:poltora_zemlekopa')")
    client.patch("/api/settings", json={"autopilot": 1, "per_stream": 3, "score_from": 60})
    service.autopilot()
    after = kept()
    assert after["Кефирыч"] == before["Кефирыч"]
    assert after["Тихий Дед"] and after["Полтора Землекопа"]
    assert service.autopilot()["kept"] == 0  # второй шаг не набирает сверх лимита
    service.db.run("UPDATE channels SET rights='allowed' WHERE id='twitch:kefirych'")


def test_other_titles_are_really_other(ready):
    client, *_ = ready
    moment = best(client)
    rounds = [client.post(f"/api/moments/{moment['id']}/words").json()["edit"]["titles"] for _ in range(3)]
    assert not set(moment["edit"]["titles"]) & set(rounds[0]) and rounds[0] != rounds[1] != rounds[2]


def test_loud_only_moments_wait_for_a_person(ready):
    client, service, _ = ready
    moment = best(client)
    service.db.update("moments", moment["id"], reasons=[{"kind": "voice", "text": "Крик", "value": 20}])
    try:
        checks = client.get(f"/api/moments/{moment['id']}").json()["versions"]["tiktok"]
        assert "loud_only" in [c["code"] for c in checks["checks"]] and checks["verdict"] != "ok"
    finally:
        service.db.update("moments", moment["id"], reasons=moment["reasons"])


def test_campaign_rules_are_checked(ready):
    client, *_ = ready
    good = {
        "name": "Тест",
        "category": "brand",
        "rules": {"rates": [{"platform": "youtube", "amount": 500, "per": 100_000, "currency": "RUB"}], "fee": 5},
    }
    saved = client.post("/api/campaigns", json=good).json()
    assert saved["rules"]["fee"] == 0.9 and saved["active"] == 1
    for broken in ({"name": ""}, {"category": "пираты"}, {"rules": {"rates": []}}, {"link": "http://x"}):
        assert client.post("/api/campaigns", json={**good, **broken}).status_code == 400
    reply = client.post(
        f"/api/campaigns/{saved['id']}/banner", files={"image": ("x.png", b"not an image", "image/png")}
    )
    assert reply.status_code == 400 and "картинка" in reply.json()["error"]


def of_streamer(client, channel):
    rows = client.get("/api/moments").json()
    return [m for m in rows if m["channel"]["id"] == channel and not m["posts"]]


def frame_at(path: Path, at: float, width: int, height: int) -> np.ndarray:
    size = ["-frames:v", "1", "-vf", f"scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", str(path), *size], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(int)


def test_stream_ad_is_covered_once_for_all(ready):
    client, service, _ = ready
    first, second, *_ = of_streamer(client, "twitch:poltora_zemlekopa")
    codes = [c["code"] for c in first["versions"]["tiktok"]["checks"]]
    assert first["edit"]["cover"] is None and "stream_ads" in codes and first["versions"]["tiktok"]["verdict"] == "warn"

    url = f"/api/moments/{first['id']}"
    for broken in ([{"x": 0.9, "y": 0, "w": 0.3, "h": 0.1}], [{"x": 0, "y": 0, "w": 0.01, "h": 0.1}], [demo.AD] * 7):
        assert client.patch(url, json={"edit": {"cover": broken}}).status_code == 400
    done = client.patch(url, json={"edit": {"cover": [demo.AD], "layout": "blur"}}).json()
    assert done["versions"]["tiktok"]["verdict"] == "ok"
    # Соседний момент и все будущие получают то же пятно, а чужие каналы нет.
    assert client.get(f"/api/moments/{second['id']}").json()["edit"]["cover"] == [demo.AD]
    assert service.channel("twitch:poltora_zemlekopa")["look"]["cover"] == [demo.AD]
    assert best(client)["edit"]["cover"] is None
    # Последнее пятно убрали: вопрос про рекламу снова открыт на всех роликах, где стояло то же самое.
    again = client.patch(url, json={"edit": {"cover": None}}).json()
    assert "stream_ads" in [c["code"] for c in again["versions"]["tiktok"]["checks"]]
    assert client.get(f"/api/moments/{second['id']}").json()["edit"]["cover"] is None
    client.patch(url, json={"edit": {"cover": [demo.AD]}})

    clip = Path(service.build(first["id"], "tiktok")["path"])
    piece = service.db.one("SELECT * FROM pieces WHERE moment_id=?", [first["id"]])
    was = frame_at(Path(piece["path"]), first["start"] - piece["start"] + 4, 640, 360)
    # Кадр целиком стоит полосой посередине: берём ту же область готового ролика и сравниваем пестроту.
    box = layout.slots("blur", 16 / 9, None)[0].dst
    now_ = frame_at(clip, 4, 540, 960)
    x, y, w, h = (demo.AD[k] for k in "xywh")
    before = was[int(y * 360) + 4 : int((y + h) * 360) - 4, int(x * 640) + 4 : int((x + w) * 640) - 4]
    top, high = box.y / 2, box.h / 2
    rows = slice(int(top + y * high) + 4, int(top + (y + h) * high) - 4)
    after = now_[rows, int(x * 540) + 4 : int((x + w) * 540) - 4]

    def edges(img):
        return np.abs(np.diff(img, axis=1)).mean()

    assert edges(before) > 8 and edges(after) < edges(before) / 4


def test_contest_asks_for_its_own_words_and_for_a_claim(ready):
    client, service, _ = ready
    moment = of_streamer(client, "twitch:poltora_zemlekopa")[0]
    youtube, tiktok = (moment["versions"][p]["text"] for p in ("youtube", "tiktok"))
    assert tiktok["text"].startswith("twitch: poltora_zemlekopa\n") and "#землекопы" in tiktok["text"]
    assert youtube["title"].endswith("twitch: poltora_zemlekopa #землекопы #shorts") and len(youtube["title"]) <= 100

    past = [p for p in client.get("/api/posts").json() if p["channel"] == "Полтора Землекопа" and p["status"] == "live"]
    post = past[0]
    url = f"/api/posts/{post['id']}"

    def seen(**patch):
        assert client.patch(url, json=patch).status_code == 200
        return next(p for p in client.get("/api/posts").json() if p["id"] == post["id"])

    service.db.update("posts", post["id"], at=now() - 3 * 86_400)
    low = seen(views=40_000, claimed=False)
    assert low["payout"]["state"] == "below" and low["payout"]["left"] == 10_000 and not low["claim"]["due"]
    waiting = client.get("/api/money").json()
    high = seen(views=120_000)
    assert high["payout"] | {} == {"state": "earned", "amount": 3000, "expected": 3000, "currency": "RUB", "left": 0}
    assert high["claim"]["due"] and high["claim"]["by"] == high["at"] + 14 * 86_400
    rich = client.get("/api/money").json()
    assert rich["claims"]["posts"] == waiting["claims"]["posts"] + 1
    assert rich["claims"]["rub"] == waiting["claims"]["rub"] + 3000
    assert not seen(claimed=True)["claim"]["due"]
    # Срок вышел раньше порога: этих денег не ждём.
    service.db.update("posts", post["id"], at=now() - 20 * 86_400)
    late = seen(views=40_000, claimed=False)
    assert late["payout"]["state"] == "late" and late["payout"]["expected"] == 0


def test_insert_stops_the_clip_and_plays_once(ready):
    client, service, _ = ready
    offer = next(c for c in client.get("/api/campaigns").json() if c["rules"]["banner"].get("insert"))
    assert offer["banner_seconds"] == pytest.approx(6, abs=0.1)
    assert client.get(f"/media/banner/{offer['id']}/video").headers["content-type"] == "video/webm"

    moment = best(client)
    url = f"/api/moments/{moment['id']}"
    placed = client.patch(url, json={"campaign_id": offer["id"]}).json()
    spot, long = placed["edit"]["banner"], placed["end"] - placed["start"]
    assert set(spot["modes"].values()) == {"insert"} and 10 <= spot["at"] <= 20
    assert spot["at"] == pytest.approx(min(max(placed["peak"] - placed["start"] - 1, 10), 20), abs=0.02)
    assert placed["versions"]["tiktok"]["verdict"] == "ok"
    assert "platform" in {c["code"] for c in placed["versions"]["youtube"]["checks"] if c["level"] == "stop"}

    early = client.patch(url, json={"edit": {"banner": {**spot, "at": 4, "at_set": True}}}).json()
    assert "insert_place" in {c["code"] for c in early["versions"]["tiktok"]["checks"]}
    client.patch(url, json={"edit": {"banner": {**spot, "at": 12, "at_set": True}}})
    clip = service.build(moment["id"], "tiktok")
    assert clip["duration"] == pytest.approx(long + offer["banner_seconds"], abs=0.15)
    path = Path(clip["path"])
    under = [frame_at(path, t, 108, 192)[150:190] for t in (12.6, 17.4, 19.5)]
    assert np.abs(under[0] - under[1]).mean() < 2 < np.abs(under[1] - under[2]).mean()  # замер, потом пошёл дальше

    back = client.patch(url, json={"campaign_id": moment["campaign_id"]}).json()["edit"]["banner"]
    assert back["modes"] == moment["edit"]["banner"]["modes"] and back["y"] == moment["edit"]["banner"]["y"]


def test_video_banner_replaces_a_picture(ready, tmp_path):
    client, service, _ = ready
    offer = client.post(
        "/api/campaigns",
        json={
            "name": "Видеобаннер",
            "category": "market",
            "rules": {
                "rates": [{"platform": "tiktok", "amount": 1, "per": 1000, "currency": "RUB"}],
                "banner": {"whole_clip": True, "from": 3, "width": 0.9},
            },
        },
    ).json()
    # Как у магазинов: прозрачный вертикальный экран, а сам баннер узкой полосой внутри.
    strip = Image.new("RGBA", (540, 960), (0, 0, 0, 0))
    strip.paste((255, 210, 0, 255), (20, 100, 520, 200))
    strip.save(tmp_path / "strip.png")
    movie = tmp_path / "banner.mov"
    code = ["-c:v", "qtrle", "-pix_fmt", "argb", str(movie)]
    subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-t", "2", "-i", str(tmp_path / "strip.png"), *code], check=True
    )
    sent = client.post(f"/api/campaigns/{offer['id']}/banner", files={"image": ("b.mov", movie.read_bytes())})
    row = service.campaign(offer["id"])
    assert sent.status_code == 200 and row["banner_seconds"] == pytest.approx(2, abs=0.1)
    with Image.open(row["banner_path"]) as still:
        assert abs(still.width - 500) <= 4 and abs(still.height - 100) <= 4

    moment = of_streamer(client, "twitch:kefirych")[0]
    placed = client.patch(f"/api/moments/{moment['id']}", json={"campaign_id": offer["id"]}).json()
    assert placed["edit"]["banner"]["w"] >= 0.9
    old = Path(row["banner_path"])
    client.post(
        f"/api/campaigns/{offer['id']}/banner", files={"image": ("b.png", (tmp_path / "strip.png").read_bytes())}
    )
    row = service.campaign(offer["id"])
    assert row["banner_video"] is None and row["banner_seconds"] == 0 and not old.exists()
    client.patch(f"/api/moments/{moment['id']}", json={"campaign_id": moment["campaign_id"]})


def test_contest_from_the_list_starts_watching_the_streamer(ready):
    client, service, _ = ready
    preset = next(p for p in client.get("/api/settings").json()["presets"] if p["key"] == "leva2k")
    body = {k: preset[k] for k in ("name", "category", "rules", "note", "checked_at", "channel")}
    saved = client.post("/api/campaigns", json=body).json()
    assert saved["rules"]["rates"][0]["steps"][0] == {"views": 100_000, "amount": 30}
    channel = service.channel("twitch:leva2k")
    assert channel["watch"] == 1 and channel["name"] == "Лева2к" and channel["url"].endswith("/leva2k")
    row = next(c for c in client.get("/api/radar").json()["channels"] if c["id"] == "twitch:leva2k")
    assert row["rights_now"] == "campaign" and row["campaign"] == preset["name"]
    steps = [{"views": 100, "amount": 5}, {"views": 100, "amount": 7}]
    broken = {**preset["rules"], "rates": [{"platform": "tiktok", "currency": "USD", "steps": steps}]}
    assert client.post("/api/campaigns", json={**body, "rules": broken}).status_code == 400
    assert client.post("/api/campaigns", json={**body, "rules": {"rates": [{}]}}).status_code == 400


def test_new_account_warms_up(ready):
    client, service, _ = ready
    today = date.today()
    saved = client.patch("/api/settings", json={"fresh": {"tiktok": str(today), "pirates": "x"}}).json()
    assert saved["fresh"] == {"tiktok": str(today), "youtube": None}
    assert client.patch("/api/settings", json={"fresh": {"tiktok": "вчера"}}).status_code == 400
    client.patch("/api/settings", json={"fresh": {}})


def test_database_of_the_first_version_still_opens(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA)
    old.execute("INSERT INTO campaigns(name, category, rules, created_at) VALUES('Старая', 'market', '{}', 1)")
    old.commit()
    old.close()
    row = Database(path).one("SELECT * FROM campaigns")
    assert row["name"] == "Старая" and row["banner_video"] is None and row["banner_seconds"] == 0
    Database(path)  # второй запуск ничего не ломает


def test_strangers_are_kept_out(ready):
    client, *_ = ready
    assert client.post("/api/radar/refresh", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.patch("/api/settings", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 421
    assert client.post("/api/streams", json={"url": "http://169.254.169.254/latest"}).status_code == 502
    assert client.post("/api/streams", json={"url": "https://twitch.tv.evil.example/videos/1"}).status_code == 502


def test_password_locks_everything(tmp_path):
    config = dataclasses.replace(config_mod.load(), data=tmp_path, demo=True, password="кот")
    client = TestClient(create_app(config))
    assert client.get("/api/hello").json()["locked"] is True
    assert client.get("/api/state").status_code == 401
    assert client.get("/media/clip/1").status_code == 401
    assert client.post("/api/login", json={"password": "пёс"}).status_code == 401
    assert client.post("/api/login", json={"password": "кот"}).status_code == 200
    assert client.get("/api/state").status_code == 200


def test_secrets_never_reach_the_page(tmp_path):
    keys = {
        "twitch_id": "tw-id",
        "twitch_secret": "SECRET-1",
        "telegram_token": "SECRET-2",
        "telegram_chat": "5",
        "google_id": "g",
        "google_secret": "SECRET-3",
        "uploadpost_key": "SECRET-4",
        "uploadpost_user": "u",
    }
    client = TestClient(
        create_app(dataclasses.replace(config_mod.load(), data=tmp_path, demo=True, password="", **keys))
    )
    shown = json.dumps([client.get(p).json() for p in ("/api/settings", "/api/state", "/api/hello")])
    assert "SECRET" not in shown and '"twitch": true' in shown
