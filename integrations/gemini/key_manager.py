"""Encrypted key storage, quota-group aware selection and failover."""
from __future__ import annotations

import asyncio
import random
import time
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from core.exceptions import AIUnavailable, NotFound, ValidationError
from core.logging import get_logger
from core.security import SecretBox, mask_secrets
from database.base import utcnow
from database.models import AIRequest, GeminiKey
from database.repositories.repos import ActivityRepo, KeyRepo
from database.session import Database
from integrations.gemini.client import ErrorKind, GenerativeClient, classify_error

log = get_logger("gemini")
RATE_LIMIT_COOLDOWN = 60
QUOTA_COOLDOWN = 3600
TRANSIENT_RETRIES = 3


class GeminiKeyManager:
    def __init__(self, db: Database, box: SecretBox, client: GenerativeClient,
                 sleep=asyncio.sleep) -> None:
        self.db, self.box, self.client, self.sleep = db, box, client, sleep

    # -- management ---------------------------------------------------------
    async def add(self, actor_id: int | None, name: str, api_key: str,
                  quota_group: str = "default", priority: int = 100) -> int:
        api_key, name = api_key.strip(), name.strip()[:64]
        if len(api_key) < 20 or any(c.isspace() for c in api_key) or not name:
            raise ValidationError("نام یا کلید API نامعتبر است.")
        fingerprint = self.box.fingerprint(api_key)
        async with self.db.session() as s:
            repo = KeyRepo(s)
            if await repo.one((GeminiKey.fingerprint == fingerprint) | (GeminiKey.name == name)):
                raise ValidationError("این کلید یا نام قبلاً ثبت شده است.")
            key = await repo.add(GeminiKey(
                name=name, encrypted_key=self.box.encrypt(api_key), fingerprint=fingerprint,
                quota_group=quota_group.strip()[:64] or "default", priority=priority))
            await ActivityRepo(s).record(actor_id, "gemini.key.add", name)
        return key.id

    async def replace(self, actor_id: int, key_id: int, api_key: str) -> None:
        api_key = api_key.strip()
        if len(api_key) < 20 or any(c.isspace() for c in api_key):
            raise ValidationError("کلید API نامعتبر است.")
        async with self.db.session() as s:
            key = await KeyRepo(s).require(key_id)
            key.encrypted_key = self.box.encrypt(api_key)
            key.fingerprint = self.box.fingerprint(api_key)
            key.health, key.cooldown_until, key.last_error = "unknown", None, None
            await ActivityRepo(s).record(actor_id, "gemini.key.replace", key.name)

    async def update(self, actor_id: int, key_id: int, *, is_active: bool | None = None,
                     quota_group: str | None = None, priority: int | None = None) -> None:
        async with self.db.session() as s:
            key = await KeyRepo(s).require(key_id)
            if is_active is not None:
                key.is_active = is_active
                if is_active:
                    key.health = "unknown"
            if quota_group:
                key.quota_group = quota_group.strip()[:64]
            if priority is not None:
                key.priority = priority
            await ActivityRepo(s).record(actor_id, "gemini.key.update", key.name)

    async def remove(self, actor_id: int, key_id: int) -> None:
        async with self.db.session() as s:
            key = await KeyRepo(s).get(key_id)
            if key is None:
                raise NotFound()
            await ActivityRepo(s).record(actor_id, "gemini.key.remove", key.name)
            await s.delete(key)

    async def list(self) -> list[GeminiKey]:
        async with self.db.session() as s:
            return await KeyRepo(s).all(order=GeminiKey.priority)

    async def import_env(self, raw: str) -> None:
        """Import 'KEY|group' entries from the environment once."""
        if not raw.strip():
            return
        if not self.box.available:
            log.warning("GEMINI_API_KEYS ignored: MASTER_KEY is not set")
            return
        for number, entry in enumerate(filter(None, map(str.strip, raw.split(","))), 1):
            key, _, group = entry.partition("|")
            async with self.db.session() as s:
                exists = await KeyRepo(s).one(
                    GeminiKey.fingerprint == self.box.fingerprint(key.strip()))
            if not exists:
                try:
                    await self.add(None, f"env-{number}-{self.box.fingerprint(key)[:4]}", key,
                                   group or "default", number * 10)
                except ValidationError as exc:
                    log.warning("could not import env key #%s: %s", number, exc)

    # -- selection and execution -------------------------------------------
    async def select_key(self, excluded: set[int] = frozenset()) -> GeminiKey | None:
        now = utcnow()
        async with self.db.session() as s:
            keys = list(await s.scalars(select(GeminiKey).order_by(
                GeminiKey.priority, GeminiKey.usage_count, GeminiKey.id)))
        cooling = {k.quota_group for k in keys if k.cooldown_until and k.cooldown_until > now}
        for key in keys:
            if (key.is_active and key.health != "invalid" and key.id not in excluded
                    and key.quota_group not in cooling):
                return key
        return None

    async def _record(self, operation: str, key: GeminiKey, started: float,
                      kind: ErrorKind | None, error: str | None, failover: bool,
                      retry_after: float | None) -> None:
        now = utcnow()
        async with self.db.session() as s:
            row = await s.get(GeminiKey, key.id)
            if row is not None:
                row.usage_count += 1
                row.last_used_at = now
                if kind is None:
                    row.health, row.last_error = "healthy", None
                else:
                    row.last_error = error
                    if kind in (ErrorKind.INVALID_KEY, ErrorKind.AUTH):
                        row.health = "invalid"
                    elif kind in (ErrorKind.RATE_LIMIT, ErrorKind.QUOTA):
                        default = (QUOTA_COOLDOWN if kind == ErrorKind.QUOTA
                                   else RATE_LIMIT_COOLDOWN)
                        until = now + timedelta(seconds=max(retry_after or default, 1))
                        row.health = "limited"
                        await s.execute(update(GeminiKey)
                                        .where(GeminiKey.quota_group == row.quota_group)
                                        .values(cooldown_until=until))
            s.add(AIRequest(operation_id=operation, key_id=row.id if row else None,
                            success=kind is None, error_type=kind, failover=failover,
                            duration_ms=int((time.monotonic() - started) * 1000)))

    async def execute(self, prompt: str, system: str, schema: dict) -> str:
        """Run one generation with bounded retries and safe key switching."""
        operation = uuid.uuid4().hex
        excluded: set[int] = set()
        failover = False
        while (key := await self.select_key(excluded)) is not None:
            try:
                secret = self.box.decrypt(key.encrypted_key)
            except ValidationError as exc:
                raise AIUnavailable(str(exc)) from exc
            for attempt in range(1, TRANSIENT_RETRIES + 1):
                started = time.monotonic()
                try:
                    result = await self.client.generate(secret, prompt, system, schema)
                except Exception as exc:  # classified below, never swallowed
                    info = classify_error(exc)
                    message = mask_secrets(f"{type(exc).__name__}: {exc}", (secret,))[:500]
                    await self._record(operation, key, started, info.kind, message, failover,
                                       info.retry_after)
                    log.warning("op=%s key=%s error=%s attempt=%s", operation, key.name,
                                info.kind, attempt)
                    if info.kind in (ErrorKind.RATE_LIMIT, ErrorKind.QUOTA,
                                     ErrorKind.INVALID_KEY, ErrorKind.AUTH):
                        break  # another key may work
                    if info.kind in (ErrorKind.NETWORK, ErrorKind.SERVER):
                        if attempt == TRANSIENT_RETRIES:
                            raise AIUnavailable(
                                "سرویس Gemini در دسترس نیست. بعداً دوباره تلاش کنید.") from exc
                        delay = info.retry_after or min(2 ** attempt, 20)
                        await self.sleep(min(delay, 30) + random.uniform(0, 1))
                        continue
                    raise AIUnavailable("درخواست توسط Gemini رد شد. جزئیات در لاگ ثبت شد.") from exc
                else:
                    await self._record(operation, key, started, None, None, failover, None)
                    return result
            excluded.add(key.id)
            failover = True
        raise AIUnavailable("هیچ کلید Gemini آماده‌ای وجود ندارد (غیرفعال، نامعتبر یا در انتظار سهمیه).")
