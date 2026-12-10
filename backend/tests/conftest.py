import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

# backend 모듈은 import 시점에 DB 엔진을 만들므로, 어떤 테스트 모듈보다 먼저
# 임시 SQLite 경로를 환경변수로 지정한다.
_DB_DIR = Path(tempfile.mkdtemp(prefix="paragraphy-test-"))
# Postgres로 돌려 보려면 TEST_DATABASE_URL 에 빈 테스트용 DB 주소를 넣는다.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or (
    f"sqlite:///{_DB_DIR / 'test.db'}"
)
os.environ.setdefault("PROBLEM_PATH", str(REPO_ROOT / "essay_problems"))
sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(scope="session")
def client():
    """Start the real FastAPI app against a throwaway SQLite DB."""
    from fastapi.testclient import TestClient

    from server import app

    with TestClient(app) as test_client:
        yield test_client
