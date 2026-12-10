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


def _guest(client) -> dict:
    response = client.post("/auth/guest")
    assert response.status_code == 201
    return response.json()


def test_password_signup_and_login_are_removed(client):
    """아이디/비밀번호 가입은 없애고 Google·게스트 로그인만 남겼다."""
    signup = client.post(
        "/auth/signup", json={"user_name": "alice", "password": "correct-horse-1"}
    )
    login = client.post("/auth/login", data={"username": "alice", "password": "x"})
    assert signup.status_code in (404, 405)
    assert login.status_code in (404, 405)


def test_missing_token_is_rejected(client):
    assert client.get("/auth/me").status_code == 401


def test_legacy_base64_token_is_rejected(client):
    """예전 방식(사용자명 base64) 토큰으로는 더 이상 다른 사람 행세를 할 수 없다."""
    name = _guest(client)["user_name"]
    forged = base64.b64encode(name.encode()).decode()
    assert client.get("/auth/me", headers=_auth(forged)).status_code == 401


def test_tampered_jwt_is_rejected(client):
    token = _guest(client)["access_token"]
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


def test_guest_creation_rate_limit(client, monkeypatch):
    monkeypatch.setattr(security.signup_limiter, "limit", 2)
    codes = [client.post("/auth/guest").status_code for _ in range(3)]
    assert codes == [201, 201, 429]


def test_deploy_webhook_disabled_without_secret(client):
    assert client.post("/webhook/deploy").status_code == 404
