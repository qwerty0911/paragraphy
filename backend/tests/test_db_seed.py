from sqlalchemy import create_engine, inspect
from sqlmodel import Session, SQLModel, func, select


def test_seed_is_idempotent(client):
    """서버 시작 때 이미 시드됐으므로 다시 돌려도 기본 문제가 늘지 않아야 한다."""
    from backend.misc.db_loader import load_problem
    from backend.orm.models import Problems, Rubrics
    from backend.orm.session import db_engine

    def counts() -> tuple[int, int]:
        with Session(db_engine) as session:
            problems = session.exec(
                select(func.count())
                .select_from(Problems)
                .where(Problems.created_by_user == False)
            ).one()
            rubrics = session.exec(select(func.count()).select_from(Rubrics)).one()
        return problems, rubrics

    before = counts()
    assert before[0] > 0

    with Session(db_engine) as session:
        load_problem(session)
    assert counts() == before


def test_db_from_before_alembic_gets_every_table(tmp_path):
    """Alembic 도입 전 DB: 이후 리비전이 만드는 테이블을 미리 만들면 업그레이드가 멈춘다."""
    import backend.orm.models  # noqa: F401 - 메타데이터에 테이블을 등록한다
    from backend.orm.migrate import upgrade_to_head

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    old_tables = ("users", "problems", "rubrics", "analysis_sessions", "user_answers")
    with engine.begin() as connection:
        SQLModel.metadata.create_all(
            connection, tables=[SQLModel.metadata.tables[name] for name in old_tables]
        )

    upgrade_to_head(engine)

    assert set(SQLModel.metadata.tables) <= set(inspect(engine).get_table_names())
