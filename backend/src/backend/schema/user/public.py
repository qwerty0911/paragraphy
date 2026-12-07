from datetime import datetime
from uuid import UUID

from backend.orm.models import UserBase


class UserPublic(UserBase):
    id: UUID
    created_at: datetime
    is_guest: bool = False
