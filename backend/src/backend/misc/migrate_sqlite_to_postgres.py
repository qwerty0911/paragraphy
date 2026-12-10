"""기존 SQLite 데이터를 PostgreSQL로 옮기는 일회성 스크립트.

사용법(docker compose, 레포 루트에서):

    docker compose up -d db
    docker compose run --rm backend python -m backend.misc.migrate_sqlite_to_postgres

- 원본: --source (기본값 sqlite:////app/db/database.db, 컨테이너 밖에선 레포의 db/database.db)
- 대상: --target (기본값 DATABASE_URL 환경변수 = backend/.env)
- 원본 SQLite 파일은 바꾸지 않는다(임시 복사본에서 읽음).
- 대상 DB는 먼저 Alembic 최신 스키마로 맞춘 뒤 비어 있어야 복사한다.
  서버가 먼저 떠서 기본 문제만 들어가 있는 경우처럼 이미 데이터가 있으면
  --replace 를 붙여 대상 테이블을 비우고 복사한다(대상 DB의 기존 데이터는 지워짐).
- --dry-run 은 테이블별 건수만 보여 주고 아무것도 쓰지 않는다.

ID(UUID)를 그대로 옮기므로 문제·답안·결과 사이의 연결이 유지된다. 이후 서버를
켜면 시드 로직이 (제목, 대학, 연도)로 기존 문제를 찾아 중복 없이 넘어간다.
"""

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlmodel import SQLModel

from backend.orm import models  # noqa: F401  (테이블을 메타데이터에 등록)
from backend.orm.migrate import upgrade_to_head
from backend.orm.models import PydanticJSON
from backend.orm.session import build_engine, normalize_database_url

BATCH_SIZE = 500


def _default_source() -> str:
    in_container = Path("/app/db/database.db")
    if in_container.exists():
        return f"sqlite:///{in_container}"
    repo_db = Path(__file__).resolve().parents[4] / "db" / "database.db"
    return f"sqlite:///{repo_db}"


def _plain_type(column: sa.Column) -> sa.types.TypeEngine:
    # JSON 컬럼은 Pydantic 검증 없이 원본 JSON 그대로 옮긴다(옛 데이터 형식 보호).
    if isinstance(column.type, PydanticJSON):
        return sa.JSON()
    return column.type


def _plain_table(table: sa.Table, names: list[str]) -> sa.TableClause:
    return sa.table(
        table.name,
        *[sa.column(name, _plain_type(table.c[name])) for name in names],
    )


def _count(conn: Connection, table_name: str) -> int:
    return conn.execute(
        sa.select(sa.func.count()).select_from(sa.table(table_name))
    ).scalar_one()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=_default_source())
    parser.add_argument("--target", default=None)
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    target_url = normalize_database_url(args.target or os.getenv("DATABASE_URL"))
    source_url = normalize_database_url(args.source)

    if not source_url.startswith("sqlite"):
        print("원본(--source)은 SQLite 주소여야 합니다.", file=sys.stderr)
        return 2
    if target_url.startswith("sqlite"):
        print(
            "대상이 SQLite입니다. backend/.env 의 DATABASE_URL 을 Postgres 주소로 "
            "바꾸거나 --target 을 지정하세요.",
            file=sys.stderr,
        )
        return 2

    source_path = source_url.removeprefix("sqlite:///")
    if not Path(source_path).exists():
        print(f"원본 SQLite 파일이 없습니다: {source_path}", file=sys.stderr)
        return 2

    # 원본은 건드리지 않고 임시 복사본을 기준 스키마(Alembic head)로 맞춘 뒤 읽는다.
    # (아주 옛날 DB라 컬럼이 빠져 있어도 서버 시작 때와 같은 보정이 적용됨)
    tmp_dir = tempfile.mkdtemp(prefix="paragraphy-migrate-")
    tmp_copy = Path(tmp_dir) / "source.db"
    shutil.copy2(source_path, tmp_copy)
    source = build_engine(f"sqlite:///{tmp_copy}")
    upgrade_to_head(source)
    target = build_engine(target_url)
    print(f"원본: {source_path}")
    print(f"대상: {target.url.render_as_string(hide_password=True)}")

    tables = SQLModel.metadata.sorted_tables  # FK 순서(부모 → 자식)

    with source.connect() as src:
        src_tables = set(sa.inspect(src).get_table_names())
        plan: list[tuple[sa.Table, list[str], int]] = []
        for table in tables:
            if table.name not in src_tables:
                print(f"  - {table.name}: 원본에 없음(건너뜀)")
                continue
            src_cols = {c["name"] for c in sa.inspect(src).get_columns(table.name)}
            names = [c.name for c in table.columns if c.name in src_cols]
            plan.append((table, names, _count(src, table.name)))
            print(f"  - {table.name}: {plan[-1][2]}건")

        if args.dry_run:
            print("--dry-run: 아무것도 쓰지 않았습니다.")
            return 0

        upgrade_to_head(target)

        with target.begin() as dst:
            non_empty = {t.name: n for t in tables if (n := _count(dst, t.name)) > 0}
            if non_empty and not args.replace:
                print(
                    "\n대상 DB에 이미 데이터가 있습니다: "
                    + ", ".join(f"{k}={v}" for k, v in non_empty.items())
                    + "\n대상 데이터를 지우고 옮기려면 --replace 를 붙여 다시 실행하세요.",
                    file=sys.stderr,
                )
                return 1
            if non_empty:
                names_sql = ", ".join(t.name for t in reversed(tables))
                dst.exec_driver_sql(f"TRUNCATE {names_sql} CASCADE")
                print("대상 테이블을 비웠습니다(--replace).")

            for table, names, total in plan:
                if total == 0:
                    continue
                plain = _plain_table(table, names)
                result = src.execute(sa.select(*plain.c)).mappings()
                copied = 0
                while batch := result.fetchmany(BATCH_SIZE):
                    dst.execute(sa.insert(plain), [dict(row) for row in batch])
                    copied += len(batch)
                print(f"  ✓ {table.name}: {copied}건 복사")

            # 검증: 건수가 같아야 커밋된다.
            for table, _names, total in plan:
                got = _count(dst, table.name)
                if got != total:
                    raise RuntimeError(f"{table.name}: 원본 {total}건, 대상 {got}건")

    print("완료! 이제 서버를 켜면 됩니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
