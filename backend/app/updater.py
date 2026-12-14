"""Обновление сервера по кнопке в админке (как в CyberWays): связь с контейнером updater через общий том state.

Сайт Docker не видит. Он только пишет запрос STATE_DIR/.updater/request.json («check» или «update»)
и читает то, что пишет updater: alive.json (модуль работает), status.json (ход обновления),
available.json (есть ли новая версия на GitHub) и update.log (журнал). Сам процесс — deploy/updater/updater.sh."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

from .config import settings

ALIVE_FOR = 60
REQUEST_STALE = 120
LOG_LIMIT = 64 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
STEPS = {"check": "Проверка версии", "backup": "Копия базы и кода", "download": "Скачивание",
         "install": "Сборка и перезапуск", "rollback": "Откат", "done": "Готово"}


class UpdateError(ValueError):
    pass


def state_dir() -> Path:
    return Path(settings.state_dir) / ".updater"


def _read(name: str) -> dict:
    try:
        data = json.loads((state_dir() / name).read_text(encoding="utf-8")[:65536])
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _text(value, limit: int = 400) -> str:
    return str(value or "")[:limit]


def _sha(value) -> str | None:
    value = str(value or "")
    return value if SHA.fullmatch(value) else None


def _pending() -> dict | None:
    path = state_dir() / "request.json"
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return None
    if age > REQUEST_STALE:
        return None
    return {"action": _read("request.json").get("action"), "age": int(age)}


def read_log() -> str:
    try:
        with open(state_dir() / "update.log", "rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - LOG_LIMIT))
            return stream.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _changes(value) -> list[dict]:
    """Что нового между установленной и последней версией — как прислал updater, только проверенные поля."""
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and _sha(item.get("sha")):
            out.append(dict(sha=item["sha"], message=_text(item.get("message"), 200),
                            date=_text(item.get("date"), 40) or None, author=_text(item.get("author"), 60)))
    return out[:30]


def view() -> dict:
    alive = _read("alive.json")
    at_ts = alive.get("at_ts")
    online = isinstance(at_ts, (int, float)) and 0 <= time.time() - at_ts <= ALIVE_FOR
    st = _read("status.json")
    av = _read("available.json")
    state = st.get("state") if st.get("state") in ("idle", "running", "ok", "failed") else "idle"
    current = _sha(av.get("current")) or _sha(st.get("to") if state == "ok" else None)
    latest = _sha(av.get("latest"))
    pending = _pending()
    return dict(
        online=online, configured=bool(alive.get("repo")), token=bool(alive.get("token")),
        repo=_text(alive.get("repo") or av.get("repo"), 120), branch=_text(alive.get("branch") or av.get("branch"), 80),
        status=dict(state=state, step=_text(st.get("step"), 20), step_label=STEPS.get(st.get("step"), ""),
                    message=_text(st.get("message")), from_commit=_sha(st.get("from")), to_commit=_sha(st.get("to")),
                    started_at=_text(st.get("started_at"), 40) or None, updated_at=_text(st.get("updated_at"), 40) or None),
        available=dict(ok=av.get("ok") is True, checked_at=_text(av.get("checked_at"), 40) or None,
                       current=current, latest=latest, message=_text(av.get("message"), 300),
                       date=_text(av.get("date"), 40) or None, error=_text(av.get("error")),
                       ahead=av.get("ahead") if isinstance(av.get("ahead"), int) else None,
                       changes=_changes(av.get("changes"))),
        current_known=bool(current),
        update_available=bool(latest and latest != current),
        pending=pending["action"] if pending else None,
        busy=state == "running" or bool(pending),
        log=read_log())


def request(action: str, by: str) -> None:
    if action not in ("check", "update"):
        raise UpdateError("Неизвестное действие")
    current = view()
    if not current["online"]:
        raise UpdateError("Модуль обновления не запущен на сервере — см. README, раздел «Обновление»")
    if current["busy"]:
        raise UpdateError("Обновление уже идёт — дождитесь окончания")
    if action == "update" and not current["configured"]:
        raise UpdateError("В .env на сервере не указан UPDATE_REPO")
    root = state_dir()
    root.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".request-", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"action": action, "by": re.sub(r"[^\w .@-]", "", by)[:60], "at": int(time.time())}, stream)
        os.chmod(tmp, 0o644)
        os.replace(tmp, root / "request.json")
    finally:
        Path(tmp).unlink(missing_ok=True)
