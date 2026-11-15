from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()
# Verifying against a real hash when the user does not exist keeps login timing uniform.
_TIMING_HASH = _hasher.hash("esm-timing-equalizer")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        matched = _hasher.verify(password_hash or _TIMING_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return matched and password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problem(password: str, min_length: int) -> str | None:
    """Why a new local password is unacceptable, or None if it is fine."""
    if len(password) < min_length:
        return f"Password must be at least {min_length} characters."
    if password.strip() != password:
        return "Password must not start or end with spaces."
    return None
