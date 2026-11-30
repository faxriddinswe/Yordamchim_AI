"""Gmail xatolari. Xabarlarda token, xat mazmuni yoki sir BO'LMASLIGI shart."""

from __future__ import annotations

from app.core.errors import AppError, ExternalServiceError


class GmailError(AppError):
    code = "gmail_error"


class ScopeNotAllowed(GmailError):
    """`gmail.readonly` dan boshqa scope so'raldi yoki berildi (kod darajasida rad etiladi)."""

    code = "gmail_scope_not_allowed"


class ReauthRequired(GmailError):
    """`invalid_grant` / token bekor qilingan: egasi qayta ulashi kerak."""

    code = "gmail_reauth_required"


class NotConnected(GmailError):
    code = "gmail_not_connected"


class OAuthFlowError(GmailError):
    """Ulash oqimi xatosi (noto'g'ri state/kod, muddati o'tgan, Google rad etdi)."""

    code = "gmail_oauth_flow"


class HistoryExpired(GmailError):
    """history.list 404: startHistoryId eskirgan -> to'liq sinx kerak."""

    code = "gmail_history_expired"


class GmailTransientError(ExternalServiceError):
    """Qayta urinishga loyiq (429/5xx/timeout) lekin urinishlar tugadi."""

    code = "gmail_transient"


class GmailApiError(ExternalServiceError):
    code = "gmail_api_error"
