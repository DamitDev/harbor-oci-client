"""Unit tests for HarborClient with mocked HTTP responses."""

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from harbor_oci_client.client import ArtifactDetail, ArtifactInfo, HarborClient
from harbor_oci_client.exceptions import (
    ArtifactNotFoundError,
    HarborAPIError,
    HarborAuthError,
    HarborConnectionError,
)

BASE_URL = "https://imgrepo.damit.hu"
REF = "imgrepo.damit.hu/supernova/iris-osl:v3"
REPO = "supernova/iris-osl"


def _token_response():
    return httpx.Response(
        200,
        json={"token": "fake-token-123", "expires_in": 1800},
        request=httpx.Request("GET", f"{BASE_URL}/service/token"),
    )


def _head_200_response(digest="sha256:abc123", content_length=640):
    return httpx.Response(
        200,
        headers={
            "Docker-Content-Digest": digest,
            "Content-Length": str(content_length),
        },
        request=httpx.Request("HEAD", f"{BASE_URL}/v2/{REPO}/manifests/v3"),
    )


def _json_response(status_code, data, method="GET", url=""):
    return httpx.Response(
        status_code,
        content=json.dumps(data).encode(),
        headers={"content-type": "application/json"},
        request=httpx.Request(method, url or BASE_URL),
    )


def _empty_response(status_code, method="GET", url=""):
    return httpx.Response(
        status_code,
        request=httpx.Request(method, url or BASE_URL),
    )


@pytest.fixture
def client():
    c = HarborClient(base_url=BASE_URL, username="testuser", password="testpass")
    yield c


class TestVerifyArtifact:
    @pytest.mark.asyncio
    async def test_returns_artifact_info(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [_token_response(), _head_200_response()]

            info = await client.verify_artifact(REF)

            assert isinstance(info, ArtifactInfo)
            assert info.digest == "sha256:abc123"
            assert info.content_length == 640

    @pytest.mark.asyncio
    async def test_raises_not_found_on_404(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                _empty_response(404, "HEAD"),
            ]

            with pytest.raises(ArtifactNotFoundError) as exc_info:
                await client.verify_artifact(REF)
            assert exc_info.value.harbor_ref == REF

    @pytest.mark.asyncio
    async def test_raises_auth_error_on_401(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            # Token succeeds, HEAD returns 401, token refresh, HEAD returns 401 again
            mock_req.side_effect = [
                _token_response(),
                _empty_response(401, "HEAD"),
                _token_response(),
                _empty_response(401, "HEAD"),
            ]

            with pytest.raises(HarborAuthError):
                await client.verify_artifact(REF)

    @pytest.mark.asyncio
    async def test_raises_api_error_on_unexpected_status(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                _empty_response(418, "HEAD"),
            ]

            with pytest.raises(HarborAPIError) as exc_info:
                await client.verify_artifact(REF)
            assert exc_info.value.status_code == 418

    @pytest.mark.asyncio
    async def test_uses_cached_token(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                _head_200_response(),
                _head_200_response(digest="sha256:def456"),
            ]

            await client.verify_artifact(REF)
            info2 = await client.verify_artifact(REF)
            assert info2.digest == "sha256:def456"
            assert mock_req.call_count == 3  # 1 token + 2 HEAD (no second token)


class TestDeleteArtifact:
    @pytest.mark.asyncio
    async def test_delete_success(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _empty_response(200, "DELETE")

            await client.delete_artifact(REF)

    @pytest.mark.asyncio
    async def test_delete_not_found(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _empty_response(404, "DELETE")

            with pytest.raises(ArtifactNotFoundError):
                await client.delete_artifact(REF)

    @pytest.mark.asyncio
    async def test_delete_auth_failure(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _empty_response(403, "DELETE")

            with pytest.raises(HarborAuthError) as exc_info:
                await client.delete_artifact(REF)
            assert exc_info.value.status_code == 403


class TestGetArtifactInfo:
    @pytest.mark.asyncio
    async def test_returns_artifact_detail(self, client):
        artifact_data = [
            {
                "digest": "sha256:abc123",
                "size": 1050447,
                "media_type": "application/vnd.supernova.model.config.v1+json",
                "push_time": "2026-03-25T15:07:12.551Z",
                "tags": [{"name": "v3"}, {"name": "latest"}],
            }
        ]
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _json_response(200, artifact_data)

            detail = await client.get_artifact_info(REF)

            assert isinstance(detail, ArtifactDetail)
            assert detail.digest == "sha256:abc123"
            assert detail.size == 1050447
            assert detail.media_type == "application/vnd.supernova.model.config.v1+json"
            assert detail.push_time == "2026-03-25T15:07:12.551Z"
            assert detail.tags == ["v3", "latest"]

    @pytest.mark.asyncio
    async def test_empty_list_raises_not_found(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _json_response(200, [])

            with pytest.raises(ArtifactNotFoundError):
                await client.get_artifact_info(REF)

    @pytest.mark.asyncio
    async def test_digest_reference_filters_results(self, client):
        digest_ref = "imgrepo.damit.hu/supernova/iris-osl:sha256:abc123"
        artifact_data = [
            {"digest": "sha256:other", "size": 100, "tags": []},
            {"digest": "sha256:abc123", "size": 200, "tags": [{"name": "v3"}]},
        ]
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _json_response(200, artifact_data)

            detail = await client.get_artifact_info(digest_ref)
            assert detail.digest == "sha256:abc123"
            assert detail.size == 200

    @pytest.mark.asyncio
    async def test_handles_null_tags(self, client):
        artifact_data = [{"digest": "sha256:abc", "size": 100, "tags": None}]
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.return_value = _json_response(200, artifact_data)

            detail = await client.get_artifact_info(REF)
            assert detail.tags == []


class TestRetryLogic:
    @pytest.mark.asyncio
    async def test_retries_on_connect_error(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                httpx.ConnectError("connection refused"),
                _head_200_response(),
            ]

            info = await client.verify_artifact(REF)
            assert info.digest == "sha256:abc123"

    @pytest.mark.asyncio
    async def test_raises_after_max_retries(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                httpx.ConnectError("fail 1"),
                httpx.ConnectError("fail 2"),
                httpx.ConnectError("fail 3"),
            ]

            with pytest.raises(HarborConnectionError, match="unreachable"):
                await client.verify_artifact(REF)

    @pytest.mark.asyncio
    async def test_retries_on_5xx(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                _empty_response(503, "HEAD"),
                _head_200_response(),
            ]

            info = await client.verify_artifact(REF)
            assert info.digest == "sha256:abc123"

    @pytest.mark.asyncio
    async def test_401_triggers_token_refresh(self, client):
        with patch.object(client._http, "request", new_callable=AsyncMock) as mock_req:
            mock_req.side_effect = [
                _token_response(),
                _empty_response(401, "HEAD"),
                _token_response(),
                _head_200_response(),
            ]

            info = await client.verify_artifact(REF)
            assert info.digest == "sha256:abc123"


class TestTokenEndpoint:
    @pytest.mark.asyncio
    async def test_token_auth_failure(self, client):
        with patch.object(client._http, "get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = _empty_response(401)

            with pytest.raises(HarborAuthError, match="credentials"):
                await client.verify_artifact(REF)

    @pytest.mark.asyncio
    async def test_token_connection_error(self, client):
        with patch.object(client._http, "get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("DNS failure")

            with pytest.raises(HarborConnectionError, match="token endpoint"):
                await client.verify_artifact(REF)

    @pytest.mark.asyncio
    async def test_token_timeout(self, client):
        with patch.object(client._http, "get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ReadTimeout("timed out")

            with pytest.raises(HarborConnectionError, match="timeout"):
                await client.verify_artifact(REF)


class TestClose:
    @pytest.mark.asyncio
    async def test_close_closes_http_client(self, client):
        with patch.object(client._http, "aclose", new_callable=AsyncMock) as mock_close:
            await client.close()
            mock_close.assert_called_once()
