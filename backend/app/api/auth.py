from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..deps import current_user
from ..models import User
from ..security import SESSION_COOKIE, hash_password, make_session, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_failures: dict[str, list[float]] = defaultdict(list)
WINDOW, MAX_FAILS = 900, 10


def user_view(user: User) -> dict:
    prefs = {"theme": "dark", "ai_label": True} | (user.prefs or {})
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "prefs": prefs}


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
async def login(data: LoginIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    ip = request.client.host if request.client else "?"
    recent = [t for t in _failures[ip] if time.time() - t < WINDOW]
    _failures[ip] = recent
    if len(recent) >= MAX_FAILS:
        raise HTTPException(429, "Слишком много попыток, подождите 15 минут")
    user = await session.scalar(select(User).where(User.email == data.email.strip().lower()))
    if user is None or not verify_password(data.password, user.password_hash):
        _failures[ip].append(time.time())
        raise HTTPException(401, "Неверная почта или пароль")
    response.set_cookie(SESSION_COOKIE, make_session(user.id), max_age=settings.session_days * 86400,
                        httponly=True, samesite="lax", secure=settings.cookie_secure)
    return user_view(user)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return user_view(user)


class PrefsIn(BaseModel):
    theme: str | None = Field(default=None, pattern="^(dark|light)$")
    ai_label: bool | None = None
    name: str | None = Field(default=None, max_length=100)


@router.patch("/me")
async def update_me(data: PrefsIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    prefs = dict(user.prefs or {})
    if data.theme is not None:
        prefs["theme"] = data.theme
    if data.ai_label is not None:
        prefs["ai_label"] = data.ai_label
    user.prefs = prefs
    if data.name is not None:
        user.name = data.name
    await session.commit()
    return user_view(user)


class PasswordIn(BaseModel):
    current: str
    new: str = Field(min_length=8, max_length=200)


@router.post("/password")
async def change_password(data: PasswordIn, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    if not verify_password(data.current, user.password_hash):
        raise HTTPException(400, "Текущий пароль неверный")
    user.password_hash = hash_password(data.new)
    await session.commit()
    return {"ok": True}
