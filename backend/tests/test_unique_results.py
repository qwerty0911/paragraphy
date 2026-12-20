"""답안당 결과 하나, 결과당 튜터 대화 하나: 동시 저장과 0004 마이그레이션."""

import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from alembic import command
from shared.schema.analysis import AnalysisResult
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, select
from test_grading_stream import EMPTY_GRAMMAR, SCORES, _auth

from backend.orm.crud import CRUDAnalysisResult, CRUDChatSession
from backend.orm.migrate import _alembic_config, upgrade_to_head
from backend.orm.models import AnalysisResults, ChatSessions
from backend.orm.session import db_engine
from backend.services import tutor_chat
from backend.services.grading import save_grading_new_session


def _result(comment: str) -> AnalysisResult:
    return AnalysisResult(
        grammar_result=EMPTY_GRAMMAR, criteria_scores=SCORES, overall_comment=comment
    )


@pytest.fixture
def answer(client):
    from backend import security

    security.signup_limiter.reset()
    token = client.post("/auth/guest").json()["access_token"]
    problem_id = client.get("/problems/", headers=_auth(token)).json()[0]["id"]
    session_id = client.post(
        "/sessions/", json={"problem_id": problem_id}, headers=_auth(token)
    ).json()["id"]
    answer_id = client.post(
        f"/sessions/{session_id}/answers",
        json={"user_answer": "제 답안입니다.", "status": "submitted"},
        headers=_auth(token),
    ).json()["answer_id"]
    return token, session_id, answer_id


def _meet(monkeypatch, cls, name):
    """두 스레드가 ``cls.name``을 모두 지난 뒤에야 각자 진행하게 한다."""
    barrier = threading.Barrier(2, timeout=5)
    original = getattr(cls, name)
    met = threading.local()

    def synced(self, *args, **kwargs):
        if name == "create":
            barrier.wait()
            return original(self, *args, **kwargs)
        found = original(self, *args, **kwargs)
        if not getattr(met, "done", False):
            met.done = True
            barrier.wait()
        return found

    monkeypatch.setattr(cls, name, synced)


def test_simultaneous_grading_keeps_one_result(client, answer, monkeypatch):
    token, session_id, answer_id = answer
    _meet(monkeypatch, CRUDAnalysisResult, "get_by_answer")

    with ThreadPoolExecutor(2) as pool:
        saved = list(
            pool.map(
                lambda comment: save_grading_new_session(
                    UUID(answer_id), _result(comment)
                ),
                ["첫째", "둘째"],
            )
        )

    assert saved[0].id == saved[1].id
    with Session(db_engine) as db:
        rows = db.exec(
            select(AnalysisResults).where(AnalysisResults.answer_id == UUID(answer_id))
        ).all()
    assert len(rows) == 1
    response = client.delete(
        f"/sessions/{session_id}/answers/{answer_id}", headers=_auth(token)
    )
    assert response.status_code == 204


def test_two_tutor_windows_share_one_chat(client, answer, monkeypatch):
    user_id = UUID(client.get("/auth/me", headers=_auth(answer[0])).json()["id"])
    saved = save_grading_new_session(UUID(answer[2]), _result("좋아요"))
    _meet(monkeypatch, CRUDChatSession, "create")

    with ThreadPoolExecutor(2) as pool:
        chats = list(
            pool.map(lambda _: tutor_chat.open_chat(user_id, saved.id), range(2))
        )

    assert chats[0].chat_id == chats[1].chat_id
    with Session(db_engine) as db:
        rows = db.exec(
            select(ChatSessions).where(ChatSessions.result_id == saved.id)
        ).all()
    assert len(rows) == 1


def test_migration_merges_duplicates_and_keeps_messages(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as connection:
        command.upgrade(_alembic_config(connection), "0003")

    ids = {
        name: uuid4().hex
        for name in ("user", "problem", "session", "answer", "old", "new", "c1", "c2")
    }

    def insert(connection, table, **values):
        columns = ", ".join(values)
        marks = ", ".join(f":{key}" for key in values)
        connection.execute(
            text(f"INSERT INTO {table} ({columns}) VALUES ({marks})"), values
        )

    early, late = "2026-12-01 10:00:00.000000", "2026-12-02 10:00:00.000000"
    with engine.begin() as connection:
        insert(
            connection,
            "users",
            id=ids["user"],
            user_name="u",
            is_guest=True,
            created_at=early,
        )
        insert(
            connection,
            "problems",
            id=ids["problem"],
            title="t",
            content="c",
            created_by_user=False,
        )
        insert(
            connection,
            "analysis_sessions",
            id=ids["session"],
            user_id=ids["user"],
            problem_id=ids["problem"],
            created_at=early,
        )
        insert(
            connection,
            "user_answers",
            id=ids["answer"],
            session_id=ids["session"],
            user_answer="답",
            status="SUBMITTED",
            name="1회차",
            created_at=early,
        )
        for name, created_at in (("old", early), ("new", late)):
            insert(
                connection,
                "analysis_results",
                id=ids[name],
                answer_id=ids["answer"],
                grammar_result="{}",
                criteria_scores="[]",
                overall_comment=name,
                created_at=created_at,
            )
        for chat, result in (("c1", "old"), ("c2", "new")):
            insert(
                connection,
                "chat_sessions",
                id=ids[chat],
                result_id=ids[result],
                created_at=early if chat == "c1" else late,
            )
            insert(
                connection,
                "chat_messages",
                id=uuid4().hex,
                chat_id=ids[chat],
                role="USER",
                content=f"질문 {chat}",
                created_at=early,
            )

    upgrade_to_head(engine)
    upgrade_to_head(engine)

    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
        assert connection.execute(
            text("SELECT overall_comment FROM analysis_results")
        ).all() == [("new",)]
        assert connection.execute(
            text("SELECT id, result_id FROM chat_sessions")
        ).all() == [(ids["c2"], ids["new"])]
        messages = connection.execute(
            text("SELECT chat_id, content FROM chat_messages ORDER BY content")
        ).all()
        assert messages == [(ids["c2"], "질문 c1"), (ids["c2"], "질문 c2")]
    with pytest.raises(IntegrityError), engine.begin() as connection:
        insert(
            connection,
            "chat_sessions",
            id=uuid4().hex,
            result_id=ids["new"],
            created_at=late,
        )


def test_db_from_before_alembic_upgrades(tmp_path):
    """Alembic 도입 전 DB: 이후 리비전이 만드는 테이블을 미리 만들면 업그레이드가 멈춘다."""
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    old_tables = ("users", "problems", "rubrics", "analysis_sessions", "user_answers")
    with engine.begin() as connection:
        SQLModel.metadata.create_all(
            connection, tables=[SQLModel.metadata.tables[name] for name in old_tables]
        )

    upgrade_to_head(engine)

    inspector = inspect(engine)
    assert set(SQLModel.metadata.tables) <= set(inspector.get_table_names())
    for table, name in (
        ("analysis_results", "uq_analysis_results_answer"),
        ("chat_sessions", "uq_chat_sessions_result"),
    ):
        names = [c["name"] for c in inspector.get_unique_constraints(table)]
        assert names == [name]
