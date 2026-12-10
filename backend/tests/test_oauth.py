from urllib.parse import parse_qs, urlparse

import pytest

from backend import oauth, security


@pytest.fixture(autouse=True)
def _oauth_env(monkeypatch):
    monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_ID", "google-id")
    monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_SECRET", "google-secret")
    monkeypatch.setenv("OAUTH_REDIRECT_BASE_URL", "http://testserver/api")
    monkeypatch.setenv("FRONTEND_URL", "http://front.test")
    for limiter in (security.login_limiter, security.signup_limiter):
        limiter.reset()


def _fake_profile(monkeypatch, profile: oauth.OAuthProfile):
    seen = {}

    async def fake_fetch(provider, code, verifier):
        seen.update(provider=provider.name, code=code, verifier=verifier)
        return profile

    monkeypatch.setattr(oauth, "fetch_profile", fake_fetch)
    return seen


def _start_login(client):
    response = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers["location"]).query)
    return query, response.cookies.get(oauth.STATE_COOKIE)


def _callback(client, state, cookie, code="auth-code"):
    client.cookies.clear()
    if cookie:
        client.cookies.set(oauth.STATE_COOKIE, cookie)
    response = client.get(
        "/auth/oauth/google/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )
    client.cookies.clear()
    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == (
        "http://front.test/oauth/callback"
    )
    return parse_qs(location.query)


def test_only_configured_providers_are_listed(client):
    assert client.get("/auth/oauth/providers").json() == {"providers": ["google"]}
    response = client.get("/auth/oauth/kakao/login", follow_redirects=False)
    assert response.status_code == 404


def test_login_redirects_with_state_and_pkce(client):
    query, cookie = _start_login(client)
    assert query["client_id"] == ["google-id"]
    assert query["redirect_uri"] == ["http://testserver/api/auth/oauth/google/callback"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"][0] and cookie


def test_full_flow_creates_user_once_and_exchange_is_single_use(client, monkeypatch):
    seen = _fake_profile(
        monkeypatch,
        oauth.OAuthProfile("google", "sub-123", "minji@example.com", "minji"),
    )

    query, cookie = _start_login(client)
    result = _callback(client, query["state"][0], cookie)
    assert seen["verifier"]  # PKCE verifier가 쿠키에서 복원된다.

    exchange = client.post("/auth/oauth/exchange", json={"code": result["code"][0]})
    assert exchange.status_code == 200
    token = exchange.json()
    assert token["user_name"] == "minji" and token["is_guest"] is False

    me = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {token['access_token']}"}
    )
    assert me.json()["email"] == "minji@example.com"

    # 같은 교환 코드는 두 번 쓸 수 없다.
    again = client.post("/auth/oauth/exchange", json={"code": result["code"][0]})
    assert again.status_code == 401

    # 다시 로그인하면 같은 사용자로 들어온다.
    query, cookie = _start_login(client)
    result = _callback(client, query["state"][0], cookie)
    second = client.post("/auth/oauth/exchange", json={"code": result["code"][0]})
    assert second.json()["user_name"] == "minji"


def test_state_mismatch_or_missing_cookie_is_rejected(client, monkeypatch):
    _fake_profile(monkeypatch, oauth.OAuthProfile("google", "sub-x", None, "x"))
    query, cookie = _start_login(client)

    assert _callback(client, "forged-state", cookie) == {"error": ["invalid_state"]}
    assert _callback(client, query["state"][0], None) == {"error": ["invalid_state"]}


def test_username_collision_gets_suffix(client, monkeypatch):
    names = []
    for sub in ("sub-t1", "sub-t2"):
        _fake_profile(monkeypatch, oauth.OAuthProfile("google", sub, None, "taken"))
        query, cookie = _start_login(client)
        result = _callback(client, query["state"][0], cookie)
        token = client.post("/auth/oauth/exchange", json={"code": result["code"][0]})
        names.append(token.json()["user_name"])
    assert names[0] == "taken"
    assert names[1].startswith("taken-")


def test_provider_cancel_redirects_with_error(client):
    response = client.get(
        "/auth/oauth/google/callback",
        params={"error": "access_denied"},
        follow_redirects=False,
    )
    assert "error=access_denied" in response.headers["location"]
