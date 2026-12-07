import re
import secrets
from email.utils import parseaddr
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from backend import security
from backend.depends import UserDBDep, UserUUIDDep
from backend.orm.models import Users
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
