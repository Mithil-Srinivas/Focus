"""Structured application and upstream integration error hierarchy."""

from typing import Any


class AppError(Exception):
    """Base error mapped deterministically to an API error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "retryable": self.retryable,
                "details": self.details,
            }
        }


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Authentication required.") -> None:
        super().__init__("unauthorized", message, status_code=401)


class ForbiddenError(AppError):
    def __init__(self, message: str = "Access denied.") -> None:
        super().__init__("forbidden", message, status_code=403)


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__("not_found", message, status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("conflict", message, status_code=409, details=details)


class ValidationAppError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("validation_error", message, status_code=422, details=details)


class IntegrationNotConfiguredError(AppError):
    def __init__(self, source: str) -> None:
        super().__init__(
            "integration_not_configured",
            f"Integration '{source}' is not configured.",
            status_code=503,
            details={"source": source},
        )


class UpstreamError(AppError):
    """Error raised when communicating with an external task platform."""


class UpstreamAuthError(UpstreamError):
    def __init__(self, source: str, message: str | None = None) -> None:
        super().__init__(
            "upstream_auth_failed",
            message or f"Authentication failed with '{source}'. Check API credentials.",
            status_code=502,
            retryable=False,
            details={"source": source},
        )


class UpstreamRateLimitError(UpstreamError):
    def __init__(self, source: str, retry_after_seconds: float | None = None) -> None:
        details: dict[str, Any] = {"source": source}
        if retry_after_seconds is not None:
            details["retry_after_seconds"] = retry_after_seconds
        super().__init__(
            "rate_limited",
            f"Rate limit exceeded by '{source}'. Please retry shortly.",
            status_code=429,
            retryable=True,
            details=details,
        )


class UpstreamUnavailableError(UpstreamError):
    def __init__(self, source: str, message: str | None = None) -> None:
        super().__init__(
            "upstream_unavailable",
            message or f"'{source}' is temporarily unavailable.",
            status_code=503,
            retryable=True,
            details={"source": source},
        )


class UpstreamNotFoundError(UpstreamError):
    def __init__(self, source: str, message: str | None = None) -> None:
        super().__init__(
            "upstream_not_found",
            message or f"Resource was not found on '{source}'.",
            status_code=404,
            retryable=False,
            details={"source": source},
        )


class UpstreamBadResponseError(UpstreamError):
    def __init__(self, source: str, message: str | None = None) -> None:
        super().__init__(
            "upstream_error",
            message or f"Unexpected response from '{source}'.",
            status_code=502,
            retryable=False,
            details={"source": source},
        )
