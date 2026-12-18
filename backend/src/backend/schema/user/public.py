from datetime import datetime
from uuid import UUID

from backend.orm.models import UserBase


class UserPublic(UserBase):
    id: UUID
    created_at: datetime
    is_guest: bool = False
    # 관리자 메뉴를 보일지. 실제 권한 검사는 /admin API가 요청마다 따로 한다.
    is_admin: bool = False
