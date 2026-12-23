"""Typed errors. Messages carry only the endpoint template and status, never payloads or URLs."""


class PncpError(Exception):
    """Base class for every client failure."""


class PncpHttpError(PncpError):
    """Permanent HTTP status: retrying would not help."""

    def __init__(self, endpoint: str, status: int) -> None:
        super().__init__(f"PNCP returned status {status} for {endpoint}")
        self.endpoint = endpoint
        self.status = status


class PncpRetryExhaustedError(PncpError):
    """A transient failure persisted through every allowed attempt."""

    def __init__(self, endpoint: str, attempts: int, status: int | None) -> None:
        cause = f"status {status}" if status is not None else "connection failure"
        super().__init__(f"PNCP gave up on {endpoint} after {attempts} attempts ({cause})")
        self.endpoint = endpoint
        self.attempts = attempts
        self.status = status


class PncpResponseError(PncpError):
    """The response body does not follow the documented shape."""


class PncpPaginationError(PncpError):
    """A page is repeated or missing, so the result set cannot be trusted."""
