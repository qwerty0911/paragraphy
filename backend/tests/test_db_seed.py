from sqlmodel import Session, func, select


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
