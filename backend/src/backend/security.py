"""인증과 남용 방지에 쓰이는 공용 도구.

- 비밀번호: pwdlib의 권장 설정(argon2id)으로 해시한다.
- 토큰: HS256 서명 JWT. `sub`에는 사용자 UUID를 담는다.
- 속도 제한: 단일 프로세스(uvicorn --workers 1) 기준의 메모리 슬라이딩 윈도.
"""

import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from fastapi import Request
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"


def _load_secret_key() -> str:
    key = os.getenv("JWT_SECRET_KEY", "").strip()
    if key:
        return key
    logger.warning(
        "JWT_SECRET_KEY가 설정되지 않아 임시 키를 생성합니다. "
        "서버를 재시작하면 기존 로그인 토큰이 모두 무효가 됩니다."
    )
    return secrets.token_hex(32)


SECRET_KEY = _load_secret_key()
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))

password_hash = PasswordHash.recommended()
# 존재하지 않는 사용자로 로그인할 때도 같은 시간만큼 해시를 검증해
# 응답 시간 차이로 아이디 존재 여부가 드러나지 않게 한다.
_DUMMY_HASH = password_hash.hash("paragraphy-dummy-password")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if hashed is None:
        password_hash.verify(password, _DUMMY_HASH)
        return False
    return password_hash.verify(password, hashed)


def create_access_token(user_id: UUID, *, is_guest: bool = False) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "guest": is_guest,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> UUID | None:
    """서명과 만료를 검증하고 사용자 UUID를 돌려준다. 실패하면 None."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return UUID(payload["sub"])
    except InvalidTokenError, KeyError, ValueError, TypeError:
        return None


class RateLimiter:
    """키별로 `window_seconds` 안에 최대 `limit`번까지 허용한다."""

    def __init__(self, limit: int, window_seconds: float):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            while bucket and now - bucket[0] >= self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


GUEST_AI_DAILY_LIMIT = _env_int("GUEST_AI_DAILY_LIMIT", 15)

# 같은 IP에서 로그인 시도는 분당 10회까지(무차별 대입 방지).
login_limiter = RateLimiter(limit=10, window_seconds=60)
# 회원가입·게스트 계정 생성은 IP당 시간당 10개까지.
signup_limiter = RateLimiter(limit=10, window_seconds=3600)
# 게스트의 AI 호출(채점, 튜터 대화, 문제 추천 등)은 계정당 24시간에 N회까지.
guest_ai_limiter = RateLimiter(limit=GUEST_AI_DAILY_LIMIT, window_seconds=86400)


def client_ip(request: Request) -> str:
    """Cloudflare Tunnel 뒤에서는 CF-Connecting-IP가 실제 접속자 IP다."""
    for header in ("cf-connecting-ip", "x-forwarded-for"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
