"""Google 소셜 로그인(OAuth 2.0 Authorization Code Flow + PKCE).

제공자 설정을 `PROVIDERS` 표로 분리해 두어 다른 제공자도 같은 방식으로 추가할 수 있다.

흐름
1. 브라우저가 `/auth/oauth/{provider}/login` 으로 이동하면 state(CSRF 방지)와
   PKCE verifier를 만들어 서명된 HttpOnly 쿠키에 담고 제공자 동의 화면으로 보낸다.
2. 제공자가 `/auth/oauth/{provider}/callback?code&state` 로 돌려보내면 쿠키의 state와
   비교한 뒤, 서버끼리 code를 access token으로 바꾸고 사용자 정보를 받아온다.
3. 사용자를 찾거나 만든 뒤 JWT를 URL에 직접 싣지 않고, 60초짜리 일회용 교환 코드만
   담아 프런트엔드로 리다이렉트한다. 프런트엔드는 `POST /auth/oauth/exchange` 로
   교환 코드를 JWT로 바꾼다. (토큰이 브라우저 기록·Referer·로그에 남지 않게 하기 위함)

클라이언트 시크릿과 콜백 주소는 모두 환경변수로 설정한다. 데모 주소가 바뀌어도
`OAUTH_REDIRECT_BASE_URL`, `FRONTEND_URL` 만 바꾸면 된다.
"""

import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from jwt.exceptions import InvalidTokenError

from backend import security

logger = logging.getLogger(__name__)

STATE_COOKIE = "paragraphy_oauth_state"
STATE_TTL_SECONDS = 600
EXCHANGE_CODE_TTL_SECONDS = 60
HTTP_TIMEOUT = httpx.Timeout(10.0)


class OAuthError(Exception):
    """프런트엔드에 `?error=<code>` 로 전달되는 실패."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    authorize_url: str
    token_url: str
    scope: str
    use_pkce: bool

    @property
    def env_prefix(self) -> str:
        return f"OAUTH_{self.name.upper()}"

    @property
    def client_id(self) -> str:
        return os.getenv(f"{self.env_prefix}_CLIENT_ID", "").strip()

    @property
    def client_secret(self) -> str:
        return os.getenv(f"{self.env_prefix}_CLIENT_SECRET", "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)


PROVIDERS: dict[str, ProviderConfig] = {
    "google": ProviderConfig(
        name="google",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scope="openid email profile",
        use_pkce=True,
    ),
}


@dataclass(frozen=True)
class OAuthProfile:
    provider: str
    provider_user_id: str
    email: str | None
    username_hint: str


def enabled_providers() -> list[str]:
    return [name for name, config in PROVIDERS.items() if config.enabled]


def get_provider(name: str) -> ProviderConfig | None:
    config = PROVIDERS.get(name)
    return config if config is not None and config.enabled else None


# ---------------------------------------------------------------------------
# 주소 설정
# ---------------------------------------------------------------------------


def _strip(url: str) -> str:
    return url.strip().rstrip("/")


def redirect_base_url() -> str:
    """브라우저가 보는 API 주소. Vite 프록시를 쓰면 `<프런트 주소>/api`."""
    return _strip(os.getenv("OAUTH_REDIRECT_BASE_URL", "http://localhost:5173/api"))


def frontend_url() -> str:
    return _strip(os.getenv("FRONTEND_URL", "http://localhost:5173"))


def callback_url(provider: str) -> str:
    return f"{redirect_base_url()}/auth/oauth/{provider}/callback"


def frontend_callback_url(**params: str) -> str:
    return f"{frontend_url()}/oauth/callback?{urlencode(params)}"


def cookie_secure() -> bool:
    return redirect_base_url().startswith("https://")


# ---------------------------------------------------------------------------
# state / PKCE
# ---------------------------------------------------------------------------


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorization(provider: ProviderConfig) -> tuple[str, str]:
    """(제공자 동의 화면 URL, state 쿠키 값)을 돌려준다."""
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64) if provider.use_pkce else None

    params = {
        "client_id": provider.client_id,
        "redirect_uri": callback_url(provider.name),
        "response_type": "code",
        "scope": provider.scope,
        "state": state,
    }
    if verifier is not None:
        params["code_challenge"] = _pkce_challenge(verifier)
        params["code_challenge_method"] = "S256"
    if provider.name == "google":
        params["prompt"] = "select_account"

    now = datetime.now(UTC)
    cookie = jwt.encode(
        {
            "typ": "oauth_state",
            "provider": provider.name,
            "state": state,
            "verifier": verifier,
            "iat": now,
            "exp": now + timedelta(seconds=STATE_TTL_SECONDS),
        },
        security.SECRET_KEY,
        algorithm=security.ALGORITHM,
    )
    return f"{provider.authorize_url}?{urlencode(params)}", cookie


def verify_state(cookie: str | None, provider: str, state: str | None) -> str | None:
    """쿠키와 쿼리의 state가 일치하면 PKCE verifier(없으면 None)를 돌려준다."""
    if not cookie or not state:
        raise OAuthError("invalid_state")
    try:
        payload = jwt.decode(
            cookie, security.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
    except InvalidTokenError as exc:
        raise OAuthError("invalid_state") from exc
    if (
        payload.get("typ") != "oauth_state"
        or payload.get("provider") != provider
        or not secrets.compare_digest(str(payload.get("state", "")), state)
    ):
        raise OAuthError("invalid_state")
    return payload.get("verifier")


# ---------------------------------------------------------------------------
# 제공자 API 호출
# ---------------------------------------------------------------------------


async def _exchange_code(
    client: httpx.AsyncClient,
    provider: ProviderConfig,
    code: str,
    verifier: str | None,
) -> str:
    data = {
        "client_id": provider.client_id,
        "client_secret": provider.client_secret,
        "code": code,
        "redirect_uri": callback_url(provider.name),
        "grant_type": "authorization_code",
    }
    if verifier is not None:
        data["code_verifier"] = verifier
    response = await client.post(
        provider.token_url, data=data, headers={"Accept": "application/json"}
    )
    body = response.json() if response.content else {}
    token = body.get("access_token") if isinstance(body, dict) else None
    if response.status_code != 200 or not token:
        logger.warning(
            "OAuth token exchange failed: provider=%s status=%s error=%s",
            provider.name,
            response.status_code,
            body.get("error") if isinstance(body, dict) else None,
        )
        raise OAuthError("provider_error")
    return token


async def _google_profile(client: httpx.AsyncClient, token: str) -> OAuthProfile:
    response = await client.get(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {token}"},
    )
    if response.status_code != 200:
        raise OAuthError("provider_error")
    info = response.json()
    email = info.get("email") if info.get("email_verified") else None
    hint = (email or "").split("@")[0] or info.get("name") or "google"
    return OAuthProfile("google", str(info["sub"]), email, hint)


async def fetch_profile(
    provider: ProviderConfig, code: str, verifier: str | None
) -> OAuthProfile:
    """인가 코드를 토큰으로 바꾸고 사용자 프로필을 가져온다."""
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            token = await _exchange_code(client, provider, code, verifier)
            return await _google_profile(client, token)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("OAuth provider call failed: %s", exc)
        raise OAuthError("provider_error") from exc


# ---------------------------------------------------------------------------
# 일회용 교환 코드
# ---------------------------------------------------------------------------


class ExchangeCodeStore:
    """콜백 → 프런트엔드 사이에서 JWT 대신 넘기는 60초짜리 일회용 코드.

    security.RateLimiter와 마찬가지로 단일 프로세스(uvicorn --workers 1) 기준의 메모리 저장소다.
    """

    def __init__(self, ttl_seconds: float):
        self.ttl = ttl_seconds
        self._codes: dict[str, tuple[UUID, float]] = {}
        self._lock = threading.Lock()

    def issue(self, user_id: UUID) -> str:
        code = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            self._codes = {
                key: value for key, value in self._codes.items() if value[1] > now
            }
            self._codes[code] = (user_id, now + self.ttl)
        return code

    def redeem(self, code: str) -> UUID | None:
        with self._lock:
            entry = self._codes.pop(code, None)
        if entry is None or entry[1] <= time.monotonic():
            return None
        return entry[0]


exchange_codes = ExchangeCodeStore(EXCHANGE_CODE_TTL_SECONDS)
