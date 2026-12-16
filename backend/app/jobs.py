"""Многошаговые задачи (нарезка, ролик из ссылки, UGC). Воркер берёт по одной задаче за раз: на маленьком
сервере ffmpeg занимает весь процессор. Промежуточные результаты сохраняются, поэтому после перезапуска задача
продолжается с того же шага, не оплачивая распознавание или ИИ повторно."""
from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import db
from .models import Generation, Job, now
from .storage import get_storage
from .store import stopped

log = logging.getLogger("ways.jobs")


class JobError(Exception):
    """Понятная пользователю ошибка: задача завершается с этим текстом."""


class Canceled(Exception):
    pass


class Context:
    def __init__(self, session: AsyncSession, job: Job):
        self.session = session
        self.job = job

    @property
    def workdir(self) -> Path:
        path = get_storage().path(f"jobs/{self.job.user_id}/{self.job.id}")
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def update(self, stage: str | None = None, progress: float | None = None, **state) -> None:
        """Сохранить шаг, процент и данные состояния; заодно проверить, не нажали ли «Отменить»."""
        job = self.job
        if stage is not None:
            job.stage = stage[:200]
        if progress is not None:
            job.progress = max(0, min(100, int(progress)))
        if state:
            job.state = {**(job.state or {}), **state}
        await self.session.commit()
        await self.session.refresh(job, ["cancel_requested"])
        if job.cancel_requested:
            raise Canceled()


def _handlers() -> dict:
    from . import clips, link_video, reformat, ugc
    return {"clips": clips.run, "link_video": link_video.run, "ugc": ugc.run, "reformat": reformat.run}


async def reset_interrupted() -> None:
    """После перезапуска воркера задачи «в работе» продолжаются с сохранённого шага."""
    async with db.SessionLocal() as session:
        await session.execute(update(Job).where(Job.status == "running").values(status="queued"))
        await session.commit()


def cleanup(job: Job) -> None:
    shutil.rmtree(get_storage().path(f"jobs/{job.user_id}/{job.id}"), ignore_errors=True)


async def tick() -> bool:
    """Выполнить одну задачу. True — что-то сделано."""
    async with db.SessionLocal() as session:
        if await stopped(session):
            return False
        due = or_(Job.next_run_at.is_(None), Job.next_run_at <= now())
        job = await session.scalar(select(Job).where(Job.status == "queued", due).order_by(Job.created_at)
                                   .limit(1).with_for_update(skip_locked=True))
        if job is None:
            return False
        if job.cancel_requested:
            job.status, job.finished_at, job.error = "canceled", now(), "Отменено"
            cleanup(job)
            await session.commit()
            return True
        job.status, job.attempts = "running", job.attempts + 1
        await session.commit()
        handler = _handlers().get(job.kind)
        ctx = Context(session, job)
        try:
            if handler is None:
                raise JobError("Неизвестный тип задачи")
            wait = await handler(ctx)
        except Canceled:
            job.status, job.finished_at, job.error = "canceled", now(), "Отменено"
            cleanup(job)
        except JobError as exc:
            # рабочая папка остаётся: «Повторить» продолжит с сохранённого шага
            job.status, job.finished_at, job.error = "failed", now(), str(exc)[:1000]
        except Exception as exc:  # noqa: BLE001
            log.exception("Задача %s", job.id)
            await session.rollback()
            job = await session.get(Job, ctx.job.id)
            if job.attempts >= 3:
                job.status, job.finished_at = "failed", now()
                job.error = f"Сбой: {str(exc)[:500]}"
            else:
                job.status, job.error = "queued", f"Повтор после сбоя: {str(exc)[:300]}"
                job.next_run_at = now() + timedelta(seconds=60 * job.attempts)
        else:
            if wait:
                # задача ждёт внешний сервис (Higgsfield) — вернётся в очередь позже
                job.status, job.next_run_at = "queued", now() + timedelta(seconds=wait)
            else:
                job.status, job.finished_at, job.progress, job.error = "completed", now(), 100, ""
                job.stage = "Готово"
                cleanup(job)
                await _auto_publish(session, job)
        await session.commit()
        return True


async def _auto_publish(session: AsyncSession, job: Job) -> None:
    """Готовые ролики задачи — на одобрение в Telegram, если это включено в настройках публикации."""
    from . import publishing
    if job.run_id:
        return  # задачу запустил сценарий — он и решает, что публиковать
    if job.kind == "reformat":
        return  # другой формат уже опубликованного ролика: публикуют вручную, выбирая формат под сеть
    gens = (await session.scalars(select(Generation).where(Generation.job_id == job.id,
                                                           Generation.endpoint_id.startswith("ways/"),
                                                           Generation.status == "completed"))).all()
    for g in gens:
        try:
            await publishing.auto_create(session, g)
        except Exception:  # noqa: BLE001
            log.exception("Автопубликация ролика %s", g.id)


async def delete_job(session: AsyncSession, job: Job, with_videos: bool) -> None:
    storage = get_storage()
    gens = (await session.scalars(select(Generation).where(Generation.job_id == job.id))).all()
    for g in gens:
        if with_videos:
            for f in g.files or []:
                storage.delete(f["key"])
            await session.delete(g)
        else:
            g.job_id = None
    cleanup(job)
    await session.delete(job)
    await session.commit()
