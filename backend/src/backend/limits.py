"""사용자 입력 길이 상한.

답안·문제·질문은 그대로 LLM 입력이 된다. 일일 토큰 한도는 요청이 끝난 뒤에 집계되므로,
요청 하나가 쓸 수 있는 토큰은 여기서 막는다. 화면의 안내는
``frontend/src/utils/limits.js``에 같은 값으로 둔다.
"""

from fastapi import HTTPException, status

ANSWER_MAX_LENGTH = 10_000
PROBLEM_CONTENT_MAX_LENGTH = 20_000
MODEL_ANSWER_MAX_LENGTH = 10_000
RUBRIC_MAX_COUNT = 20
RUBRIC_DESCRIPTION_MAX_LENGTH = 2_000
KEYWORD_MAX_LENGTH = 200
TUTOR_MESSAGE_MAX_LENGTH = 2_000


def ensure_gradable_length(user_answer: str) -> None:
    """상한이 생기기 전에 저장된 긴 답안이 채점으로 넘어가지 않게 한다."""
    if len(user_answer) > ANSWER_MAX_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"답안은 {ANSWER_MAX_LENGTH:,}자까지 채점할 수 있어요.",
        )
