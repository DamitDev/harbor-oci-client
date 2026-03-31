"""Harbor OCI client — Harbor REST API operations and ORAS push/pull helpers."""

from importlib.metadata import version, PackageNotFoundError

try:
    __version__ = version("harbor-oci-client")
except PackageNotFoundError:
    __version__ = "0.0.0.dev"

from harbor_oci_client import media_types
from harbor_oci_client._ref import ParsedRef, parse_ref
from harbor_oci_client.client import ArtifactDetail, ArtifactInfo, HarborClient
from harbor_oci_client.exceptions import (
    ArtifactNotFoundError,
    HarborAPIError,
    HarborAuthError,
    HarborConnectionError,
    HarborError,
)
from harbor_oci_client.oras_helper import OrasHelper, PushResult

__all__ = [
    "HarborClient",
    "OrasHelper",
    "ArtifactInfo",
    "ArtifactDetail",
    "PushResult",
    "ParsedRef",
    "parse_ref",
    "HarborError",
    "HarborConnectionError",
    "HarborAuthError",
    "ArtifactNotFoundError",
    "HarborAPIError",
    "media_types",
]
