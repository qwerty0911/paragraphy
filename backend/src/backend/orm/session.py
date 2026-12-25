"""DB 엔진과 세션.

DATABASE_URL 하나만 바꾸면 SQLite와 PostgreSQL 둘 다 동작한다.

- 비어 있으면 레포의 db/database.db(SQLite)를 쓴다.
- postgres:// / postgresql:// 로 시작하면 psycopg(3) 드라이버로 바꿔 붙는다.
  (Supabase 등이 복사해 주는 주소를 그대로 붙여 넣어도 되게)

스키마 생성·변경은 Alembic(backend/migrations)이 맡는다. 서버 시작 시
``create_db_and_table()`` 이 ``alembic upgrade head`` 를 실행한다.
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import event
from sqlalchemy.engine import Engine, make_url
from sqlmodel import Session, create_engine

from backend.environment import ensure_database_allowed, is_remote_database
from backend.orm.models import *  # Alembic/SQLModel 메타데이터 등록

load_dotenv()

# 앱은 KST(Asia/Seoul) 기준 시각을 timezone 없는 DATETIME 컬럼에 저장해 왔다.
# Postgres 세션 시간대를 KST로 맞춰야 SQLite와 같은 값(한국 시각)이 저장되고
# 기간 조회(주간 리포트 등)도 같은 결과가 나온다.
DB_TIMEZONE = "Asia/Seoul"


def normalize_database_url(url: str | None) -> str:
    """환경변수 값을 SQLAlchemy URL로 정리한다."""
    if not url:
        db_path = Path(__file__).resolve().parents[4] / "db" / "database.db"
        return f"sqlite:///{db_path}"

    url = url.strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def build_engine(url: str) -> Engine:
    # 서버·워커·Alembic·이전 스크립트가 모두 여기를 지나므로 이 한 곳에서 막는다.
    ensure_database_allowed(url)
    backend_name = make_url(url).get_backend_name()

    if backend_name == "sqlite":
        # FastAPI가 요청을 여러 스레드에서 처리하므로 SQLite에만 필요한 옵션
        return create_engine(url, connect_args={"check_same_thread": False})

    connect_args: dict[str, str] = {}
    parsed = make_url(url)
    if (
        backend_name == "postgresql"
        and "sslmode" not in parsed.query
        and is_remote_database(url)
    ):
        # 클라우드 DB(Supabase 등)는 암호화 연결을 강제한다.
        connect_args["sslmode"] = "require"

    engine = create_engine(
        url,
        connect_args=connect_args,
        # 클라우드 DB(풀러)가 유휴 연결을 끊어도 다음 요청이 실패하지 않게
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "5")),
    )

    if backend_name == "postgresql":

        @event.listens_for(engine, "connect")
        def _set_timezone(dbapi_connection, _record):  # pragma: no cover - PG 전용
            # psycopg는 연결 직후 트랜잭션을 열지 않으므로 바로 SET 해도 된다.
            with dbapi_connection.cursor() as cursor:
                cursor.execute(f"SET TIME ZONE '{DB_TIMEZONE}'")
            dbapi_connection.commit()

    return engine


DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL"))
db_engine = build_engine(DATABASE_URL)


def create_db_and_table() -> None:
    """DB 스키마를 최신 Alembic 리비전으로 맞춘다(서버 시작 시 호출)."""
    from backend.orm.migrate import upgrade_to_head

    upgrade_to_head(db_engine)


def get_session():
    with Session(db_engine) as session:
        yield session
