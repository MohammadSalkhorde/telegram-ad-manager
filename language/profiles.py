"""Language profile management and the default profiles."""
from __future__ import annotations

import re

from core.exceptions import NotFound, ValidationError
from database.models import LanguageProfile
from database.repositories.base import Repository
from database.repositories.repos import ActivityRepo
from database.session import Database

BASTAKI = "bastaki"
EDITABLE = ("name", "language", "dialect", "region", "writing_style", "tone", "formality",
            "ad_style", "description", "instructions", "enabled", "uses_ai")

DEFAULTS = [
    dict(code="fa_formal", name="فارسی رسمی", language="Persian", tone="محترمانه و دقیق",
         formality="رسمی", writing_style="نوشتاری معیار"),
    dict(code="fa_casual", name="فارسی محاوره‌ای", language="Persian", tone="صمیمی",
         formality="غیررسمی", writing_style="محاوره‌ای"),
    dict(code="achomi", name="اچمی (عمومی)", language="Achomi", dialect="general",
         tone="طبیعی", formality="غیررسمی"),
    dict(code="achomi_bastaki", name="اچمی بستکی", language="Achomi", dialect=BASTAKI,
         region="Bastak and surrounding areas",
         tone="Natural, conversational, friendly, local", formality="informal",
         writing_style="conversational", ad_style="friendly local advertising",
         instructions="Use only the Bastaki dialect. Never mix other regional dialects."),
    dict(code="mixed", name="ترکیب فارسی و اچمی", language="Persian+Achomi", dialect=BASTAKI,
         tone="صمیمی", formality="غیررسمی",
         instructions="Write mainly Persian and use approved Bastaki expressions naturally."),
    dict(code="original", name="متن اصلی (بدون هوش مصنوعی)", language="original", uses_ai=False),
]


class ProfileRepo(Repository[LanguageProfile]):
    model = LanguageProfile


class ProfileService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def seed(self) -> None:
        async with self.db.session() as s:
            repo = ProfileRepo(s)
            for data in DEFAULTS:
                if not await repo.one(LanguageProfile.code == data["code"]):
                    await repo.add(LanguageProfile(**data))

    async def list(self, enabled_only: bool = False) -> list[LanguageProfile]:
        where = [LanguageProfile.enabled] if enabled_only else []
        async with self.db.session() as s:
            return await ProfileRepo(s).all(*where)

    async def get(self, profile_id: int) -> LanguageProfile:
        async with self.db.session() as s:
            return await ProfileRepo(s).require(profile_id)

    async def by_code(self, code: str) -> LanguageProfile:
        async with self.db.session() as s:
            profile = await ProfileRepo(s).one(LanguageProfile.code == code)
        if profile is None:
            raise NotFound("پروفایل زبانی پیدا نشد.")
        return profile

    async def create(self, actor_id: int, code: str, name: str, language: str,
                     dialect: str = "") -> int:
        if not re.fullmatch(r"[a-z0-9_]{2,40}", code) or not name.strip() or not language.strip():
            raise ValidationError("کد باید حروف کوچک لاتین/عدد/_ باشد و نام و زبان خالی نباشند.")
        async with self.db.session() as s:
            repo = ProfileRepo(s)
            if await repo.one(LanguageProfile.code == code):
                raise ValidationError("این کد قبلاً استفاده شده است.")
            profile = await repo.add(LanguageProfile(
                code=code, name=name.strip(), language=language.strip(),
                dialect=dialect.strip()))
            await ActivityRepo(s).record(actor_id, "profile.create", code)
        return profile.id

    async def update(self, actor_id: int, profile_id: int, field: str, value) -> None:
        if field not in EDITABLE:
            raise ValidationError("این فیلد قابل ویرایش نیست.")
        async with self.db.session() as s:
            profile = await ProfileRepo(s).require(profile_id)
            setattr(profile, field, value)
            profile.version += 1
            await ActivityRepo(s).record(actor_id, "profile.update", f"{profile.code}.{field}")
