import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]

# backend 모듈은 import 시점에 DB 엔진을 만들므로, 어떤 테스트 모듈보다 먼저
# 임시 SQLite 경로를 환경변수로 지정한다.
_DB_DIR = Path(tempfile.mkdtemp(prefix="paragraphy-test-"))
# Postgres로 돌려 보려면 TEST_DATABASE_URL 에 빈 테스트용 DB 주소를 넣는다.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or (
    f"sqlite:///{_DB_DIR / 'test.db'}"
)
os.environ["APP_ENV"] = "development"
# 기출문제 원본은 저장소에 없으므로 테스트용으로 직접 쓴 문제를 시드한다.
os.environ["PROBLEM_PATH"] = str(Path(__file__).parent / "fixtures" / "essay_problems")
# 개발용 .env가 테스트에 섞이면 결과가 달라지고, 테스트가 실제 외부 서비스로 나갈 수 있다.
# load_dotenv는 이미 있는 환경변수를 덮어쓰지 않으므로 빈 값으로 먼저 채워 막는다.
for _name in (
    "AI_CLOUD_API_KEY",
    "OPENAI_API_KEY",
    "BAREUN_API_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "SMTP_HOST",
    "REDIS_URL",
    "ADMIN_EMAILS",
):
    os.environ[_name] = ""
os.environ["AI_CLOUD_PROMPT_CACHE_KEY"] = "false"
# 키가 비어 있어도 Langfuse는 전송을 시도하므로 따로 끈다.
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
# 테스트들이 같은 답안을 여러 번 채점하므로 결과 캐시는 기본으로 끈다(캐시 테스트만 켠다).
os.environ.setdefault("GRADING_RESULT_CACHE_TTL_SECONDS", "0")
sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(scope="session")
def client():
    """Start the real FastAPI app against a throwaway SQLite DB."""
    from fastapi.testclient import TestClient

    from server import app

    with TestClient(app) as test_client:
        yield test_client
