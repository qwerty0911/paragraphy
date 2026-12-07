from pydantic import BaseModel, Field

from backend.orm.models import UserBase


class UserCreate(UserBase): ...


class UserUpdate(BaseModel):
    user_name: str | None = None
    email: str | None = Field(default=None, max_length=320)
