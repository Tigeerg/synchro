from __future__ import annotations


class ServiceError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AuthenticationError(ServiceError):
    status_code = 401
    code = "authentication_error"


class ForbiddenError(ServiceError):
    status_code = 403
    code = "forbidden"


class NotFoundError(ServiceError):
    status_code = 404
    code = "not_found"


class ValidationError(ServiceError):
    status_code = 422
    code = "validation_error"


class ConflictError(ServiceError):
    status_code = 409
    code = "conflict"


class PayloadTooLargeError(ServiceError):
    status_code = 413
    code = "payload_too_large"


class SecretsUnavailableError(ServiceError):
    status_code = 503
    code = "secrets_not_configured"


class RateLimitError(ServiceError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, retry_after: int, message: str = "too many requests") -> None:
        super().__init__(message)
        self.retry_after = retry_after


class QuotaExceededError(ServiceError):
    """Step 2.10: a user's monthly spend limit (tokens or RUB) is exhausted."""

    status_code = 429
    code = "quota_exceeded"

    def __init__(self, kind: str, used: float, limit: float) -> None:
        if kind == "tokens":
            spent = f"{int(used)} of {int(limit)} tokens"
        else:
            spent = f"{used:.2f} RUB of {limit:.2f} RUB"
        message = f"monthly quota exceeded: {spent} used"
        super().__init__(message)
        self.kind = kind
        self.used = used
        self.limit = limit
