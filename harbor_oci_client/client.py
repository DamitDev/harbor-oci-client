"""HarborClient — async Harbor REST API wrapper using httpx.

Uses two distinct Harbor APIs:
- OCI Distribution (/v2/) with scoped bearer tokens for artifact verification
- Harbor v2.0 REST API (/api/v2.0/) with basic auth for management operations
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from harbor_oci_client._ref import ParsedRef, parse_ref
from harbor_oci_client.exceptions import (
    ArtifactNotFoundError,
    HarborAPIError,
    HarborAuthError,
    HarborConnectionError,
)
from harbor_oci_client.media_types import OCI_MANIFEST

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_BACKOFF_BASE = 0.5
_TOKEN_SAFETY_MARGIN = 60


@dataclass
class ArtifactInfo:
    """Lightweight verification result from OCI Distribution HEAD."""

    digest: str
    content_length: int


@dataclass
class ArtifactDetail:
    """Rich artifact metadata from Harbor v2.0 API."""

    digest: str
    size: int
    media_type: str | None
    push_time: str | None
    tags: list[str] = field(default_factory=list)


class HarborClient:
    """Async client for Harbor OCI Distribution and v2.0 REST APIs.

    Handles token acquisition with per-repository caching (30 min TTL,
    60 s safety margin) and retries (3 attempts, exponential backoff on
    connection errors and 5xx).
    """

    def __init__(self, base_url: str, username: str, password: str):
        self._base_url = base_url.rstrip("/")
        self._username = username
        self._password = password
        self._basic_auth = httpx.BasicAuth(username, password)

        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0),
            follow_redirects=True,
        )

        self._token_cache: dict[tuple[str, tuple[str, ...]], tuple[str, float]] = {}

    async def close(self) -> None:
        await self._http.aclose()

    # -- public API ----------------------------------------------------------

    async def verify_artifact(self, harbor_ref: str) -> ArtifactInfo:
        """Confirm an artifact exists via OCI Distribution HEAD.

        Returns digest and content length. Raises ``ArtifactNotFoundError``
        if the artifact does not exist (404).
        """
        ref = parse_ref(harbor_ref)
        token = await self._get_token(ref.repository, ("pull",))

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": OCI_MANIFEST,
        }
        url = f"{self._base_url}/v2/{ref.repository}/manifests/{ref.reference}"

        response = await self._request_with_retry("HEAD", url, headers=headers, ref=ref)

        if response.status_code == 404:
            raise ArtifactNotFoundError(harbor_ref)
        if response.status_code == 401:
            raise HarborAuthError(f"Unauthorized for {harbor_ref}", status_code=401)
        if response.status_code != 200:
            raise HarborAPIError(
                f"Unexpected status {response.status_code} verifying {harbor_ref}",
                status_code=response.status_code,
            )

        digest = response.headers.get("Docker-Content-Digest", "")
        content_length = int(response.headers.get("Content-Length", 0))

        logger.debug(
            "Verified artifact %s: digest=%s size=%d",
            harbor_ref,
            digest,
            content_length,
        )
        return ArtifactInfo(digest=digest, content_length=content_length)

    async def delete_artifact(self, harbor_ref: str) -> None:
        """Delete an artifact via Harbor v2.0 API.

        Raises ``ArtifactNotFoundError`` if the artifact does not exist.
        """
        ref = parse_ref(harbor_ref)
        url = (
            f"{self._base_url}/api/v2.0/projects/{ref.project}"
            f"/repositories/{ref.repo_name}/artifacts/{ref.reference}"
        )

        response = await self._request_with_retry(
            "DELETE", url, auth=self._basic_auth, ref=ref
        )

        if response.status_code == 404:
            raise ArtifactNotFoundError(harbor_ref)
        if response.status_code in (401, 403):
            raise HarborAuthError(
                f"Auth failure deleting {harbor_ref}", status_code=response.status_code
            )
        if response.status_code not in (200, 202):
            raise HarborAPIError(
                f"Unexpected status {response.status_code} deleting {harbor_ref}",
                status_code=response.status_code,
            )

        logger.info("Deleted artifact %s", harbor_ref)

    async def get_artifact_info(self, harbor_ref: str) -> ArtifactDetail:
        """Retrieve artifact metadata via Harbor v2.0 API.

        Uses the list endpoint with a tag/digest filter because Harbor robot
        accounts typically lack individual artifact read permission while list
        is allowed.
        """
        ref = parse_ref(harbor_ref)
        url = (
            f"{self._base_url}/api/v2.0/projects/{ref.project}"
            f"/repositories/{ref.repo_name}/artifacts"
        )

        is_digest = ref.reference.startswith("sha256:")
        params: dict[str, str] = {"with_tag": "true"}
        if not is_digest:
            params["q"] = f"tags={ref.reference}"

        response = await self._request_with_retry(
            "GET", url, auth=self._basic_auth, params=params, ref=ref
        )

        if response.status_code == 404:
            raise ArtifactNotFoundError(harbor_ref)
        if response.status_code in (401, 403):
            raise HarborAuthError(
                f"Auth failure fetching info for {harbor_ref}",
                status_code=response.status_code,
            )
        if response.status_code != 200:
            raise HarborAPIError(
                f"Unexpected status {response.status_code} fetching info for {harbor_ref}",
                status_code=response.status_code,
            )

        artifacts: list[dict[str, Any]] = response.json()

        if is_digest:
            artifacts = [a for a in artifacts if a.get("digest") == ref.reference]

        if not artifacts:
            raise ArtifactNotFoundError(harbor_ref)

        data = artifacts[0]
        tags_list = data.get("tags") or []
        tag_names = [
            t["name"] for t in tags_list if isinstance(t, dict) and "name" in t
        ]

        return ArtifactDetail(
            digest=data.get("digest", ""),
            size=data.get("size", 0),
            media_type=data.get("media_type"),
            push_time=data.get("push_time"),
            tags=tag_names,
        )

    # -- token management ----------------------------------------------------

    async def _get_token(self, repository: str, actions: tuple[str, ...]) -> str:
        cache_key = (repository, actions)
        cached = self._token_cache.get(cache_key)
        if cached:
            token, expires_at = cached
            if time.monotonic() < expires_at:
                return token

        actions_str = ",".join(actions)
        url = f"{self._base_url}/service/token"
        params = {
            "service": "harbor-registry",
            "scope": f"repository:{repository}:{actions_str}",
        }

        try:
            response = await self._http.get(url, params=params, auth=self._basic_auth)
        except httpx.ConnectError as exc:
            raise HarborConnectionError(f"Cannot reach token endpoint: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise HarborConnectionError(f"Token endpoint timeout: {exc}") from exc

        if response.status_code in (401, 403):
            raise HarborAuthError(
                "Failed to obtain token — check Harbor credentials",
                status_code=response.status_code,
            )
        if response.status_code != 200:
            raise HarborAPIError(
                f"Token endpoint returned {response.status_code}",
                status_code=response.status_code,
            )

        data = response.json()
        token = data["token"]
        expires_in = data.get("expires_in", 1800)
        expires_at = time.monotonic() + expires_in - _TOKEN_SAFETY_MARGIN

        self._token_cache[cache_key] = (token, expires_at)
        logger.debug(
            "Obtained token for %s (actions=%s, ttl=%ds)",
            repository,
            actions_str,
            expires_in,
        )
        return token

    def _invalidate_token(self, repository: str, actions: tuple[str, ...]) -> None:
        self._token_cache.pop((repository, actions), None)

    # -- retry wrapper -------------------------------------------------------

    async def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        auth: httpx.BasicAuth | None = None,
        params: dict[str, str] | None = None,
        ref: ParsedRef | None = None,
    ) -> httpx.Response:
        """Execute an HTTP request with retry on transient failures.

        Retries on connection errors and 5xx responses. A 401 on bearer-auth
        requests triggers one token refresh before retrying.
        """
        token_refreshed = False

        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                response = await self._http.request(
                    method, url, headers=headers, auth=auth, params=params
                )
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                if attempt == _MAX_RETRIES:
                    raise HarborConnectionError(
                        f"Harbor unreachable after {_MAX_RETRIES} attempts: {exc}"
                    ) from exc
                delay = _RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
                logger.warning(
                    "Harbor request failed (attempt %d/%d), retrying in %.1fs: %s",
                    attempt,
                    _MAX_RETRIES,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code == 401 and headers and not token_refreshed and ref:
                logger.debug("Got 401, refreshing token and retrying")
                token_refreshed = True
                self._invalidate_token(ref.repository, ("pull",))
                new_token = await self._get_token(ref.repository, ("pull",))
                headers = {**headers, "Authorization": f"Bearer {new_token}"}
                continue

            if response.status_code >= 500:
                if attempt == _MAX_RETRIES:
                    return response
                delay = _RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
                logger.warning(
                    "Harbor returned %d (attempt %d/%d), retrying in %.1fs",
                    response.status_code,
                    attempt,
                    _MAX_RETRIES,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            return response

        return response  # type: ignore[possibly-undefined]
