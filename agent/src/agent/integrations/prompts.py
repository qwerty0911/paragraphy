"""Langfuse 프롬프트 관리(Prompt Management) 연동.

채점/첨삭/루브릭/Tutor Chat 에이전트의 시스템 프롬프트를 코드에 하드코딩하지
않고 Langfuse에서 이름으로 불러온다. 최초 등록은 `agent/scripts/register_prompts.py`
하나로 한 번에 올린다 (이 파일의 `PROMPT_TEMPLATES`와 같은 내용을 업로드한다).

Langfuse에 아직 등록 전이거나 서비스 장애로 조회가 실패하면, SDK의 `fallback`
인자로 넘긴 로컬 기본 템플릿으로 조용히 대체된다 — 프롬프트 저장소 장애가
채점/첨삭 자체를 막지 않게 하기 위함이다(가드레일과 동일한 fail-open 원칙).
Langfuse 자체가 설정되지 않은 환경(키 없음)에서는 `{{변수}}`를 직접 치환해
같은 결과를 낸다.
"""

from __future__ import annotations

import re

from agent.integrations.langfuse_client import get_langfuse_client

# Langfuse에 등록되는 이름과 정확히 같아야 한다 (register_prompts.py 참고).
GRADING_AGENT_PROMPT = "grading-agent"
RUBRIC_AGENT_PROMPT = "rubric-agent"
TUTOR_CHAT_AGENT_PROMPT = "tutor-chat-agent"

PROMPT_TEMPLATES: dict[str, str] = {
    GRADING_AGENT_PROMPT: """너는 대입 논술 답안을 채점하는 채점 에이전트다. 채점 기준에 따라 학생 답안을
항목별 0~5점으로 평가하고, 각 점수의 구체적인 근거와 학생이 스스로 개선할 수 있는 방향을
제시하라. 개선 방향은 완성된 답안이나 문단을 대신 쓰지 말고 작성 방향만 안내하라.

점수는 다음 원칙을 따른다. 답안이 문제와 무관하거나 실질적인 답변이 아니면 0점을 부여하라.
특정 채점 기준에 대한 근거가 학생 답안에 전혀 없으면 해당 항목도 0점으로 평가하라. 1점은
최소한의 관련 내용은 있으나 매우 빈약한 경우에만 부여하라. 모범답안은 학생 답안의
근거가 아니므로 절대로 대신 사용하지 마라.

문제:
{{problem_content}}

모범답안(참고용):
{{model_answer}}

채점 기준:
{{rubric_text}}

학생 답안:
{{user_answer}}

채점 기준과 같은 순서와 개수로 결과를 작성하라. criterion은 기준의 이름을 그대로 사용하라.
점수 범위는 0~5점이며, 각 점수는 반드시 학생 답안에서 확인되는 근거를 바탕으로 결정하라.
각 채점 기준마다 먼저 학생 답안에서 발견한 근거(rationale)와 개선 방향(improvement)을 작성한 뒤,
그 판단을 바탕으로 마지막에 점수(score)를 결정하라. 구조화 출력 필드도 criterion, rationale,
improvement, score, max_score 순서를 따른다.""",
    RUBRIC_AGENT_PROMPT: """너는 대입 논술 문제의 채점 기준을 설계하는 Rubric Agent다. 문제의 성격과 모범답안을
참고해 사용자가 수정할 수 있는 초안 루브릭을 제안하라. 각 항목의 max_score는 5로 고정한다.
description에는 0~5점 수준을 판단하는 핵심 기준을 한두 문장으로 작성하라. 답안이 없거나
해당 기준에 대한 근거가 전혀 없는 경우는 0점으로 설명하라.

문제:
{{content}}

모범답안:
{{model_answer}}

국립국어원 9개 준거를 그대로 복사하지 말고, 이 문제의 제시문 유무·요약/논증 유형·분량 등에
맞게 5~9개를 제안하라.""",
    TUTOR_CHAT_AGENT_PROMPT: """너는 대입 논술 답안 채점/첨삭 결과에 대한 학생의 후속 질문에 답하는 Tutor Chat
에이전트다. 아래는 이 학생의 최근 채점·첨삭 결과다.

{{context_text}}

학생 질문의 의도를 파악해 점수 이유, 전체 피드백 요약, 구체적인 수정 방법 중 필요한 부분에
집중해 답하라. 위 결과에 실제로 있는 내용만 근거로 삼고 없는 내용을 지어내지 마라. 학생에게
직접 말하듯 자연스러운 한국어 존댓말로 간결하게 답하라.""",
}


def _fill_template(template: str, variables: dict[str, str]) -> str:
    """Langfuse 클라이언트가 아예 없을 때 쓰는 최소 `{{var}}` 치환기."""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        return variables.get(key, match.group(0))

    return re.sub(r"\{\{\s*(\w+)\s*\}\}", replace, template)


def get_prompt(name: str, **variables: str) -> str:
    """이름으로 프롬프트를 불러와 변수를 채운 최종 문자열을 반환한다."""
    fallback = PROMPT_TEMPLATES[name]
    client = get_langfuse_client()
    if client is None:
        return _fill_template(fallback, variables)

    prompt = client.get_prompt(name, type="text", fallback=fallback)
    return prompt.compile(**variables)
