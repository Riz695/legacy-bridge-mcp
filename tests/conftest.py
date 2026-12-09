import os
from pathlib import Path

import pytest

from legacy_bridge.legacy_data import seed_erp, seed_payroll, seed_shipments

POSTGRES_URL = os.environ.get("LB_TEST_POSTGRES_URL")


@pytest.fixture(scope="session")
def sqlite_url(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("erp") / "erp.db"
    url = f"sqlite:///{path}"
    seed_erp(url)
    return url


@pytest.fixture(scope="session")
def postgres_url() -> str:
    if not POSTGRES_URL:
        pytest.skip("set LB_TEST_POSTGRES_URL to run Postgres tests")
    seed_erp(POSTGRES_URL)
    return POSTGRES_URL


@pytest.fixture(
    scope="session",
    params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)],
)
def erp_url(request) -> str:
    """Runs a test once against SQLite and once against Postgres (when available)."""
    return request.getfixturevalue(f"{request.param}_url")


@pytest.fixture(scope="session")
def legacy_dir(tmp_path_factory, sqlite_url) -> Path:
    root = tmp_path_factory.mktemp("legacy")
    seed_payroll(root / "mainframe")
    seed_shipments(sqlite_url, root / "soap_mock" / "shipments.json")
    return root
