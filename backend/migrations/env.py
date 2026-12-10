"""Alembic 실행 환경.

- 메타데이터: backend.orm.models 의 SQLModel 테이블
- DB 주소: backend.orm.session.DATABASE_URL (= DATABASE_URL 환경변수)
- 서버 시작 시에는 backend.orm.migrate 가 이미 열린 연결을
  config.attributes["connection"] 으로 넘겨준다.
"""

from logging.config import fileConfig

from alembic import context
from sqlmodel import SQLModel

from backend.orm import models  # noqa: F401  (테이블을 메타데이터에 등록)
from backend.orm.session import db_engine

config = context.config
target_metadata = SQLModel.metadata

# CLI로 실행할 때만 alembic.ini 로그 설정을 쓴다(서버 로그 설정을 덮어쓰지 않게).
if config.config_file_name is not None and "connection" not in config.attributes:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _render_item(type_, obj, autogen_context):
    """models.PydanticJSON 은 DB 입장에선 그냥 JSON 이므로 sa.JSON() 으로 적는다."""
    from backend.orm.models import PydanticJSON

    if type_ == "type" and isinstance(obj, PydanticJSON):
        return "sa.JSON()"
    return False


def _configure(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_item=_render_item,
        # SQLite는 ALTER TABLE 지원이 약해서 batch 모드(테이블 복사)로 변경한다.
        render_as_batch=connection.dialect.name == "sqlite",
    )


def run_migrations_offline() -> None:
    context.configure(
        url=db_engine.url.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure(connection)
        with context.begin_transaction():
            context.run_migrations()
        return

    with db_engine.connect() as connection:
        _configure(connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
