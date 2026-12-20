"""에이전트 패키지의 환경 설정.

실제 모델 SDK나 FastAPI 설정을 그래프 코드에서 직접 참조하지 않도록 한다.
OpenAI 호환 게이트웨이를 사용하므로 provider는 항상 ``openai``로 고정한다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 실행 위치에 따라 .env를 찾지 못하는 일을 줄인다. 값은 환경 변수가 우선한다.
load_dotenv()
_PACKAGE_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_PACKAGE_ROOT / ".env")
load_dotenv(_PACKAGE_ROOT.parent / ".env")


@dataclass(frozen=True, slots=True)
class AgentSettings:
    ai_cloud_api_key: str | None
    ai_cloud_base_url: str | None
    ai_cloud_model: str
    ai_cloud_grading_temperature: float | None
    ai_cloud_grading_replicas: int
    ai_cloud_max_tokens: int | None
    ai_cloud_streaming: bool
    langfuse_public_key: str | None
    langfuse_secret_key: str | None
    langfuse_base_url: str | None
    # 입력 가드레일을 맞춤법·채점과 동시에 돌린다(기본 true). 차단되면 채점 결과는 버린다.
    ai_grading_parallel_guardrail: bool = True
    # 가드레일(분류 작업)에만 쓸 더 싼 모델·추론 강도. 비우면 기본 모델·기본값.
    ai_cloud_guardrail_model: str | None = None
    ai_cloud_guardrail_reasoning_effort: str | None = None
    # 채점 복제본을 이만큼(ms) 간격을 두고 보낸다. 첫 복제본이 프롬프트를 읽는 동안
    # 나머지를 기다리게 해서 공급자 프롬프트 캐시를 맞힌다. 0이면 동시에 보낸다.
    ai_grading_replica_stagger_ms: int = 0
    # OpenAI prompt_cache_key를 보낼지. 같은 문제의 채점을 같은 캐시 서버로 보내 적중률을
    # 높인다. 모르는 파라미터를 거부하는 게이트웨이가 있어서 기본은 api.openai.com일 때만.
    ai_cloud_prompt_cache_key: bool = False
    # 응답이 이만큼(초) 오지 않으면 끊는다. 스트리밍이면 조각 사이 간격 기준이다.
    ai_cloud_timeout_seconds: float = 60
    bareun_timeout_seconds: float = 20


def _seconds(name: str, default: str) -> float:
    raw = os.getenv(name, "").strip() or default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name}는 숫자(초)여야 합니다.") from exc
    if value <= 0:
        raise ValueError(f"{name}는 0보다 커야 합니다.")
    return value


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _supports_custom_temperature(model_name: str) -> bool:
    """현재 게이트웨이에서 확인된 temperature 지원 모델인지 판단한다."""
    return "gemini-3.1" in model_name.lower()


def _grading_temperature(model_name: str) -> float | None:
    default = "0.8" if _supports_custom_temperature(model_name) else ""
    raw = os.getenv("AI_CLOUD_GRADING_TEMPERATURE", default).strip()
    if not raw:
        return None
    try:
        temperature = float(raw)
    except ValueError as exc:
        raise ValueError(
            "AI_CLOUD_GRADING_TEMPERATURE은 숫자이거나 비워 두어야 합니다."
        ) from exc
    if not 0 <= temperature <= 2:
        raise ValueError("AI_CLOUD_GRADING_TEMPERATURE은 0과 2 사이여야 합니다.")
    return temperature


def _grading_replicas() -> int:
    raw = os.getenv("AI_CLOUD_GRADING_REPLICAS", "3").strip()
    try:
        replicas = int(raw)
    except ValueError as exc:
        raise ValueError("AI_CLOUD_GRADING_REPLICAS는 정수여야 합니다.") from exc
    if replicas < 1:
        raise ValueError("AI_CLOUD_GRADING_REPLICAS는 1 이상이어야 합니다.")
    return replicas


def _streaming() -> bool:
    """LLM 응답을 스트리밍으로 받는다(기본 true).

    일부 OpenAI 호환 게이트웨이는 비스트리밍 응답을 최대 2,000토큰으로 제한하고, 그보다 큰
    max_tokens를 보내면 400을 돌려준다. 스트리밍이면 이 제한 없이 끝까지 받는다.
    LangChain이 청크를 모아 마지막에 한 번 파싱하므로 호출부는 바뀌지 않는다.
    """
    return os.getenv("AI_CLOUD_STREAMING", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }


def _max_tokens() -> int | None:
    """응답 최대 토큰 수. 게이트웨이 기본값(약 2,000)으로는 긴 답안의 채점 JSON이
    잘려 구조화 출력 파싱이 실패하므로 기본 8192로 명시한다. 0이면 보내지 않는다."""
    # 스트리밍을 끄면 게이트웨이 비스트리밍 한도(2,000)에 맞춘다.
    default = "8192" if _streaming() else "2000"
    raw = os.getenv("AI_CLOUD_MAX_TOKENS", default).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("AI_CLOUD_MAX_TOKENS는 정수여야 합니다.") from exc
    return value if value > 0 else None


_model_name = (
    os.getenv("AI_CLOUD_MODEL")
    or os.getenv("OPENAI_MODEL")
    or os.getenv("MODEL_NAME")
    or os.getenv("RUBRIC_MODEL_NAME")
    or "anthropic/claude-sonnet-5"
)


settings = AgentSettings(
    ai_cloud_api_key=os.getenv("AI_CLOUD_API_KEY") or os.getenv("OPENAI_API_KEY"),
    ai_cloud_base_url=(
        os.getenv("AI_CLOUD_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or os.getenv("BASE_URL")
    ),
    ai_cloud_model=_model_name,
    ai_cloud_grading_temperature=_grading_temperature(_model_name),
    ai_cloud_grading_replicas=_grading_replicas(),
    ai_cloud_max_tokens=_max_tokens(),
    ai_cloud_streaming=_streaming(),
    langfuse_public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
    langfuse_secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
    langfuse_base_url=os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST"),
    ai_grading_parallel_guardrail=_flag("AI_GRADING_PARALLEL_GUARDRAIL", True),
    ai_cloud_guardrail_model=(os.getenv("AI_CLOUD_GUARDRAIL_MODEL") or "").strip()
    or None,
    ai_cloud_guardrail_reasoning_effort=(
        os.getenv("AI_CLOUD_GUARDRAIL_REASONING_EFFORT") or ""
    ).strip()
    or None,
    ai_cloud_prompt_cache_key=_flag(
        "AI_CLOUD_PROMPT_CACHE_KEY",
        "api.openai.com"
        in (
            os.getenv("AI_CLOUD_BASE_URL")
            or os.getenv("OPENAI_BASE_URL")
            or os.getenv("BASE_URL")
            or ""
        ),
    ),
    ai_grading_replica_stagger_ms=int(
        os.getenv("AI_GRADING_REPLICA_STAGGER_MS", "0").strip() or 0
    ),
    ai_cloud_timeout_seconds=_seconds("AI_CLOUD_TIMEOUT_SECONDS", "60"),
    bareun_timeout_seconds=_seconds("BAREUN_TIMEOUT_SECONDS", "20"),
)
