import os

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--integration",
        action="store_true",
        default=False,
        help="Run integration tests against a live Harbor instance",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: requires live Harbor instance")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--integration"):
        return
    skip = pytest.mark.skip(reason="needs --integration flag and HARBOR_* env vars")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def harbor_creds():
    """Return (url, username, password) from environment variables."""
    url = os.environ.get("HARBOR_URL", "")
    username = os.environ.get("HARBOR_USERNAME", "")
    password = os.environ.get("HARBOR_PASSWORD", "")
    if not all([url, username, password]):
        pytest.skip("HARBOR_URL, HARBOR_USERNAME, HARBOR_PASSWORD must be set")
    return url, username, password


@pytest.fixture
def harbor_ref_existing():
    """A harbor_ref known to exist on the target Harbor instance."""
    return os.environ.get("HARBOR_TEST_REF", "imgrepo.damit.hu/supernova/test-model:v1")


@pytest.fixture
def harbor_ref_missing():
    """A harbor_ref known NOT to exist."""
    return "imgrepo.damit.hu/supernova/nonexistent-artifact:v99999"
