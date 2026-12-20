"""에이전트가 백엔드에 알리는 실패.

백엔드는 이 두 가지를 HTTP 응답으로 바꾼다(``backend/server.py``). 예전 호출부가
``ValueError``로 잡고 있어서 그 하위 클래스로 둔다.
"""


class AgentError(ValueError):
    """결과를 만들지 못했다. 메시지에 내부 오류가 섞일 수 있어 로그로만 남긴다."""


class InputBlockedError(AgentError):
    """입력 가드레일이 막았다. 메시지는 사용자에게 보여 줄 이유다."""
