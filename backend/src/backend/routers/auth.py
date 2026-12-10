import re
import secrets
from email.utils import parseaddr
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlmodel import select

from backend import oauth, security
from backend.depends import UserDBDep, UserUUIDDep
from backend.orm.models import OAuthAccounts, Users
from backend.schema.user.input import UserUpdate
from backend.schema.user.public import UserPublic

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
)

USERNAME_PATTERN = re.compile(r"^[0-9A-Za-z가-힣_.-]{2,30}$")


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"]
    user_name: str
    is_guest: bool


class SignupRequest(BaseModel):
    user_name: str = Field(min_length=2, max_length=30)
    password: str = Field(min_length=8, max_length=128)


def _issue_token(user: Users) -> Token:
    return Token(
        access_token=security.create_access_token(user.id, is_guest=user.is_guest),
        token_type="bearer",
        user_name=user.user_name,
        is_guest=user.is_guest,
    )


def _too_many_requests() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="요청이 너무 많아요. 잠시 후 다시 시도해 주세요.",
    )


def _save(user_db: UserDBDep, user: Users) -> Users:
    user_db.session.add(user)
    user_db.session.commit()
    user_db.session.refresh(user)
    return user


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, user_db: UserDBDep) -> Token:
    if not security.signup_limiter.hit(security.client_ip(request)):
        raise _too_many_requests()

    user_name = payload.user_name.strip()
    if not USERNAME_PATTERN.fullmatch(user_name) or user_name.startswith("guest-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="아이디는 2~30자의 한글, 영문, 숫자, _ . - 만 쓸 수 있어요.",
        )
    if user_db.get_name(user_name) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이미 사용 중인 아이디예요.",
        )

    user = _save(
        user_db,
        Users(
            user_name=user_name,
            password_hash=security.hash_password(payload.password),
        ),
    )
    return _issue_token(user)


@router.post("/login")
def login(
    payload: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    user_db: UserDBDep,
) -> Token:
    if not security.login_limiter.hit(security.client_ip(request)):
        raise _too_many_requests()

    user = user_db.get_name(payload.username.strip())
    hashed = user.password_hash if user is not None and not user.is_guest else None
    if not security.verify_password(payload.password, hashed):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="아이디 또는 비밀번호가 올바르지 않아요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _issue_token(user)


@router.post("/guest", status_code=status.HTTP_201_CREATED)
def guest_login(request: Request, user_db: UserDBDep) -> Token:
    """비밀번호 없이 둘러볼 수 있는 임시 계정을 만든다. AI 호출 횟수가 제한된다."""
    if not security.signup_limiter.hit(security.client_ip(request)):
        raise _too_many_requests()

    user = _save(
        user_db,
        Users(user_name=f"guest-{secrets.token_hex(4)}", is_guest=True),
    )
    return _issue_token(user)


class OAuthProviders(BaseModel):
    providers: list[str]


class OAuthExchangeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=128)


def _unique_user_name(user_db: UserDBDep, hint: str) -> str:
    """제공자 아이디/이메일 앞부분을 서비스 아이디 규칙에 맞게 다듬고 중복을 피한다."""
    base = re.sub(r"[^0-9A-Za-z가-힣_.-]", "", hint)[:24]
    if len(base) < 2 or base.startswith("guest-"):
        base = f"user-{base}"[:24]
    candidate = base
    while user_db.get_name(candidate) is not None:
        candidate = f"{base}-{secrets.token_hex(2)}"
    return candidate


def _find_or_create_oauth_user(
    user_db: UserDBDep, profile: oauth.OAuthProfile, request: Request
) -> Users:
    session = user_db.session
    account = session.exec(
        select(OAuthAccounts).where(
            OAuthAccounts.provider == profile.provider,
            OAuthAccounts.provider_user_id == profile.provider_user_id,
        )
    ).one_or_none()
    if account is not None:
        user = user_db.get(account.user_id)
        if user is not None:
            return user

    # 새 소셜 계정은 회원가입과 같은 IP 제한을 받는다.
    if not security.signup_limiter.hit(security.client_ip(request)):
        raise oauth.OAuthError("rate_limited")

    # 같은 이메일의 기존 계정이 있어도 자동으로 합치지 않는다(계정 탈취 방지).
    user = Users(
        user_name=_unique_user_name(user_db, profile.username_hint),
        email=profile.email,
    )
    session.add(user)
    session.flush()
    session.add(
        OAuthAccounts(
            user_id=user.id,
            provider=profile.provider,
            provider_user_id=profile.provider_user_id,
            email=profile.email,
        )
    )
    session.commit()
    session.refresh(user)
    return user


def _oauth_error_redirect(code: str) -> RedirectResponse:
    response = RedirectResponse(oauth.frontend_callback_url(error=code), 302)
    response.delete_cookie(oauth.STATE_COOKIE, path="/")
    return response


@router.get("/oauth/providers")
def oauth_providers() -> OAuthProviders:
    """서버에 클라이언트 ID/시크릿이 설정된 소셜 로그인 제공자 목록."""
    return OAuthProviders(providers=oauth.enabled_providers())


@router.get("/oauth/{provider}/login")
def oauth_login(provider: str, request: Request) -> RedirectResponse:
    config = oauth.get_provider(provider)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="지원하지 않거나 설정되지 않은 로그인 방식이에요.",
        )
    if not security.login_limiter.hit(security.client_ip(request)):
        return _oauth_error_redirect("rate_limited")

    authorize_url, state_cookie = oauth.build_authorization(config)
    response = RedirectResponse(authorize_url, status_code=302)
    response.set_cookie(
        oauth.STATE_COOKIE,
        state_cookie,
        max_age=oauth.STATE_TTL_SECONDS,
        path="/",
        httponly=True,
        secure=oauth.cookie_secure(),
        # 제공자에서 돌아오는 최상위 GET 이동에는 Lax 쿠키가 실린다.
        samesite="lax",
    )
    return response


@router.get("/oauth/{provider}/callback")
async def oauth_callback(
    provider: str,
    request: Request,
    user_db: UserDBDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    config = oauth.get_provider(provider)
    if config is None:
        return _oauth_error_redirect("provider_disabled")
    if error:
        # 사용자가 동의 화면에서 취소한 경우 등
        return _oauth_error_redirect(
            "access_denied" if error == "access_denied" else "provider_error"
        )
    try:
        verifier = oauth.verify_state(
            request.cookies.get(oauth.STATE_COOKIE), provider, state
        )
        if not code:
            raise oauth.OAuthError("provider_error")
        profile = await oauth.fetch_profile(config, code, verifier)
        user = _find_or_create_oauth_user(user_db, profile, request)
    except oauth.OAuthError as exc:
        return _oauth_error_redirect(exc.code)

    response = RedirectResponse(
        oauth.frontend_callback_url(code=oauth.exchange_codes.issue(user.id)), 302
    )
    response.delete_cookie(oauth.STATE_COOKIE, path="/")
    return response


@router.post("/oauth/exchange")
def oauth_exchange(payload: OAuthExchangeRequest, user_db: UserDBDep) -> Token:
    """콜백에서 받은 일회용 코드를 로그인 토큰으로 바꾼다."""
    user_id = oauth.exchange_codes.redeem(payload.code)
    user = user_db.get(user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="소셜 로그인이 만료되었어요. 다시 시도해 주세요.",
        )
    return _issue_token(user)


@router.get("/me", response_model=UserPublic)
def get_my_profile(user_id: UserUUIDDep, user_db: UserDBDep) -> UserPublic:
    user = user_db.get(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="사용자를 찾을 수 없습니다.",
        )
    return UserPublic.model_validate(user)


@router.patch("/me", response_model=UserPublic)
def update_my_profile(
    payload: UserUpdate,
    user_id: UserUUIDDep,
    user_db: UserDBDep,
) -> UserPublic:
    current = user_db.get(user_id)
    if current is not None and current.is_guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="게스트 계정은 프로필을 수정할 수 없어요.",
        )
    if payload.user_name is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="아이디는 변경할 수 없어요.",
        )
    if payload.email is not None:
        email = payload.email.strip()
        if email:
            _, parsed_address = parseaddr(email)
            if parsed_address != email or "@" not in parsed_address:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="유효한 이메일 주소를 입력하세요.",
                )
        payload = payload.model_copy(update={"email": email or None})

    user = user_db.update(user_id, payload)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="사용자를 찾을 수 없습니다.",
        )
    return UserPublic.model_validate(user)
