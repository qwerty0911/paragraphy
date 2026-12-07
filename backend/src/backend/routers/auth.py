import base64
from email.utils import parseaddr
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from backend.depends import AuthDep, UserDBDep, UserUUIDDep
from backend.schema.user.input import UserCreate, UserUpdate
from backend.schema.user.public import UserPublic

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
)


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"]


@router.post("/login")
async def get_login_token(
    payload: Annotated[OAuth2PasswordRequestForm, Depends()],
    user_db: UserDBDep,
) -> Token:
    found_user = user_db.get_name(payload.username)
    if found_user is None:
        user_db.create(UserCreate(user_name=payload.username))
    token = base64.b64encode(payload.username.encode("utf-8")).decode("utf-8")
    return Token(access_token=token, token_type="bearer")


@router.get("/my")
async def my(user: AuthDep) -> str:
    return user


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
