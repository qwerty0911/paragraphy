"""실행 환경(개발/운영) 구분과 환경별 안전장치.

APP_ENV는 compose 파일이 정한다(docker-compose.yml=development,
docker-compose.prod.yml=production). 값이 없거나 모르는 값이면 개발로 본다.
"실수로 운영 DB에 붙는 쪽"보다 "켜지지 않는 쪽"이 안전하기 때문이다.

- 개발: 원격 DB(Supabase 등)에 붙으려 하면 연결 전에 멈춘다. 서버가 켜질 때
  마이그레이션이 자동 적용되므로, 붙는 순간 개발 중인 스키마가 운영에 반영된다.
- 운영: 설정이 이상해도 멈추지 않고 경고만 남긴다(배포가 장애로 번지지 않게).
"""

import os

from sqlalchemy.engine import make_url

PRODUCTION = "production"
DEVELOPMENT = "development"

# docker compose 안의 db 서비스, 내 컴퓨터, 유닉스 소켓(host 없음)
_LOCAL_DB_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db"}
_TRUE = {"1", "true", "yes", "on"}


class UnsafeDatabaseError(RuntimeError):
    """개발 환경에서 원격 DB에 붙으려 할 때."""


def app_env() -> str:
    value = os.getenv("APP_ENV", "").strip().lower()
    return PRODUCTION if value == PRODUCTION else DEVELOPMENT


def is_remote_database(url: str) -> bool:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        return False
    # libpq는 ?host=... 가 있으면 주소의 host 대신 그 값을 쓴다.
    hosts = parsed.query.get("host") or parsed.host or ""
    if isinstance(hosts, str):
        hosts = hosts.split(",")
    return any(h not in _LOCAL_DB_HOSTS and not h.startswith("/") for h in hosts)


def ensure_database_allowed(url: str) -> None:
    """개발 환경이면 원격 DB 연결을 막는다. 일부러 붙을 때만 ALLOW_REMOTE_DB=true."""
    if app_env() == PRODUCTION or not is_remote_database(url):
        return
    if os.getenv("ALLOW_REMOTE_DB", "").strip().lower() in _TRUE:
        return
    # 주소 전체에는 비밀번호가 있으므로 host만 보여 준다.
    raise UnsafeDatabaseError(
        f"개발 환경(APP_ENV={app_env()})에서 원격 DB({make_url(url).host})에 "
        "연결하려고 해서 멈췄습니다. backend/.env 의 DATABASE_URL 을 로컬 DB"
        "(postgresql://paragraphy:paragraphy@db:5432/paragraphy)로 바꾸세요. "
        "운영 서버라면 docker-compose.prod.yml 로 실행해야 합니다. "
        "자세한 내용: docs/ENVIRONMENTS.md"
    )


def production_warnings(database_url: str) -> list[str]:
    """운영 환경에서 개발용으로 보이는 설정을 찾는다. 값은 문구에 넣지 않는다."""
    if app_env() != PRODUCTION:
        return []
    warnings = []
    if not is_remote_database(database_url):
        warnings.append(
            "DATABASE_URL이 비었거나 로컬 DB입니다. 운영 DB 주소를 넣으세요."
        )
    if not os.getenv("JWT_SECRET_KEY", "").strip():
        warnings.append("JWT_SECRET_KEY가 없어 재시작할 때마다 모두 로그아웃됩니다.")
    for name in ("FRONTEND_URL", "OAUTH_REDIRECT_BASE_URL", "CORS_ORIGIN"):
        value = os.getenv(name, "")
        if not value.strip() or "localhost" in value or "127.0.0.1" in value:
            warnings.append(f"{name}이 비었거나 localhost입니다. 공개 주소로 바꾸세요.")
    return warnings
