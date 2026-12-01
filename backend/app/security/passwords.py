import re

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.errors import AppError

_ph = PasswordHasher()


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def validate_password_strength(pw: str) -> None:
    problems = []
    if len(pw) < 10:
        problems.append("at least 10 characters")
    if not re.search(r"[a-z]", pw) or not re.search(r"[A-Z]", pw):
        problems.append("upper and lower case letters")
    if not re.search(r"\d", pw):
        problems.append("a digit")
    if problems:
        raise AppError("Password needs " + ", ".join(problems), code="weak_password", status_code=422)
