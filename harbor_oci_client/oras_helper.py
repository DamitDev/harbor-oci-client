"""OrasHelper — sync ORAS push/pull with SuperNova conventions.

Wraps oras-py for push/pull operations. Synchronous — async consumers
should use ``asyncio.to_thread()``.
"""

import logging
import os
import time
from dataclasses import dataclass

import oras.client
import oras.defaults
import oras.oci
import oras.utils

from harbor_oci_client.media_types import (
    DATASET_CONFIG,
    DATASET_CONTENT,
    MODEL_CONFIG,
    MODEL_WEIGHTS,
)

logger = logging.getLogger(__name__)

_CATEGORY_MEDIA_TYPES = {
    "model": (MODEL_CONFIG, MODEL_WEIGHTS),
    "dataset": (DATASET_CONFIG, DATASET_CONTENT),
}


@dataclass
class PushResult:
    digest: str
    status_code: int


class OrasHelper:
    """Synchronous ORAS push/pull helper for Harbor OCI artifacts."""

    def __init__(self, hostname: str, username: str, password: str):
        self._hostname = hostname
        self._client = oras.client.OrasClient(hostname=hostname, auth_backend="token")
        self._client.login(hostname=hostname, username=username, password=password)
        logger.info("OrasHelper logged in to %s as %s", hostname, username)

    def pull(self, harbor_ref: str, outdir: str) -> list[str]:
        """Pull an OCI artifact from Harbor to a local directory.

        Returns list of downloaded file paths.
        """
        os.makedirs(outdir, exist_ok=True)

        t0 = time.monotonic()
        files = self._client.pull(target=harbor_ref, outdir=outdir)
        elapsed = time.monotonic() - t0

        logger.info("Pulled %d files from %s in %.2fs", len(files), harbor_ref, elapsed)
        return files

    def push(self, harbor_ref: str, files: list[str], workdir: str) -> PushResult:
        """Push files as an OCI artifact (one layer per file).

        ``files`` are relative to ``workdir``.
        """
        t0 = time.monotonic()
        with oras.utils.workdir(workdir):
            response = self._client.push(files=files, target=harbor_ref)
        elapsed = time.monotonic() - t0

        digest = response.headers.get("Docker-Content-Digest", "")
        logger.info(
            "Pushed %d files to %s in %.2fs (status=%d, digest=%s)",
            len(files),
            harbor_ref,
            elapsed,
            response.status_code,
            digest,
        )
        return PushResult(digest=digest, status_code=response.status_code)

    def push_custom(
        self,
        harbor_ref: str,
        config_path: str,
        content_path: str,
        category: str,
    ) -> PushResult:
        """Push an artifact with SuperNova custom media types.

        Tars the content directory into a single layer. ``category`` must be
        ``"model"`` or ``"dataset"`` — determines which media types are used.
        """
        if category not in _CATEGORY_MEDIA_TYPES:
            raise ValueError(
                f"Unknown category '{category}'. Must be one of: {list(_CATEGORY_MEDIA_TYPES)}"
            )

        config_mt, content_mt = _CATEGORY_MEDIA_TYPES[category]

        manifest = oras.oci.NewManifest()

        conf, _ = oras.oci.ManifestConfig(config_path)
        conf["mediaType"] = config_mt

        blob = oras.utils.make_targz(content_path)
        layer = oras.oci.NewLayer(blob, content_mt, is_dir=True)
        layer["annotations"] = {
            oras.defaults.annotation_title: f"{category}.tar.gz",
            "org.opencontainers.image.created": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
            ),
        }
        manifest["layers"].append(layer)
        manifest["config"] = conf
        manifest["annotations"] = {
            "org.opencontainers.image.created": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
            ),
        }

        container = self._client.get_container(harbor_ref)

        t0 = time.monotonic()
        resp = self._client.upload_blob(config_path, container, conf)
        self._client._check_200_response(resp)
        logger.debug("Uploaded config blob (%d bytes)", conf["size"])

        resp = self._client.upload_blob(blob, container, layer)
        self._client._check_200_response(resp)
        logger.debug("Uploaded content layer (%d bytes)", layer["size"])

        resp = self._client.upload_manifest(manifest, container)
        self._client._check_200_response(resp)
        elapsed = time.monotonic() - t0

        if os.path.exists(blob):
            os.remove(blob)

        digest = resp.headers.get("Docker-Content-Digest", "")
        logger.info(
            "Pushed custom %s artifact to %s in %.2fs (digest=%s)",
            category,
            harbor_ref,
            elapsed,
            digest,
        )
        return PushResult(digest=digest, status_code=resp.status_code)
