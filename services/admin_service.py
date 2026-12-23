"""Administrator management and authorization."""
from __future__ import annotations

from core.constants import Role
from core.exceptions import PermissionDenied, ValidationError
from core.logging import get_logger
from database.models import Admin
from database.repositories.repos import ActivityRepo, AdminRepo
from database.session import Database

log = get_logger("security")


class AdminService:
    def __init__(self, db: Database, initial_owners: list[int]) -> None:
        self.db = db
        self.initial_owners = set(initial_owners)

    async def bootstrap(self) -> None:
        """Ensure configured owners exist and are active owners."""
        async with self.db.session() as s:
            repo = AdminRepo(s)
            for telegram_id in self.initial_owners:
                admin = await repo.by_telegram_id(telegram_id)
                if admin:
                    admin.role, admin.is_active = Role.OWNER, True
                else:
                    await repo.add(Admin(telegram_id=telegram_id, role=Role.OWNER, name="owner"))

    async def authenticate(self, telegram_id: int) -> Admin | None:
        async with self.db.session() as s:
            admin = await AdminRepo(s).by_telegram_id(telegram_id)
        return admin if admin and admin.is_active else None

    async def require(self, telegram_id: int, owner: bool = False) -> Admin:
        admin = await self.authenticate(telegram_id)
        if admin is None or (owner and not admin.is_owner):
            log.warning("denied telegram_id=%s owner_required=%s", telegram_id, owner)
            raise PermissionDenied()
        return admin

    async def list(self) -> list[Admin]:
        async with self.db.session() as s:
            return await AdminRepo(s).all(AdminRepo.model.is_active)

    async def add(self, actor_id: int, telegram_id: int, role: Role = Role.ADMIN,
                  name: str = "") -> Admin:
        await self.require(actor_id, owner=True)
        if telegram_id <= 0:
            raise ValidationError("شناسه‌ی عددی تلگرام نامعتبر است.")
        async with self.db.session() as s:
            repo = AdminRepo(s)
            admin = await repo.by_telegram_id(telegram_id)
            if admin and admin.is_active:
                raise ValidationError("این کاربر از قبل مدیر است.")
            if admin:
                admin.is_active, admin.role = True, role
            else:
                admin = await repo.add(Admin(telegram_id=telegram_id, role=role,
                                             name=name[:128], added_by=actor_id))
            await ActivityRepo(s).record(actor_id, "admin.add", f"{telegram_id} {role}")
        log.info("admin added %s by %s", telegram_id, actor_id)
        return admin

    async def set_role(self, actor_id: int, telegram_id: int, role: Role) -> None:
        await self._change(actor_id, telegram_id, "admin.role", role=role)

    async def remove(self, actor_id: int, telegram_id: int) -> None:
        await self._change(actor_id, telegram_id, "admin.remove", active=False)

    async def _change(self, actor_id: int, telegram_id: int, action: str,
                      role: Role | None = None, active: bool | None = None) -> None:
        await self.require(actor_id, owner=True)
        if telegram_id in self.initial_owners:
            raise ValidationError("مالک تعریف‌شده در تنظیمات قابل تغییر یا حذف نیست.")
        if telegram_id == actor_id:
            raise ValidationError("نمی‌توانید نقش یا دسترسی خودتان را تغییر دهید.")
        async with self.db.session() as s:
            admin = await AdminRepo(s).by_telegram_id(telegram_id)
            if admin is None:
                raise ValidationError("مدیر پیدا نشد.")
            if role is not None:
                admin.role = role
            if active is not None:
                admin.is_active = active
            await ActivityRepo(s).record(actor_id, action, f"{telegram_id} {role or ''}")
        log.info("%s target=%s by=%s", action, telegram_id, actor_id)
