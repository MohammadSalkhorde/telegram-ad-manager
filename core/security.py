"""Encryption of stored secrets and secret masking."""
from __future__ import annotations

import hashlib
import re

from cryptography.fernet import Fernet, InvalidToken

from core.exceptions import ValidationError

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"AQ\.[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\d{6,12}:[A-Za-z0-9_\-]{30,}"),
]


def mask_secrets(text: str, extra: tuple[str, ...] = ()) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("***", text)
    for secret in extra:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "***")
    return text


class SecretBox:
    """Fernet encryption with a master key that only lives in the environment."""

    def __init__(self, master_key: str) -> None:
        self._fernet: Fernet | None = None
        if master_key:
            try:
                self._fernet = Fernet(master_key.encode())
            except ValueError as exc:
                raise ValidationError("MASTER_KEY نامعتبر است.") from exc

    @property
    def available(self) -> bool:
        return self._fernet is not None

    def encrypt(self, value: str) -> str:
        if self._fernet is None:
            raise ValidationError("MASTER_KEY تنظیم نشده است؛ ذخیره‌ی کلید ممکن نیست.")
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str:
        if self._fernet is None:
            raise ValidationError("MASTER_KEY تنظیم نشده است.")
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise ValidationError("رمزگشایی ناموفق بود؛ MASTER_KEY تغییر کرده است.") from exc

    @staticmethod
    def fingerprint(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()
