"""Создание роликов: каталог моделей, загрузка референсов, запуск, библиотека, пресеты, помощник промптов."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import budget, llm
from ..db import get_session
from ..deps import current_user
from ..models import CatalogModel, Generation, Preset, Publication, User, now
from ..storage import get_storage
from ..store import get_key, stopped

router = APIRouter(prefix="/api", tags=["studio"])

UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "video/mp4", "video/quicktime", "video/webm",
                "audio/mpeg", "audio/wav", "audio/x-wav"}
UPLOAD_LIMIT = 200 * 1024 * 1024


def model_view(m: CatalogModel, full: bool = False) -> dict:
    data = {"endpoint_id": m.endpoint_id, "family": m.family, "family_name": m.family_name, "title": m.title,
            "category": m.category, "description": m.description, "enabled": m.enabled,
            "price_per_second": float(m.price_per_second) if m.price_per_second is not None else None,
            "price_per_run": float(m.price_per_run) if m.price_per_run is not None else None,
            "docs_url": m.docs_url}
    if full:
        data |= {"input_schema": m.input_schema, "usage_notes": m.usage_notes}
    return data


def gen_view(g: Generation) -> dict:
    storage = get_storage()
    return {
        "id": g.id, "endpoint_id": g.endpoint_id, "model_title": g.model_title, "category": g.category,
        "prompt": g.prompt, "params": g.params, "status": g.status, "error": g.error,
        "estimated_cost": float(g.estimated_cost or 0), "cost": float(g.cost or 0),
        "files": [{"key": f["key"], "kind": f.get("kind", "video"), "url": storage.url(f["key"])} for f in g.files or []],
        "ai_label": g.ai_label, "favorite": g.favorite, "preset_name": g.preset_name,
        "created_at": g.created_at.isoformat() if g.created_at else None,
        "finished_at": g.finished_at.isoformat() if g.finished_at else None,
    }


@router.get("/models")
async def list_models(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(CatalogModel).where(CatalogModel.enabled.is_(True))
                                  .order_by(CatalogModel.category, CatalogModel.family_name, CatalogModel.title))).all()
    return [model_view(m) for m in rows]


@router.get("/models/{endpoint_id:path}")
async def get_model(endpoint_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    m = await session.get(CatalogModel, endpoint_id)
    if m is None:
        raise HTTPException(404, "Модель не найдена")
    return model_view(m, full=True)


@router.post("/uploads")
async def upload(file: UploadFile = File(...), user: User = Depends(current_user)):
    if file.content_type not in UPLOAD_TYPES:
        raise HTTPException(400, "Этот тип файла не поддерживается")
    data = await file.read(UPLOAD_LIMIT + 1)
    if len(data) > UPLOAD_LIMIT:
        raise HTTPException(400, "Файл больше 200 МБ")
    storage = get_storage()
    key = storage.save_bytes(storage.new_key(f"uploads/{user.id}", file.filename or "file"), data)
    # Higgsfield скачивает референсы по публичной ссылке
    return {"key": key, "url": storage.url(key), "public_url": storage.public_url(key)}


class EstimateIn(BaseModel):
    endpoint_id: str
    params: dict = Field(default_factory=dict)


@router.post("/estimate")
async def estimate(data: EstimateIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    m = await session.get(CatalogModel, data.endpoint_id)
    if m is None:
        raise HTTPException(404, "Модель не найдена")
    cost = budget.estimate(m, data.params)
    return {"cost": float(cost), "price_known": m.price_per_second is not None or m.price_per_run is not None,
            "budget_error": await budget.check(session, cost)}


class GenerateIn(BaseModel):
    endpoint_id: str
    params: dict = Field(default_factory=dict)
    ai_label: bool | None = None
    variants: int = Field(default=1, ge=1, le=4)
    preset_name: str = ""


def clean_params(schema: dict, params: dict) -> dict:
    """Только параметры из схемы модели, без пустых значений."""
    allowed = set((schema or {}).get("properties", {}))
    out = {}
    for name, value in params.items():
        if allowed and name not in allowed:
            continue
        if value is None or value == "" or value == []:
            continue
        out[name] = value
    return out


@router.post("/generations")
async def create_generation(data: GenerateIn, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — новые генерации не запускаются")
    m = await session.get(CatalogModel, data.endpoint_id)
    if m is None or not m.enabled:
        raise HTTPException(404, "Модель не найдена или выключена")
    if not await get_key(session, "higgsfield"):
        raise HTTPException(400, "Нет ключа Higgsfield — добавьте его в админке, раздел «Ключи»")
    params = clean_params(m.input_schema, data.params)
    required = (m.input_schema or {}).get("required") or []
    missing = [r for r in required if r not in params]
    if missing:
        raise HTTPException(400, "Не заполнено: " + ", ".join(missing))
    cost = budget.estimate(m, params)
    error = await budget.check(session, cost * data.variants)
    if error:
        raise HTTPException(402, error)
    ai_label = data.ai_label if data.ai_label is not None else (user.prefs or {}).get("ai_label", True)
    created = []
    for _ in range(data.variants):
        g = Generation(user_id=user.id, endpoint_id=m.endpoint_id, model_title=m.title, category=m.category,
                       prompt=str(params.get("prompt", ""))[:5000], params=params, estimated_cost=cost,
                       ai_label=bool(ai_label), preset_name=data.preset_name[:100])
        session.add(g)
        created.append(g)
    await session.commit()
    return [gen_view(g) for g in created]


@router.get("/generations")
async def list_generations(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                           status: str | None = None, category: str | None = None, favorite: bool | None = None,
                           q: str | None = None, page: int = Query(1, ge=1), per_page: int = Query(30, ge=1, le=100)):
    # сцены, из которых задачи собирают ролики, в библиотеке не показываем — только готовые ролики
    query = select(Generation).where(Generation.user_id == user.id,
                                     or_(Generation.job_id.is_(None), Generation.endpoint_id.startswith("ways/")))
    if status == "active":
        query = query.where(Generation.status.in_(budget.PENDING))
    elif status == "failed":
        query = query.where(Generation.status.in_(("failed", "nsfw", "canceled")))
    elif status:
        query = query.where(Generation.status == status)
    if category:
        query = query.where(Generation.category == category)
    if favorite is not None:
        query = query.where(Generation.favorite.is_(favorite))
    if q:
        like = f"%{q.strip()[:100]}%"
        query = query.where(or_(Generation.prompt.ilike(like), Generation.model_title.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await session.scalars(query.order_by(Generation.created_at.desc())
                                  .offset((page - 1) * per_page).limit(per_page))).all()
    return {"items": [gen_view(g) for g in rows], "total": total, "page": page, "per_page": per_page}


async def _own(session: AsyncSession, user: User, gen_id: str) -> Generation:
    g = await session.get(Generation, gen_id)
    if g is None or g.user_id != user.id:
        raise HTTPException(404, "Не найдено")
    return g


@router.get("/generations/{gen_id}")
async def get_generation(gen_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return gen_view(await _own(session, user, gen_id))


class GenPatch(BaseModel):
    favorite: bool | None = None
    ai_label: bool | None = None


@router.patch("/generations/{gen_id}")
async def patch_generation(gen_id: str, data: GenPatch, user: User = Depends(current_user),
                           session: AsyncSession = Depends(get_session)):
    g = await _own(session, user, gen_id)
    if data.favorite is not None:
        g.favorite = data.favorite
    if data.ai_label is not None:
        g.ai_label = data.ai_label
    await session.commit()
    return gen_view(g)


@router.delete("/generations/{gen_id}")
async def delete_generation(gen_id: str, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    g = await _own(session, user, gen_id)
    if g.status in budget.PENDING:
        raise HTTPException(409, "Генерация ещё идёт — сначала отмените её")
    busy = await session.scalar(select(func.count()).select_from(Publication).where(
        Publication.generation_id == g.id, Publication.status.in_(("scheduled", "publishing"))))
    if busy:
        raise HTTPException(409, "Ролик стоит в расписании публикаций — сначала снимите его")
    storage = get_storage()
    for f in g.files or []:
        storage.delete(f["key"])
    await session.delete(g)
    await session.commit()
    return {"ok": True}


@router.post("/generations/{gen_id}/cancel")
async def cancel_generation(gen_id: str, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    g = await _own(session, user, gen_id)
    if g.status == "queued" and not g.request_id:
        g.status, g.finished_at, g.error = "canceled", now(), "Отменено"
        await session.commit()
        return gen_view(g)
    if g.status != "submitted" or not g.request_id:
        raise HTTPException(409, "Эту генерацию уже нельзя отменить")
    from .. import higgsfield
    key = await get_key(session, "higgsfield")
    if not key or not await higgsfield.cancel(key, g.request_id):
        raise HTTPException(409, "Higgsfield уже начал генерацию — отменить нельзя")
    g.status, g.finished_at, g.error = "canceled", now(), "Отменено"
    await session.commit()
    return gen_view(g)


@router.post("/generations/{gen_id}/retry")
async def retry_generation(gen_id: str, user: User = Depends(current_user),
                           session: AsyncSession = Depends(get_session)):
    g = await _own(session, user, gen_id)
    return (await create_generation(GenerateIn(endpoint_id=g.endpoint_id, params=g.params, ai_label=g.ai_label,
                                               preset_name=g.preset_name), user, session))[0]


# ------------------------------------------------------------------ пресеты

class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    endpoint_id: str
    params: dict = Field(default_factory=dict)


def preset_view(p: Preset) -> dict:
    return {"id": p.id, "name": p.name, "endpoint_id": p.endpoint_id, "params": p.params}


@router.get("/presets")
async def list_presets(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(Preset).where(Preset.user_id == user.id).order_by(Preset.name))).all()
    return [preset_view(p) for p in rows]


@router.post("/presets")
async def create_preset(data: PresetIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    p = Preset(user_id=user.id, name=data.name.strip(), endpoint_id=data.endpoint_id,
               params={k: v for k, v in data.params.items() if k != "prompt"})
    session.add(p)
    await session.commit()
    return preset_view(p)


@router.delete("/presets/{preset_id}")
async def delete_preset(preset_id: int, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    p = await session.get(Preset, preset_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Не найдено")
    await session.delete(p)
    await session.commit()
    return {"ok": True}


# ------------------------------------------------------------------ помощник промптов

class ImproveIn(BaseModel):
    idea: str = Field(min_length=2, max_length=4000)
    endpoint_id: str | None = None


@router.post("/ai/improve-prompt")
async def improve_prompt(data: ImproveIn, user: User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)):
    m = await session.get(CatalogModel, data.endpoint_id) if data.endpoint_id else None
    try:
        result = await llm.improve_prompt(session, data.idea, m.title if m else "любая", m.usage_notes if m else [],
                                          user_id=user.id)
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"prompt": result.text, "provider": result.provider, "model": result.model,
            "used_fallback": result.used_fallback}

