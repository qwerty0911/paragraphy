import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    """Start the real FastAPI app against a throwaway SQLite DB."""
    db_dir = tmp_path_factory.mktemp("db")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_dir / 'test.db'}"
    os.environ.setdefault("PROBLEM_PATH", str(REPO_ROOT / "essay_problems"))
    sys.path.insert(0, str(BACKEND_DIR))

    from fastapi.testclient import TestClient

    from server import app

    with TestClient(app) as test_client:
        yield test_client
