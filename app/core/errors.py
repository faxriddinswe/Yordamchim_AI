"""Ilova xatolari. Xabarlarda sir, summa yoki xabar tanasi bo'lmasligi shart."""

from __future__ import annotations


class AppError(Exception):
    """Barcha ilova xatolarining asosi. `code` log va alert uchun barqaror identifikator."""

    code: str = "app_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class ConfigError(AppError):
    code = "config_error"


class DatabaseError(AppError):
    code = "database_error"


class MigrationError(DatabaseError):
    code = "migration_error"


class ValidationFailed(AppError):
    code = "validation_failed"


class ExternalServiceError(AppError):
    """Tashqi API xatosi (retry/alert siyosati chaqiruvchida)."""

    code = "external_service_error"
