"""Чтение чата и понимание, что в нём происходит.

Чат - самый точный датчик интересного: зритель пишет «ахахах» быстрее, чем
любая модель успеет посмотреть видео.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Message:
    t: float
    user: str
    text: str


LAUGH = re.compile(
    r"(?:[хx][аaеeоoиi]){2,}|(?:[аaеeыоo][хx]){2,}|\b[аaпхx]{5,}\b"
    r"|\bо+р+у+\b|\bор(?:нул|у+н|ём|ем)\w*|\bрж[уё]\w*|\bугар\w*|\bло+л\b|\bкек\w*|\bлмао\b|\bхд+\b"
    r"|\){4,}|[😂🤣💀😹]"
    r"|\b(?:kekw?|kekl|lul[wz]?|omegalul|icant|lmao+|pepelaugh|xd+)\b",
    re.IGNORECASE,
)
HYPE = re.compile(
    r"\b(?:жесть|вау|ппц|пипец|капец|офиге|охрен|ахрен|о[хф]у[её]|аху[её]|[её]бать|нифига|нихуя"
    r"|имба|красав|гений|гениальн|легенда|шок|мощ[ьн]|wtf|omg|pog|holy|insane)\w*"
    r"|ничего себе|[!?]{3,}",
    re.IGNORECASE,
)
ASK = re.compile(
    r"\bклип(?:ани|аните|ни|ните|уй|уйте|ай|айте|ы|ец|)\b|\bнарезк\w*|\bнарезчик\w*|\bclip(?:\s?(?:it|that))?\b",
    re.IGNORECASE,
)
COMMAND = re.compile(r"^\s*[!/]\w+")


def is_laugh(text: str) -> bool:
    return bool(LAUGH.search(text))


def is_hype(text: str) -> bool:
    return bool(HYPE.search(text))


def is_ask(text: str) -> bool:
    """Зритель прямо просит сделать клип."""
    return bool(ASK.search(text))


def top_quote(messages: Iterable[Message], *, min_people: int = 2) -> str:
    """Фраза, которую чат повторял сам: готовый крючок для подписи."""
    people: dict[str, set[str]] = {}
    shown: dict[str, Counter[str]] = {}
    for msg in messages:
        text = " ".join(msg.text.split())
        words = re.findall(r"[а-яёa-z]{2,}", text.lower())
        if not 2 <= len(words) <= 9 or COMMAND.match(text) or "http" in text.lower():
            continue
        if is_laugh(text) or is_ask(text):
            continue
        key = " ".join(words)
        people.setdefault(key, set()).add(msg.user)
        shown.setdefault(key, Counter())[text] += 1
    ranked = sorted(people, key=lambda k: (-len(people[k]), len(k)))
    if not ranked or len(people[ranked[0]]) < min_people:
        return ""
    return shown[ranked[0]].most_common(1)[0][0].strip(" .!)(")


def load(path: Path) -> list[Message]:
    """Открывает лог любого из поддерживаемых видов, сортирует по времени."""
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return []
    messages = _twitch_downloader(text) if _is_twitch_downloader(text) else _lines(text)
    return sorted(messages, key=lambda m: m.t)


def _is_twitch_downloader(text: str) -> bool:
    return text.startswith("{") and '"comments"' in text[:200_000] and "\n{" not in text[:2_000]


def _twitch_downloader(text: str) -> list[Message]:
    """Формат TwitchDownloaderCLI: один объект со списком comments."""
    out = []
    for item in json.loads(text).get("comments", []):
        body = (item.get("message") or {}).get("body") or ""
        user = (item.get("commenter") or {}).get("display_name") or "?"
        out.append(Message(float(item.get("content_offset_seconds") or 0), user, body))
    return out


def _lines(text: str) -> list[Message]:
    """Построчный JSON: свой формат или live_chat из yt-dlp."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "replayChatItemAction" in item:
            out.extend(_youtube(item["replayChatItemAction"]))
        elif "text" in item and "t" in item:
            out.append(Message(float(item["t"]), str(item.get("user", "?")), str(item["text"])))
    return out


def _youtube(action: dict) -> list[Message]:
    out = []
    offset = float(action.get("videoOffsetTimeMsec") or 0) / 1000
    for sub in action.get("actions", []):
        item = (sub.get("addChatItemAction") or {}).get("item") or {}
        node = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
        if not node:
            continue
        parts = []
        for run in (node.get("message") or {}).get("runs", []):
            if "text" in run:
                parts.append(run["text"])
            elif "emoji" in run:
                emoji = run["emoji"]
                parts.append((emoji.get("shortcuts") or [emoji.get("emojiId", "")])[0])
        user = (node.get("authorName") or {}).get("simpleText") or "?"
        out.append(Message(offset, user, "".join(parts)))
    return out


def save(path: Path, messages: Iterable[Message]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for msg in messages:
            row = {"t": round(msg.t, 2), "user": msg.user, "text": msg.text}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
