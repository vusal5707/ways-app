"""Пароли, сессии и шифрование ключей сервисов."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl

from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

from .config import settings

SESSION_COOKIE = "ways_session"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, salt_b64, digest_b64 = stored.split("$")
        if kind != "scrypt":
            return False
        salt, digest = base64.b64decode(salt_b64), base64.b64decode(digest_b64)
    except ValueError:
        return False
    test = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=len(digest))
    return hmac.compare_digest(test, digest)


def _signer() -> TimestampSigner:
    return TimestampSigner(settings.secret_key, salt="ways-session")


def make_session(user_id: int) -> str:
    return _signer().sign(str(user_id)).decode()


def read_session(token: str | None) -> int | None:
    if not token:
        return None
    try:
        value = _signer().unsign(token, max_age=settings.session_days * 86400)
        return int(value)
    except (BadSignature, SignatureExpired, ValueError):
        return None


def _fernet() -> Fernet:
    key = hashlib.sha256(("ways-keys:" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str | None:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return None


def mask(value: str) -> str:
    value = value.strip()
    if len(value) <= 8:
        return "••••"
    return value[:4] + "••••" + value[-4:]


def telegram_user_id(init_data: str, bot_token: str, max_age: int = 86400) -> str | None:
    """Кто открыл мини-приложение. Telegram подписывает данные токеном бота; чужую подпись не принимаем."""
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    given = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    good = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not given.isascii() or not hmac.compare_digest(good, given):  # не-ASCII compare_digest не принимает
        return None
    try:
        if time.time() - int(fields["auth_date"]) > max_age:
            return None
        return str(int(json.loads(fields["user"])["id"]))
    except (KeyError, ValueError, TypeError):
        return None
