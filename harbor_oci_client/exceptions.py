"""Typed exception hierarchy for Harbor API interactions."""


class HarborError(Exception):
    """Base exception for all Harbor-related errors."""

    def __init__(self, detail: str, status_code: int | None = None):
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)


class HarborConnectionError(HarborError):
    """Harbor registry is unreachable (network/DNS/timeout)."""

    def __init__(self, detail: str):
        super().__init__(detail, status_code=None)


class HarborAuthError(HarborError):
    """Authentication or authorization failure (401/403)."""

    def __init__(self, detail: str, status_code: int = 401):
        super().__init__(detail, status_code=status_code)


class ArtifactNotFoundError(HarborError):
    """Referenced artifact does not exist in Harbor (404)."""

    def __init__(self, harbor_ref: str):
        self.harbor_ref = harbor_ref
        super().__init__(f"Artifact not found: {harbor_ref}", status_code=404)


class HarborAPIError(HarborError):
    """Unexpected status code from Harbor API."""

    def __init__(self, detail: str, status_code: int):
        super().__init__(detail, status_code=status_code)
