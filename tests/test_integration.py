"""Integration tests — require a live Harbor instance.

Run with:
    HARBOR_URL=https://imgrepo.damit.hu \
    HARBOR_USERNAME=robot_supernova+aiops \
    HARBOR_PASSWORD=... \
    pytest tests/test_integration.py --integration -v
"""

import hashlib
import json
import os
import tempfile

import pytest

from harbor_oci_client import (
    ArtifactNotFoundError,
    HarborClient,
    OrasHelper,
    parse_ref,
)

pytestmark = pytest.mark.integration


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# HarborClient (async)
# ---------------------------------------------------------------------------


class TestTokenAcquisition:
    @pytest.mark.asyncio
    async def test_token_obtained_and_cached(self, harbor_creds):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            token1 = await client._get_token("supernova/test-model", ("pull",))
            token2 = await client._get_token("supernova/test-model", ("pull",))
            assert token1
            assert token1 == token2
        finally:
            await client.close()


class TestVerifyArtifactIntegration:
    @pytest.mark.asyncio
    async def test_existing_artifact(self, harbor_creds, harbor_ref_existing):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            info = await client.verify_artifact(harbor_ref_existing)
            assert info.digest.startswith("sha256:")
            assert info.content_length > 0
        finally:
            await client.close()

    @pytest.mark.asyncio
    async def test_missing_artifact(self, harbor_creds, harbor_ref_missing):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            with pytest.raises(ArtifactNotFoundError):
                await client.verify_artifact(harbor_ref_missing)
        finally:
            await client.close()


class TestGetArtifactInfoIntegration:
    @pytest.mark.asyncio
    async def test_existing_artifact(self, harbor_creds, harbor_ref_existing):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            detail = await client.get_artifact_info(harbor_ref_existing)
            assert detail.digest.startswith("sha256:")
            assert detail.size > 0
            assert isinstance(detail.tags, list)
        finally:
            await client.close()

    @pytest.mark.asyncio
    async def test_missing_artifact(self, harbor_creds, harbor_ref_missing):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            with pytest.raises(ArtifactNotFoundError):
                await client.get_artifact_info(harbor_ref_missing)
        finally:
            await client.close()


class TestDigestCrossValidation:
    @pytest.mark.asyncio
    async def test_oci_and_harbor_digests_match(
        self, harbor_creds, harbor_ref_existing
    ):
        url, user, pw = harbor_creds
        client = HarborClient(base_url=url, username=user, password=pw)
        try:
            oci_info = await client.verify_artifact(harbor_ref_existing)
            harbor_detail = await client.get_artifact_info(harbor_ref_existing)
            assert oci_info.digest == harbor_detail.digest
        finally:
            await client.close()


# ---------------------------------------------------------------------------
# OrasHelper (sync)
# ---------------------------------------------------------------------------


class TestOrasPushPull:
    def test_push_and_pull_roundtrip(self, harbor_creds):
        url, user, pw = harbor_creds
        ref = parse_ref(
            url.replace("https://", "") + "/supernova/test-lib-roundtrip:v1"
        )
        harbor_ref = f"{ref.host}/{ref.repository}:{ref.reference}"

        oras = OrasHelper(hostname=ref.host, username=user, password=pw)

        with tempfile.TemporaryDirectory(prefix="push-") as push_dir:
            with open(os.path.join(push_dir, "config.json"), "w") as f:
                json.dump({"test": True, "version": "v1"}, f)
            with open(os.path.join(push_dir, "weights.bin"), "wb") as f:
                f.write(os.urandom(1024))

            checksums = {}
            for name in ["config.json", "weights.bin"]:
                checksums[name] = _sha256(os.path.join(push_dir, name))

            result = oras.push(
                harbor_ref, files=list(checksums.keys()), workdir=push_dir
            )
            assert result.status_code == 201
            assert result.digest.startswith("sha256:")

        with tempfile.TemporaryDirectory(prefix="pull-") as pull_dir:
            files = oras.pull(harbor_ref, outdir=pull_dir)
            assert len(files) >= 2

            for path in files:
                name = os.path.basename(path)
                if name in checksums:
                    assert (
                        _sha256(path) == checksums[name]
                    ), f"Checksum mismatch for {name}"


class TestOrasPushCustom:
    def test_push_custom_model(self, harbor_creds):
        url, user, pw = harbor_creds
        ref = parse_ref(url.replace("https://", "") + "/supernova/test-lib-custom:v1")
        harbor_ref = f"{ref.host}/{ref.repository}:{ref.reference}"

        oras = OrasHelper(hostname=ref.host, username=user, password=pw)

        with tempfile.TemporaryDirectory(prefix="custom-") as workdir:
            config_path = os.path.join(workdir, "supernova-config.json")
            with open(config_path, "w") as f:
                json.dump({"artifact_type": "model", "name": "test-custom"}, f)

            content_dir = os.path.join(workdir, "model-content")
            os.makedirs(content_dir)
            with open(os.path.join(content_dir, "model.bin"), "wb") as f:
                f.write(os.urandom(512))

            result = oras.push_custom(
                harbor_ref, config_path, content_dir, category="model"
            )
            assert result.status_code == 201
            assert result.digest.startswith("sha256:")
