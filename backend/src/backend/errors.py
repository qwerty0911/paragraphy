"""사용자에게 보여 줄 오류 문구.

예외 문구에는 모델·서버 주소 같은 내부 정보가 섞일 수 있다. 응답에는 사용자에게 보이려고
쓴 문구만 싣고, 나머지는 로그에만 남긴다.
"""

from shared.errors import InputBlockedError


class UserFacingError(Exception):
    """메시지를 사용자에게 그대로 보여 줘도 되는 실패."""


GRADING_FAILED = "채점하지 못했어요. 잠시 후 다시 시도해 주세요."
TUTOR_FAILED = "답변을 만들지 못했어요. 잠시 후 다시 시도해 주세요."


def public_detail(exc: BaseException, fallback: str) -> str:
    if isinstance(exc, (InputBlockedError, UserFacingError)):
        return str(exc)
    return fallback
