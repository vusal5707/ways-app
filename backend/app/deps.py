from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session
from .models import User
from .security import SESSION_COOKIE, read_session


async def current_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    user_id = read_session(request.cookies.get(SESSION_COOKIE))
    user = await session.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Нужно войти")
    return user


async def owner(user: User = Depends(current_user)) -> User:
    if user.role != "owner":
        raise HTTPException(403, "Только для владельца")
    return user
