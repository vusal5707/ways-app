"""Фирменный стиль: логотип, цвета, субтитры и превью кадра."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import media_tools, style
from ..deps import current_user, get_session
from ..models import BrandStyle, User
from ..storage import get_storage

router = APIRouter(prefix="/api/style", tags=["style"])


def view(row: BrandStyle | None) -> dict:
    config = style.normalize(row.config if row else None)
    key = config["logo"]["key"]
    return {
        "id": row.id if row else None,
        "name": row.name if row else "Мой стиль",
        "config": config,
        "logo_url": get_storage().url(key) if key else None,
        "fonts": list(style.FONTS),
        "defaults": style.DEFAULT,
    }


async def ensure_row(session: AsyncSession, user: User) -> BrandStyle:
    row = await style.get_row(session, user.id)
    if row is None:
        row = BrandStyle(user_id=user.id, config=style.normalize(None))
        session.add(row)
        await session.flush()
    return row


@router.get("")
async def get_style(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return view(await style.get_row(session, user.id))


class StyleIn(BaseModel):
    config: dict = Field(default_factory=dict)


@router.put("")
async def save_style(data: StyleIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    row = await ensure_row(session, user)
    config = style.normalize(data.config)
    config["logo"]["key"] = style.normalize(row.config)["logo"]["key"]  # логотип меняется только загрузкой
    row.config = config
    await session.commit()
    return view(row)


@router.post("/logo")
async def upload_logo(file: UploadFile = File(...), user: User = Depends(current_user),
                      session: AsyncSession = Depends(get_session)):
    ext = style.LOGO_TYPES.get(file.content_type or "")
    if ext is None:
        raise HTTPException(400, "Нужна картинка PNG, JPG или WebP (лучше PNG с прозрачным фоном)")
    data = await file.read(style.LOGO_LIMIT + 1)
    if len(data) > style.LOGO_LIMIT:
        raise HTTPException(400, "Логотип больше 5 МБ")
    storage = get_storage()
    key = storage.save_bytes(storage.new_key(f"styles/{user.id}", "logo" + ext), data)
    try:
        await media_tools.probe(storage.path(key))
    except media_tools.MediaError as exc:
        storage.delete(key)
        raise HTTPException(400, "Не получилось открыть картинку") from exc
    row = await ensure_row(session, user)
    config = style.normalize(row.config)
    if config["logo"]["key"]:
        storage.delete(config["logo"]["key"])
    config["logo"]["key"] = key
    row.config = config
    await session.commit()
    return view(row)


@router.delete("/logo")
async def delete_logo(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    row = await style.get_row(session, user.id)
    if row is None:
        return view(None)
    config = style.normalize(row.config)
    if config["logo"]["key"]:
        get_storage().delete(config["logo"]["key"])
    config["logo"]["key"] = ""
    row.config = config
    await session.commit()
    return view(row)


@router.post("/preview")
async def preview(data: StyleIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Кадр как в настоящем ролике (ffmpeg + libass) по ещё не сохранённым настройкам."""
    row = await style.get_row(session, user.id)
    config = style.normalize(data.config)
    config["logo"]["key"] = style.normalize(row.config if row else None)["logo"]["key"]
    with tempfile.TemporaryDirectory(prefix="ways-preview-") as tmp:
        out = Path(tmp) / "preview.jpg"
        try:
            await style.render_preview(session, user.id, config, out, Path(tmp))
        except media_tools.MediaError as exc:
            raise HTTPException(500, f"Не получилось собрать превью: {exc}") from exc
        return Response(out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
