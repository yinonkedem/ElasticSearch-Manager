"""Encryption of stored secrets (cluster credentials) with the master key(s) in ESM_MASTER_KEYS.

The first key encrypts; every listed key can decrypt, so a new key can be put first and
`esm rotate-key` re-encrypts everything with it before the old key is removed.
"""

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from esm.i18n import t


class MasterKeyMissing(RuntimeError):
    pass


class SecretBox:
    def __init__(self, keys: list[str]) -> None:
        if not keys:
            raise MasterKeyMissing(t("ESM_MASTER_KEYS is not set, so credentials cannot be stored or read."))
        self._fernet = MultiFernet([Fernet(key.encode()) for key in keys])

    @classmethod
    def from_setting(cls, value: str | None) -> "SecretBox":
        return cls([key.strip() for key in (value or "").split(",") if key.strip()])

    def encrypt(self, data: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(data).encode()).decode()

    def decrypt(self, token: str) -> dict[str, Any]:
        try:
            value: dict[str, Any] = json.loads(self._fernet.decrypt(token.encode()))
        except InvalidToken as exc:
            raise MasterKeyMissing(
                t("Stored credentials cannot be decrypted with the current ESM_MASTER_KEYS.")
            ) from exc
        return value

    def rotate(self, token: str) -> str:
        return self._fernet.rotate(token.encode()).decode()


def generate_key() -> str:
    return Fernet.generate_key().decode()
