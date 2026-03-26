"""Harbor reference parsing utility."""

import re
from dataclasses import dataclass

_REF_PATTERN = re.compile(r"^(?P<host>[^/]+)/(?P<repository>[^:]+):(?P<reference>.+)$")


@dataclass(frozen=True)
class ParsedRef:
    host: str
    repository: str  # e.g. "supernova/iris-osl"
    reference: str  # e.g. "v3" or "sha256:..."
    project: str  # e.g. "supernova"
    repo_name: str  # e.g. "iris-osl"


def parse_ref(harbor_ref: str) -> ParsedRef:
    """Parse a harbor_ref string into its components.

    Expected format: ``<host>/<project>/<name>:<reference>``

    Raises ``ValueError`` if the format is invalid.
    """
    match = _REF_PATTERN.match(harbor_ref)
    if not match:
        raise ValueError(
            f"Invalid harbor_ref format: '{harbor_ref}'. "
            f"Expected '<host>/<project>/<name>:<reference>'"
        )

    host = match.group("host")
    repository = match.group("repository")
    reference = match.group("reference")

    parts = repository.split("/", 1)
    if len(parts) != 2:
        raise ValueError(
            f"Invalid repository in harbor_ref: '{repository}'. "
            f"Expected '<project>/<name>'"
        )

    project, repo_name = parts
    return ParsedRef(
        host=host,
        repository=repository,
        reference=reference,
        project=project,
        repo_name=repo_name,
    )
