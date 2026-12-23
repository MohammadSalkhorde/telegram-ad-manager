"""Domain exceptions. Messages are Persian and safe to show to users."""


class AppError(Exception):
    """Base error whose message may be shown to an administrator."""


class PermissionDenied(AppError):
    def __init__(self, message: str = "شما اجازه‌ی انجام این کار را ندارید.") -> None:
        super().__init__(message)


class NotFound(AppError):
    def __init__(self, message: str = "مورد درخواستی پیدا نشد.") -> None:
        super().__init__(message)


class ValidationError(AppError):
    pass


class DuplicateCampaign(AppError):
    def __init__(self) -> None:
        super().__init__("برای این تبلیغ هم‌اکنون یک کمپین فعال وجود دارد.")


class AIUnavailable(AppError):
    pass


class AIOutputRejected(AppError):
    pass
