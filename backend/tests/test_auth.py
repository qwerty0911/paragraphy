import base64

import pytest

from backend import security


@pytest.fixture(autouse=True)
def _reset_limiters():
    for limiter in (
        security.login_limiter,
        security.signup_limiter,
        security.guest_ai_limiter,
    ):
        limiter.reset()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _signup(client, name: str, password: str = "correct-horse-1"):
    return client.post("/auth/signup", json={"user_name": name, "password": password})


def test_signup_then_login_with_password(client):
    assert _signup(client, "alice").status_code == 201

    ok = client.post(
        "/auth/login", data={"username": "alice", "password": "correct-horse-1"}
    )
    assert ok.status_code == 200
    me = client.get("/auth/me", headers=_auth(ok.json()["access_token"]))
    assert me.json()["user_name"] == "alice"


def test_wrong_password_and_unknown_user_are_rejected(client):
    _signup(client, "bob")
    wrong = client.post("/auth/login", data={"username": "bob", "password": "nope"})
    unknown = client.post(
        "/auth/login", data={"username": "nobody", "password": "whatever"}
    )
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    # 같은 메시지로 응답해 아이디 존재 여부를 드러내지 않는다.
    assert wrong.json() == unknown.json()


def test_login_no_longer_auto_creates_users(client):
    response = client.post(
        "/auth/login", data={"username": "ghost-user", "password": "x"}
    )
    assert response.status_code == 401


def test_duplicate_and_short_password_signup(client):
    _signup(client, "carol")
    assert _signup(client, "carol").status_code == 409
    assert _signup(client, "dave", password="short").status_code == 422


def test_legacy_base64_token_is_rejected(client):
    """예전 방식(사용자명 base64) 토큰으로는 더 이상 다른 사람 행세를 할 수 없다."""
    _signup(client, "erin")
    forged = base64.b64encode(b"erin").decode()
    assert client.get("/auth/me", headers=_auth(forged)).status_code == 401


def test_tampered_jwt_is_rejected(client):
    token = _signup(client, "frank").json()["access_token"]
    header, payload, signature = token.split(".")
    tampered = f"{header}.{payload}.{signature[::-1]}"
    assert client.get("/auth/me", headers=_auth(tampered)).status_code == 401


def test_guest_login_and_restrictions(client):
    response = client.post("/auth/guest")
    assert response.status_code == 201
    body = response.json()
    assert body["is_guest"] is True
    token = body["access_token"]

    assert client.get("/problems/", headers=_auth(token)).status_code == 200
    # 게스트는 이메일을 등록할 수 없다(주간 리포트 메일 악용 방지).
    patched = client.patch(
        "/auth/me", json={"email": "someone@example.com"}, headers=_auth(token)
    )
    assert patched.status_code == 403
    # 게스트 계정에는 비밀번호가 없어서 아이디로 로그인할 수 없다.
    login = client.post(
        "/auth/login", data={"username": body["user_name"], "password": ""}
    )
    assert login.status_code in (401, 422)


def test_guest_ai_quota(client, monkeypatch):
    monkeypatch.setattr(security.guest_ai_limiter, "limit", 2)
    token = client.post("/auth/guest").json()["access_token"]
    me = client.get("/auth/me", headers=_auth(token)).json()

    from backend.depends import check_guest_ai_quota
    from backend.orm.crud import CRUDUser
    from backend.orm.session import get_session

    session = next(get_session())
    user_db = CRUDUser(session)
    from uuid import UUID

    user_id = UUID(me["id"])
    check_guest_ai_quota(user_db, user_id)
    check_guest_ai_quota(user_db, user_id)
    with pytest.raises(Exception) as exc:
        check_guest_ai_quota(user_db, user_id)
    assert getattr(exc.value, "status_code", None) == 429


def test_login_rate_limit(client, monkeypatch):
    monkeypatch.setattr(security.login_limiter, "limit", 3)
    codes = [
        client.post("/auth/login", data={"username": "x", "password": "y"}).status_code
        for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]


def test_deploy_webhook_disabled_without_secret(client):
    assert client.post("/webhook/deploy").status_code == 404
