"""Задачи: нарезка длинного видео (дальше — ролики из ссылки и UGC). Загрузка больших файлов."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import budget, jobs, link_video, media_tools, production, reformat, ugc
from ..db import get_session
from ..deps import current_user
from ..models import CatalogModel, Generation, Job, User, now
from ..storage import get_storage
from ..store import get_key, stopped
from .studio import gen_view, model_view

router = APIRouter(prefix="/api", tags=["jobs"])

VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/webm", "video/x-matroska", "video/x-msvideo", "video/mpeg"}
BIG_UPLOAD_LIMIT = 8 * 1024**3
MIN_FREE = 2 * 1024**3


def job_view(j: Job, clips: list[Generation] | None = None) -> dict:
    data = {"id": j.id, "kind": j.kind, "title": j.title, "status": j.status, "stage": j.stage,
            "progress": j.progress, "options": {k: v for k, v in (j.options or {}).items() if k != "upload_key"},
            "result": j.result or {}, "error": j.error, "cost": float(j.cost or 0),
            "cancel_requested": j.cancel_requested,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}
    if clips is not None:
        # готовые ролики задачи (ways/…) и сцены Higgsfield, из которых они собраны
        data["clips"] = [gen_view(g) for g in clips if g.endpoint_id.startswith("ways/")]
        scenes = [g for g in clips if not g.endpoint_id.startswith("ways/")]
        data["scenes"] = {"total": len(scenes), "done": sum(1 for g in scenes if g.status == "completed"),
                          "failed": sum(1 for g in scenes if g.status in ("failed", "nsfw", "canceled"))}
    return data


async def _clips(session: AsyncSession, job_ids: list[str]) -> dict[str, list[Generation]]:
    if not job_ids:
        return {}
    rows = (await session.scalars(select(Generation).where(Generation.job_id.in_(job_ids))
                                  .order_by(Generation.created_at))).all()
    out: dict[str, list[Generation]] = {}
    for g in rows:
        out.setdefault(g.job_id, []).append(g)
    return out


@router.post("/uploads/video")
async def upload_video(file: UploadFile = File(...), user: User = Depends(current_user)):
    """Длинное видео для нарезки: пишется на диск кусками, до 8 ГБ."""
    if file.content_type not in VIDEO_TYPES:
        raise HTTPException(400, "Нужен видеофайл (mp4, mov, webm, mkv)")
    storage = get_storage()
    if storage.usage()["free"] and storage.usage()["free"] < MIN_FREE:
        raise HTTPException(507, "На сервере меньше 2 ГБ свободного места")
    key = storage.new_key(f"uploads/{user.id}", file.filename or "video.mp4")
    target = storage.path(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    size = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > BIG_UPLOAD_LIMIT:
                    raise HTTPException(400, "Файл больше 8 ГБ")
                out.write(chunk)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, target)
    return {"key": key, "url": storage.url(key), "size": size, "name": file.filename or ""}


class ClipsIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    upload_key: str = Field(default="", max_length=300)
    title: str = Field(default="", max_length=300)
    count: int = Field(default=5, ge=1, le=15)
    min_seconds: int = Field(default=15, ge=5, le=180)
    max_seconds: int = Field(default=60, ge=10, le=180)
    layout: str = Field(default="crop", pattern="^(crop|blur|original)$")
    subtitles: bool = True
    language: str = Field(default="", max_length=10)
    instructions: str = Field(default="", max_length=1000)
    ai_label: bool = False
    keep_source: bool = False

    @model_validator(mode="after")
    def check(self):
        if bool(self.url.strip()) == bool(self.upload_key.strip()):
            raise ValueError("Укажите ссылку или загрузите файл")
        if self.url and not self.url.strip().lower().startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        if self.min_seconds > self.max_seconds:
            raise ValueError("Минимальная длина больше максимальной")
        return self


@router.post("/clips")
async def create_clips(data: ClipsIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые задачи не запускаются")
    if not await get_key(session, "openai"):
        raise HTTPException(400, "Для распознавания речи нужен ключ OpenAI — добавьте его в админке, раздел «Ключи»")
    options = data.model_dump()
    if data.upload_key:
        if not data.upload_key.startswith(f"uploads/{user.id}/"):
            raise HTTPException(400, "Файл не найден")
        try:
            path = get_storage().path(data.upload_key)
        except ValueError as exc:
            raise HTTPException(400, "Файл не найден") from exc
        if not path.is_file():
            raise HTTPException(400, "Файл не найден — загрузите его снова")
    job = Job(user_id=user.id, kind="clips", title=data.title.strip(), options=options, state={}, result={},
              stage="В очереди")
    session.add(job)
    await session.commit()
    return job_view(job, [])


class LinkVideoIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    image_keys: list[str] = Field(default_factory=list, max_length=6)
    title: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=3000)
    style: str = Field(default="review", pattern="^(review|ad|news)$")
    seconds: int = Field(default=30, ge=10, le=60)
    language: str = Field(default="русский", max_length=40)
    endpoint_id: str = Field(min_length=1, max_length=200)
    voice: bool = True
    voice_name: str = Field(default="nova", max_length=20)
    voice_style: str = Field(default="", max_length=500)
    subtitles: bool = True
    instructions: str = Field(default="", max_length=1000)
    ai_label: bool = True

    @model_validator(mode="after")
    def check(self):
        if not self.url.strip() and not self.image_keys:
            raise ValueError("Дайте ссылку или загрузите фото")
        if self.url and not self.url.strip().lower().startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        if not self.url.strip() and not (self.notes.strip() or self.title.strip()):
            raise ValueError("Без ссылки опишите товар или тему — ИИ напишет сценарий по описанию")
        return self


@router.get("/link-video/models")
async def link_video_models(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Видеомодели, которые оживляют картинку (для сцен ролика из ссылки)."""
    rows = (await session.scalars(select(CatalogModel).where(CatalogModel.enabled.is_(True),
                                                             CatalogModel.category == "video")
                                  .order_by(CatalogModel.family_name, CatalogModel.title))).all()
    return [model_view(m) | {"scene_cost": float(budget.estimate(m, production.scene_params(
                m, "x", "https://x/x.jpg", link_video.SCENE_SECONDS)))}
            for m in rows if production.image_field(m) is not None]


@router.post("/link-video")
async def create_link_video(data: LinkVideoIn, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые задачи не запускаются")
    if not await get_key(session, "higgsfield"):
        raise HTTPException(400, "Нет ключа Higgsfield — добавьте его в админке, раздел «Ключи»")
    if (data.voice or data.subtitles) and not await get_key(session, "openai"):
        raise HTTPException(400, "Для озвучки и субтитров нужен ключ OpenAI — добавьте его или выключите их")
    model = await session.get(CatalogModel, data.endpoint_id)
    if model is None or not model.enabled:
        raise HTTPException(404, "Модель не найдена или выключена")
    if production.image_field(model) is None:
        raise HTTPException(400, "Эта модель не принимает картинку — выберите модель «image to video»")
    for key in data.image_keys:
        if not key.startswith(f"uploads/{user.id}/"):
            raise HTTPException(400, "Фото не найдено — загрузите его снова")
    job = Job(user_id=user.id, kind="link_video", title=data.title.strip(), options=data.model_dump(), state={},
              result={}, stage="В очереди")
    session.add(job)
    await session.commit()
    return job_view(job, [])


class UgcIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    image_keys: list[str] = Field(default_factory=list, max_length=4)
    title: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=3000)
    tone: str = Field(default="honest", pattern="^(honest|excited|unboxing|problem)$")
    seconds: int = Field(default=15, ge=5, le=45)
    language: str = Field(default="русский", max_length=40)
    actor_key: str = Field(default="", max_length=300)
    actor_notes: str = Field(default="", max_length=500)
    image_endpoint_id: str = Field(default="", max_length=200)
    endpoint_id: str = Field(min_length=1, max_length=200)
    subtitles: bool = True
    instructions: str = Field(default="", max_length=1000)
    ai_label: bool = True

    @model_validator(mode="after")
    def check(self):
        if not self.url.strip() and not self.image_keys:
            raise ValueError("Дайте ссылку на товар или загрузите его фото")
        if self.url and not self.url.strip().lower().startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        if not self.url.strip() and not (self.notes.strip() or self.title.strip()):
            raise ValueError("Без ссылки опишите товар — ИИ напишет реплики по описанию")
        if not self.actor_key and not self.image_endpoint_id:
            raise ValueError("Загрузите фото героя или выберите модель, которая его нарисует")
        return self


@router.get("/ugc/models")
async def ugc_models(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Видеомодели с референсами (Seedance 2.0 и т. п.) и модели картинок для героя."""
    rows = (await session.scalars(select(CatalogModel).where(CatalogModel.enabled.is_(True))
                                  .order_by(CatalogModel.family_name, CatalogModel.title))).all()
    video = [model_view(m) for m in rows if m.category == "video" and ugc.video_models_ok(m)]
    video.sort(key=lambda m: (0 if "seedance" in m["endpoint_id"] else 1))
    image = [model_view(m) for m in rows if m.category == "image"]
    image.sort(key=lambda m: (0 if "soul" in m["endpoint_id"] else 1))
    return {"video": video, "image": image}


@router.post("/ugc")
async def create_ugc(data: UgcIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые задачи не запускаются")
    if not await get_key(session, "higgsfield"):
        raise HTTPException(400, "Нет ключа Higgsfield — добавьте его в админке, раздел «Ключи»")
    model = await session.get(CatalogModel, data.endpoint_id)
    if model is None or not model.enabled or not ugc.video_models_ok(model):
        raise HTTPException(400, "Нужна видеомодель с референсами, например Seedance 2.0 reference to video")
    if not data.actor_key:
        image_model = await session.get(CatalogModel, data.image_endpoint_id)
        if image_model is None or not image_model.enabled or image_model.category != "image":
            raise HTTPException(400, "Модель для героя не найдена или выключена")
    for key in [*data.image_keys, *([data.actor_key] if data.actor_key else [])]:
        if not key.startswith(f"uploads/{user.id}/"):
            raise HTTPException(400, "Фото не найдено — загрузите его снова")
    job = Job(user_id=user.id, kind="ugc", title=data.title.strip(), options=data.model_dump(), state={},
              result={}, stage="В очереди")
    session.add(job)
    await session.commit()
    return job_view(job, [])


class ReformatIn(BaseModel):
    generation_id: str = Field(min_length=1, max_length=32)
    formats: list[str] = Field(min_length=1, max_length=len(reformat.FORMATS))
    fit: str = Field(default="blur", pattern="^(crop|blur)$")
    focus: str = Field(default="auto", pattern="^(auto|center|start|end)$")
    logo: bool = True
    subtitles: bool = False

    @model_validator(mode="after")
    def check(self):
        bad = [f for f in self.formats if f not in reformat.FORMATS]
        if bad:
            raise ValueError("Неизвестный формат: " + ", ".join(bad))
        self.formats = list(dict.fromkeys(self.formats))
        return self


async def _family_root(session: AsyncSession, user: User, gen_id: str) -> Generation:
    """Исходный ролик семьи форматов: для пересобранного — его исходник (если он ещё есть)."""
    g = await session.get(Generation, gen_id)
    if g is None or g.user_id != user.id:
        raise HTTPException(404, "Ролик не найден")
    if g.endpoint_id == reformat.ENDPOINT and (g.params or {}).get("source_id"):
        root = await session.get(Generation, g.params["source_id"])
        if root is not None and root.user_id == user.id:
            return root
    return g


async def family_variants(session: AsyncSession, user_id: int, root_id: str) -> list[Generation]:
    return list((await session.scalars(select(Generation).where(
        Generation.user_id == user_id, Generation.endpoint_id == reformat.ENDPOINT,
        Generation.params["source_id"].as_string() == root_id).order_by(Generation.created_at))).all())


@router.post("/reformat")
async def create_reformat(data: ReformatIn, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    """Пересобрать ролик под другие форматы кадра. Платно только распознавание речи для субтитров."""
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые задачи не запускаются")
    root = await _family_root(session, user, data.generation_id)
    if root.category != "video" or root.status != "completed" or reformat.source_file(root) is None:
        raise HTTPException(400, "Пересобрать можно только готовое видео")
    if data.subtitles and not await get_key(session, "openai"):
        raise HTTPException(400, "Для субтитров нужен ключ OpenAI — добавьте его в админке или выключите субтитры")
    busy = await session.scalar(select(func.count()).select_from(Job).where(
        Job.user_id == user.id, Job.kind == "reformat", Job.status.in_(("queued", "running")),
        Job.options["generation_id"].as_string() == root.id))
    if busy:
        raise HTTPException(409, "Этот ролик уже пересобирается — дождитесь окончания")
    title = (root.prompt or root.model_title or "Ролик").strip().splitlines()[0][:200]
    job = Job(user_id=user.id, kind="reformat", title=f"Форматы: {title}",
              options={**data.model_dump(), "generation_id": root.id}, state={}, result={}, stage="В очереди")
    session.add(job)
    await session.commit()
    return job_view(job, [])


@router.get("/generations/{gen_id}/formats")
async def generation_formats(gen_id: str, user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    """Исходник и все его форматы: для карточки ролика и выбора формата при публикации."""
    root = await _family_root(session, user, gen_id)
    width = height = 0
    file = reformat.source_file(root) if root.category == "video" else None
    if file is not None:
        try:
            path = get_storage().path(file["key"])
            if path.is_file():
                info = await media_tools.probe(path)
                width, height = info.width, info.height
        except (ValueError, media_tools.MediaError):
            pass
    variants = await family_variants(session, user.id, root.id)
    active = (await session.scalars(select(Job).where(
        Job.user_id == user.id, Job.kind == "reformat",
        Job.options["generation_id"].as_string() == root.id).order_by(Job.created_at.desc()).limit(1))).first()
    return {
        "source": gen_view(root) | {"aspect": reformat.aspect_name(width, height), "width": width, "height": height},
        "variants": [gen_view(g) | {"aspect": (g.params or {}).get("aspect", "")} for g in variants],
        "job": job_view(active) if active else None,
        "formats": [{"id": k, "width": w, "height": h, "hint": hint} for k, (w, h, hint) in reformat.FORMATS.items()],
    }


@router.get("/jobs")
async def list_jobs(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                    kind: str | None = None, page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100)):
    query = select(Job).where(Job.user_id == user.id)
    if kind:
        query = query.where(Job.kind == kind)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await session.scalars(query.order_by(Job.created_at.desc()).offset((page - 1) * per_page)
                                  .limit(per_page))).all()
    clips = await _clips(session, [j.id for j in rows])
    return {"items": [job_view(j, clips.get(j.id, [])) for j in rows], "total": total, "page": page}


async def _own(session: AsyncSession, user: User, job_id: str) -> Job:
    j = await session.get(Job, job_id)
    if j is None or j.user_id != user.id:
        raise HTTPException(404, "Не найдено")
    return j


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    j = await _own(session, user, job_id)
    return job_view(j, (await _clips(session, [j.id])).get(j.id, []))


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    j = await _own(session, user, job_id)
    if j.status not in ("queued", "running"):
        raise HTTPException(409, "Задача уже завершена")
    j.cancel_requested = True
    if j.status == "queued":
        j.status, j.finished_at, j.error = "canceled", now(), "Отменено"
        jobs.cleanup(j)
    await session.commit()
    return job_view(j)


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Повтор с того же шага: уже оплаченные распознавание и выбор моментов не повторяются."""
    j = await _own(session, user, job_id)
    if j.status != "failed":
        raise HTTPException(409, "Повторить можно только задачу с ошибкой")
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые задачи не запускаются")
    j.status, j.error, j.attempts, j.finished_at, j.next_run_at, j.cancel_requested = (
        "queued", "", 0, None, None, False)
    j.stage = "В очереди"
    await session.commit()
    return job_view(j)


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                     with_videos: bool = False):
    j = await _own(session, user, job_id)
    if j.status == "running":
        raise HTTPException(409, "Задача выполняется — сначала отмените её")
    await jobs.delete_job(session, j, with_videos)
    return {"ok": True}
