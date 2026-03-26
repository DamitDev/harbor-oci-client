"""Unit tests for OrasHelper with mocked oras-py."""

import json
import os
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from harbor_oci_client.oras_helper import OrasHelper, PushResult

REF = "imgrepo.damit.hu/supernova/iris-osl:v4"
HOST = "imgrepo.damit.hu"


@pytest.fixture
def mock_oras_client():
    with patch("harbor_oci_client.oras_helper.oras.client.OrasClient") as MockClient:
        instance = MockClient.return_value
        yield instance


@pytest.fixture
def helper(mock_oras_client):
    return OrasHelper(hostname=HOST, username="testuser", password="testpass")


@pytest.fixture
def tmpdir():
    with tempfile.TemporaryDirectory(prefix="harbor-oci-test-") as d:
        yield d


class TestPull:
    def test_returns_file_list(self, helper, mock_oras_client, tmpdir):
        expected = [f"{tmpdir}/config.json", f"{tmpdir}/model.safetensors"]
        mock_oras_client.pull.return_value = expected

        files = helper.pull(REF, outdir=tmpdir)

        assert files == expected
        mock_oras_client.pull.assert_called_once_with(target=REF, outdir=tmpdir)

    def test_creates_outdir(self, helper, mock_oras_client):
        with tempfile.TemporaryDirectory() as base:
            outdir = os.path.join(base, "nested", "output")
            mock_oras_client.pull.return_value = []

            helper.pull(REF, outdir=outdir)
            assert os.path.isdir(outdir)


class TestPush:
    def test_returns_push_result(self, helper, mock_oras_client, tmpdir):
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.headers = {"Docker-Content-Digest": "sha256:pushed123"}
        mock_oras_client.push.return_value = mock_response

        os.makedirs(tmpdir, exist_ok=True)
        for name in ["config.json", "model.safetensors"]:
            with open(os.path.join(tmpdir, name), "w") as f:
                f.write("{}")

        result = helper.push(
            REF, files=["config.json", "model.safetensors"], workdir=tmpdir
        )

        assert isinstance(result, PushResult)
        assert result.digest == "sha256:pushed123"
        assert result.status_code == 201


class TestPushCustom:
    def test_invalid_category_raises(self, helper):
        with pytest.raises(ValueError, match="Unknown category"):
            helper.push_custom(REF, "/fake/config.json", "/fake/content", "invalid")

    def test_model_category_uses_model_media_types(
        self, helper, mock_oras_client, tmpdir
    ):
        config_path = os.path.join(tmpdir, "config.json")
        with open(config_path, "w") as f:
            json.dump({"type": "model"}, f)

        content_dir = os.path.join(tmpdir, "model-content")
        os.makedirs(content_dir)
        with open(os.path.join(content_dir, "weights.bin"), "wb") as f:
            f.write(b"\x00" * 64)

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.headers = {"Docker-Content-Digest": "sha256:custom123"}
        mock_oras_client._check_200_response = MagicMock()
        mock_oras_client.upload_blob.return_value = mock_response
        mock_oras_client.upload_manifest.return_value = mock_response
        mock_oras_client.get_container.return_value = MagicMock()

        result = helper.push_custom(REF, config_path, content_dir, "model")

        assert isinstance(result, PushResult)
        assert result.digest == "sha256:custom123"
        assert mock_oras_client.upload_blob.call_count == 2
        mock_oras_client.upload_manifest.assert_called_once()

    def test_dataset_category_uses_dataset_media_types(
        self, helper, mock_oras_client, tmpdir
    ):
        config_path = os.path.join(tmpdir, "config.json")
        with open(config_path, "w") as f:
            json.dump({"type": "dataset"}, f)

        content_dir = os.path.join(tmpdir, "dataset-content")
        os.makedirs(content_dir)
        with open(os.path.join(content_dir, "data.csv"), "w") as f:
            f.write("a,b\n1,2\n")

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.headers = {"Docker-Content-Digest": "sha256:ds123"}
        mock_oras_client._check_200_response = MagicMock()
        mock_oras_client.upload_blob.return_value = mock_response
        mock_oras_client.upload_manifest.return_value = mock_response
        mock_oras_client.get_container.return_value = MagicMock()

        result = helper.push_custom(REF, config_path, content_dir, "dataset")

        assert isinstance(result, PushResult)
        assert result.digest == "sha256:ds123"


class TestInit:
    def test_login_called_on_init(self, mock_oras_client):
        OrasHelper(hostname=HOST, username="user", password="pass")
        mock_oras_client.login.assert_called_once_with(
            hostname=HOST, username="user", password="pass"
        )
