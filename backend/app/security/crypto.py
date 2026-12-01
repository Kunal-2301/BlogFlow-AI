from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _f() -> Fernet:
    return Fernet(get_settings().encryption_key.encode())


def encrypt_secret(value: str) -> str:
    return _f().encrypt(value.encode()).decode()


def decrypt_secret(token: str) -> str | None:
    try:
        return _f().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    return "••••" + value[-4:] if len(value) > 8 else "••••"
