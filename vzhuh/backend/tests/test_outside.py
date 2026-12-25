"""Разговор с чужими серверами: вместо них подставные, проверяем, что именно мы им шлём."""

import dataclasses
import json
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from vzhuh import chat, oauth
from vzhuh import config as config_mod
from vzhuh.db import Database, now
from vzhuh.jobs import Jobs
from vzhuh.publish import PublishError
from vzhuh.publish.telegram import Poller, Telegram, TelegramRoute
from vzhuh.publish.tiktok import TikTokRoute
from vzhuh.publish.uploadpost import UploadPostRoute
from vzhuh.publish.youtube import CHUNK, YouTubeRoute
from vzhuh.service import Service
from vzhuh.sources.twitch import LiveChat, Twitch, _seconds, parse_irc
from vzhuh.sources.web import platform_of

CAPTION = {"title": "Он не сохранился #shorts", "text": "Он не сохранился\nРеклама", "tags": ["реклама", "прыг"]}


@pytest.fixture
def config(tmp_path):
    return dataclasses.replace(
        config_mod.load(),
        data=tmp_path,
        demo=False,
        google_id="gid",
        google_secret="gsec",
        tiktok_key="tkey",
        tiktok_secret="tsec",
        telegram_token="BOT-TOKEN",
        telegram_chat="77",
        uploadpost_key="up",
        uploadpost_user="me",
    )


def server(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class Signed:
    def token(self, service):
        return f"token-{service}"


def clip(tmp_path, size):
    path = tmp_path / "clip.mp4"
    path.write_bytes(bytes(size))
    return path


def test_youtube_resumes_after_a_break(tmp_path):
    size = CHUNK * 2 + 10
    calls = []

    def handler(request):
        if request.method == "POST":
            calls.append(json.loads(request.content))
            assert request.headers["authorization"] == "Bearer token-youtube"
            return httpx.Response(200, headers={"Location": "https://upload.example/1"})
        span = request.headers["content-range"]
        calls.append(span)
        if span == f"bytes */{size}":
            return httpx.Response(308, headers={"Range": f"bytes=0-{CHUNK - 1}"})
        if span.startswith("bytes 0-"):
            return (
                httpx.Response(503)
                if calls.count(span) == 1
                else httpx.Response(308, headers={"Range": f"bytes=0-{CHUNK - 1}"})
            )
        if span.startswith(f"bytes {CHUNK}-"):
            return httpx.Response(308, headers={"Range": f"bytes=0-{CHUNK * 2 - 1}"})
        assert span == f"bytes {CHUNK * 2}-{size - 1}/{size}" and len(request.content) == 10
        return httpx.Response(200, json={"id": "abc"})

    sent = YouTubeRoute(Signed(), server(handler), pause=0).send(clip(tmp_path, size), CAPTION, paid=True)
    assert (sent.status, sent.url) == ("live", "https://www.youtube.com/shorts/abc")
    assert calls[0]["paidProductPlacementDetails"] == {"hasPaidProductPlacement": True}
    assert calls[0]["status"]["privacyStatus"] == "public"


def test_youtube_refusal_is_explained_and_not_retried(tmp_path):
    route = YouTubeRoute(Signed(), server(lambda r: httpx.Response(403, json={"error": {"message": "quotaExceeded"}})))
    with pytest.raises(PublishError, match="quotaExceeded") as caught:
        route.send(clip(tmp_path, 10), CAPTION, paid=False)
    assert caught.value.retry is False


@pytest.mark.parametrize("size,chunks", [(5_000_000, 1), (100 * 1024 * 1024, 3)])
def test_tiktok_sends_a_draft_in_valid_chunks(tmp_path, size, chunks):
    spans = []

    def handler(request):
        if request.url.path.endswith("inbox/video/init/"):
            info = json.loads(request.content)["source_info"]
            assert info["total_chunk_count"] == chunks == max(size // info["chunk_size"], 1)
            return httpx.Response(200, json={"data": {"publish_id": "p1", "upload_url": "https://up.example/x"}})
        if request.url.path.endswith("status/fetch/"):
            return httpx.Response(200, json={"data": {"status": "SEND_TO_USER_INBOX"}})
        first, last = request.headers["content-range"].split()[1].split("/")[0].split("-")
        assert int(last) - int(first) + 1 == len(request.content)
        spans.append((int(first), int(last)))
        return httpx.Response(201)

    sent = TikTokRoute(Signed(), server(handler), pause=0).send(clip(tmp_path, size), CAPTION, paid=True)
    assert sent.status == "draft" and len(spans) == chunks
    assert spans[0][0] == 0 and spans[-1][1] == size - 1
    assert all(b[0] == a[1] + 1 for a, b in zip(spans, spans[1:]))


def test_upload_post_fields_and_failure(config, tmp_path):
    seen = {}

    def handler(request):
        seen["auth"], seen["body"] = request.headers["authorization"], request.read()
        return httpx.Response(
            200, json={"success": True, "results": {"tiktok": {"success": True, "url": "https://t/1"}}}
        )

    sent = UploadPostRoute(config, "tiktok", server(handler)).send(clip(tmp_path, 10), CAPTION, paid=True)
    assert sent.url == "https://t/1" and seen["auth"] == "Apikey up"
    assert b'name="platform[]"' in seen["body"] and b'name="user"' in seen["body"]
    bad = server(lambda r: httpx.Response(200, json={"results": {"tiktok": {"success": False, "error": "лимит"}}}))
    with pytest.raises(PublishError, match="лимит"):
        UploadPostRoute(config, "tiktok", bad).send(clip(tmp_path, 10), CAPTION, paid=True)


def test_telegram_sends_video_and_obeys_only_its_owner(config, tmp_path):
    calls, decisions = [], []

    def handler(request):
        calls.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

    bot = Telegram(config, server(handler))
    assert TelegramRoute(bot, 3).send(clip(tmp_path, 10), CAPTION, paid=True).status == "draft"
    poller = Poller(bot, lambda action, number: decisions.append((action, number)) or "ок")
    poller.accept({"id": "1", "data": "ok:12", "message": {"chat": {"id": 77}}})
    poller.accept({"id": "2", "data": "ok:13", "message": {"chat": {"id": 666}}})
    poller.accept({"id": "3", "data": "ok:; DROP", "message": {"chat": {"id": 77}}})
    assert decisions == [("ok", 12)] and calls == ["sendVideo", "answerCallbackQuery"]


def test_telegram_token_never_leaks_into_errors(config):
    def broken(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with pytest.raises(PublishError) as caught:
        Telegram(config, server(broken))._call("getMe")
    assert "BOT-TOKEN" not in str(caught.value) and caught.value.retry


def test_login_flow(config, tmp_path):
    db = Database(tmp_path / "x.db")
    asked = []

    def handler(request):
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        asked.append(form)
        return httpx.Response(200, json={"access_token": f"a{len(asked)}", "refresh_token": "r", "expires_in": 30})

    accounts = oauth.Accounts(config, db, server(handler))
    link = urlsplit(accounts.start("tiktok"))
    query = {k: v[0] for k, v in parse_qs(link.query).items()}
    assert query["client_key"] == "tkey" and len(query["code_challenge"]) == 64  # hex, а не base64
    with pytest.raises(PublishError):
        accounts.finish("tiktok", "code", "чужой state")
    query = {k: v[0] for k, v in parse_qs(urlsplit(accounts.start("tiktok")).query).items()}
    accounts.finish("tiktok", "code", query["state"])
    assert asked[0]["code_verifier"] and asked[0]["client_key"] == "tkey"
    with pytest.raises(PublishError):  # один и тот же вход дважды не сработает
        accounts.finish("tiktok", "code", query["state"])
    assert accounts.token("tiktok") == "a2" and asked[1]["grant_type"] == "refresh_token"


def test_twitch_pages_and_relogin():
    state = {"logins": 0, "pages": 0}

    def handler(request):
        if request.url.host == "id.twitch.tv":
            state["logins"] += 1
            return httpx.Response(200, json={"access_token": f"t{state['logins']}", "expires_in": 5000})
        if request.headers["authorization"] == "Bearer t1":
            return httpx.Response(401)
        state["pages"] += 1
        row = {
            "user_id": "1",
            "user_login": "a",
            "user_name": "А",
            "title": "т",
            "game_name": "и",
            "viewer_count": 5,
            "started_at": "2026-12-24T10:00:00Z",
        }
        cursor = {"cursor": "next"} if state["pages"] == 1 else {}
        return httpx.Response(200, json={"data": [row] * 100, "pagination": cursor})

    rows = Twitch("id", "secret", server(handler)).live(limit=150)
    assert len(rows) == 150 and state == {"logins": 2, "pages": 2} and rows[0]["started_at"] == 1_798_106_400
    assert _seconds("3h8m33s") == 11313 and _seconds("45s") == 45


def test_live_chat_recorder(tmp_path):
    began = int(time.time()) - 100
    lines = (
        f"@display-name=Вася;tmi-sent-ts={(began + 42) * 1000} :vasya!v@v PRIVMSG #kef :АХАХА\r\n"
        "PING :tmi.twitch.tv\r\n:petya!p@p PRIVMSG #kef :\x01ACTION ору\x01\r\n"
    ).encode()
    ours, theirs = socket.socketpair()
    heard = []

    def twitch():
        while b"JOIN" not in b"".join(heard):
            heard.append(theirs.recv(4096))
        theirs.sendall(lines[:30])
        time.sleep(0.05)
        theirs.sendall(lines[30:])
        heard.append(theirs.recv(4096))

    side = threading.Thread(target=twitch)
    side.start()
    out = tmp_path / "live.jsonl"
    recorder = LiveChat("Kef", began, out, connect=lambda: ours)
    recorder.start()
    side.join(5)
    recorder.stop.set()
    theirs.close()
    recorder.join(8)
    said = chat.load(out)
    assert [(m.user, m.text) for m in said] == [("Вася", "АХАХА"), ("petya", "ору")]
    assert said[0].t == 42 and b"JOIN #kef" in b"".join(heard) and b"PONG" in heard[-1]
    assert parse_irc(":tmi.twitch.tv 001 justinfan :Welcome") is None


def test_only_known_sites_are_opened():
    assert platform_of("https://www.twitch.tv/videos/1") == "twitch"
    assert platform_of("https://youtu.be/abc") == "youtube"
    for bad in (
        "http://127.0.0.1:8080/",
        "file:///etc/passwd",
        "https://evil.example/?u=twitch.tv",
        "twitch.tv/videos/1",
    ):
        with pytest.raises(Exception, match="ссылк"):
            platform_of(bad)


def test_restart_never_sends_twice(config, tmp_path):
    db = Database(tmp_path / "y.db")
    jobs = Jobs(Service(config, db))
    db.insert("channels", id="c", platform="twitch", login="c", name="C", created_at=1)
    stream = db.insert("streams", channel_id="c", source="web", created_at=1)
    moment = db.insert("moments", stream_id=stream, peak=1, start=0, end=30, score=1, created_at=1)
    post = db.insert(
        "posts", moment_id=moment, platform="youtube", route="youtube", at=1, status="sending", created_at=1
    )
    db.insert("jobs", kind="publish", payload={"post_id": post}, status="running", created_at=1)
    again = db.insert("jobs", kind="prepare", payload={"moment_id": moment}, status="running", created_at=1)
    jobs.recover()
    assert db.one("SELECT status FROM posts")["status"] == "failed"
    assert {j["id"] for j in db.all("SELECT id FROM jobs WHERE status='queued'")} == {again}

    flaky = {"kind": "publish", "payload": {"post_id": post}}
    jobs._retry(flaky, PublishError("нет связи", retry=True))
    row = db.one("SELECT status, at FROM posts")
    assert row["status"] == "planned" and row["at"] > now() + 500
    db.update("posts", post, status="failed")
    jobs._retry(flaky, PublishError("нельзя", retry=False))
    assert db.one("SELECT status FROM posts")["status"] == "failed"
