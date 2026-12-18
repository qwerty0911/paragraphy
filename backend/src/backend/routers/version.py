"""배포 버전 조회 API.

- ``GET /version``: 지금 떠 있는 백엔드 이미지의 버전·커밋·빌드 시각.

값은 CD(``.github/workflows/deploy.yml``)가 이미지를 빌드할 때 build arg로 넣는다
(``APP_VERSION``, ``GIT_COMMIT``, ``BUILD_TIME``). 로컬 개발처럼 값이 없으면 ``null``.
프론트 사이드바에 보이는 버전과 이 응답을 비교하면 프론트·백엔드가 같은 배포인지 확인할 수 있다.
"""

import os

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["version"])


class VersionInfo(BaseModel):
    version: str | None
    commit: str | None
    commit_short: str | None
    build_time: str | None


def _env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


@router.get("/version", response_model=VersionInfo)
def get_version() -> VersionInfo:
    commit = _env("GIT_COMMIT")
    return VersionInfo(
        version=_env("APP_VERSION"),
        commit=commit,
        commit_short=commit[:7] if commit else None,
        build_time=_env("BUILD_TIME"),
    )
