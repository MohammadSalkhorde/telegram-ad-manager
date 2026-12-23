from aiogram.filters import BaseFilter

from core.exceptions import PermissionDenied


class OwnerOnly(BaseFilter):
    """Router level guard: non-owners get a clear refusal through the error handler."""

    async def __call__(self, event, admin) -> bool:
        if not admin.is_owner:
            raise PermissionDenied()
        return True
