"""서버 시작 시 DB 스키마를 Alembic 최신 리비전으로 맞춘다.

세 가지 경우를 처리한다.

1. 빈 DB(새 Postgres, 새 SQLite 파일): ``alembic upgrade head`` 로 전부 만든다.
2. 이미 Alembic 으로 관리되는 DB: 남은 리비전만 적용한다.
3. Alembic 도입 전 ``SQLModel.metadata.create_all()`` 로 만든 옛 SQLite DB:
   예전에 매번 돌던 보정(없는 테이블 생성, 컬럼 추가, 유니크 인덱스)을 한 번만
   적용해 기준점(0001)과 같은 구조로 맞춘 뒤 ``stamp`` 하고 이후 리비전을 적용한다.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlmodel import SQLModel

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[3]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
BASELINE_REVISION = "0001"
# 0001이 만드는 테이블. 이후 리비전이 만드는 테이블은 여기에 넣지 않는다.
BASELINE_TABLES = (
    "users",
    "oauth_accounts",
    "user_skill_reports",
    "coach_messages",
    "problems",
    "analysis_sessions",
    "rubrics",
    "user_answers",
    "analysis_results",
    "chat_sessions",
    "chat_messages",
)


def _alembic_config(connection: Connection) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.attributes["connection"] = connection
    return config


def upgrade_to_head(engine: Engine) -> None:
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        config = _alembic_config(connection)

        if "alembic_version" not in tables and "users" in tables:
            logger.info(
                "Alembic 이전에 만든 DB를 발견: 기준점(%s)으로 맞춥니다.",
                BASELINE_REVISION,
            )
            _bring_legacy_db_to_baseline(connection)
            command.stamp(config, BASELINE_REVISION)

        command.upgrade(config, "head")


# --- 옛 DB 보정 (예전 session.py 에서 서버 시작 때마다 하던 일) ----------------


def _bring_legacy_db_to_baseline(connection: Connection) -> None:
    # 예전 버전에서 만든 DB에는 나중에 추가된 테이블(oauth_accounts 등)이 없을 수 있다.
    # 그 뒤 리비전의 테이블까지 만들면 해당 리비전이 "이미 있다"며 실패하므로 기준점만 만든다.
    SQLModel.metadata.create_all(
        connection, tables=[SQLModel.metadata.tables[name] for name in BASELINE_TABLES]
    )

    if connection.dialect.name != "sqlite":
        return

    _add_missing_columns(
        connection,
        "problems",
        {"source_report_id": "CHAR(32)"},
    )
    _add_missing_columns(
        connection,
        "users",
        {
            "email": "VARCHAR(320)",
            "password_hash": "VARCHAR(255)",
            "is_guest": "BOOLEAN NOT NULL DEFAULT 0",
        },
    )
    connection.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_analysis_sessions_user_problem "
            "ON analysis_sessions (user_id, problem_id)"
        )
    )
    connection.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_skill_reports_period "
            "ON user_skill_reports (user_id, period_type, period_start, period_end)"
        )
    )


def _add_missing_columns(
    connection: Connection, table: str, columns: dict[str, str]
) -> None:
    existing = {c["name"] for c in inspect(connection).get_columns(table)}
    for name, ddl in columns.items():
        if name not in existing:
            connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
