"""부하 테스트용 가짜 OpenAI 호환 LLM 서버.

진짜 LLM을 부르면 돈이 들고 결과가 들쭉날쭉해서, 지연과 용량 한도만 흉내 내는 서버를 둔다.
앱은 코드 수정 없이 ``AI_CLOUD_BASE_URL=http://127.0.0.1:9100/v1``만 바꿔서 붙는다.

흉내 내는 것
- 지연: 채점 호출 ``FAKE_GRADING_S``(기본 6초), 가드레일 ``FAKE_GUARD_S``(기본 1초), ±20% 흔들림
- 첫 토큰 시간: 지연의 30% 뒤 첫 청크(스트리밍)
- 용량 한도: 동시에 ``FAKE_MAX_CONCURRENCY``(기본 12)개를 넘으면 429 (공급자 rate limit)
- 프롬프트 캐시: 같은 접두사(앞 1024자)를 첫 토큰 이후에 본 적 있으면 입력 토큰 일부를 cached로 보고

    uv run --package backend python -m uvicorn loadtest.fake_llm:app --port 9100

``GET /stats``로 호출 수·429 수·최대 동시 실행 수를 본다. ``POST /stats/reset``으로 초기화.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()

GRADING_S = float(os.getenv("FAKE_GRADING_S", "6"))
GUARD_S = float(os.getenv("FAKE_GUARD_S", "1"))
MAX_CONCURRENCY = int(os.getenv("FAKE_MAX_CONCURRENCY", "12"))

stats: dict[str, int] = {}
in_flight = 0
seen_prefixes: set[str] = set()


def _reset() -> None:
    stats.clear()
    stats.update(calls=0, ok=0, rate_limited=0, max_in_flight=0, cached_hits=0)


_reset()


def _schema_name(body: dict[str, Any]) -> str:
    fmt = body.get("response_format") or {}
    if fmt.get("type") == "json_schema":
        return fmt["json_schema"]["name"]
    for tool in body.get("tools") or []:
        return tool["function"]["name"]
    return "text"


def _prompt(body: dict[str, Any]) -> str:
    parts = []
    for message in body.get("messages", []):
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            parts.extend(c.get("text", "") for c in content if isinstance(c, dict))
    return "\n".join(parts)


def _answer(schema: str, prompt: str) -> dict[str, Any]:
    if schema == "GradingOutput":
        rubric = re.findall(r"^\d+\. (.+?) \(0~5점\)", prompt, flags=re.MULTILINE)
        scores = [
            {
                "criterion": name,
                "rationale": "답안에서 관련 근거를 확인했다." * 3,
                "improvement": "근거를 한 가지 더 들어 보라.",
                "score": random.randint(2, 4),
                "max_score": 5,
            }
            for name in rubric or ["기준"]
        ]
        return {
            "criteria_scores": scores,
            "total_score": sum(s["score"] for s in scores),
            "overall_comment": "전반적으로 논지가 분명하다.",
        }
    if schema == "InputSafetyResult":
        return {"flagged": False, "category": "safe", "reason": ""}
    if schema == "DirectWritingResult":
        return {"flagged": False, "reason": ""}
    return {}


@app.get("/stats")
def get_stats() -> dict[str, int]:
    return {**stats, "in_flight": in_flight}


@app.post("/stats/reset")
def reset_stats() -> dict[str, str]:
    _reset()
    seen_prefixes.clear()
    return {"status": "reset"}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    global in_flight
    body = await request.json()
    stats["calls"] += 1
    if in_flight >= MAX_CONCURRENCY:
        stats["rate_limited"] += 1
        return JSONResponse(
            {"error": {"message": "Rate limit reached", "type": "rate_limit"}},
            status_code=429,
            headers={"retry-after": "1"},
        )
    in_flight += 1
    stats["max_in_flight"] = max(stats["max_in_flight"], in_flight)

    schema = _schema_name(body)
    prompt = _prompt(body)
    base = GRADING_S if schema == "GradingOutput" else GUARD_S
    latency = base * random.uniform(0.8, 1.2)
    content = json.dumps(_answer(schema, prompt), ensure_ascii=False)
    prompt_tokens = max(1, len(prompt) // 2)
    prefix = prompt[:1024]
    cached = 0
    if len(prompt) >= 2048 and prefix in seen_prefixes:
        cached = (len(prefix) // 2) // 128 * 128
        stats["cached_hits"] += 1
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": max(1, len(content) // 2),
        "total_tokens": prompt_tokens + len(content) // 2,
        "prompt_tokens_details": {"cached_tokens": cached},
    }
    tool_mode = bool(body.get("tools")) and not body.get("response_format")
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    model = body.get("model", "fake")
    created = int(time.time())

    def message() -> dict[str, Any]:
        if tool_mode:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": schema, "arguments": content},
                    }
                ],
            }
        return {"role": "assistant", "content": content}

    if not body.get("stream"):
        try:
            await asyncio.sleep(latency)
            seen_prefixes.add(prefix)
        finally:
            in_flight -= 1
        stats["ok"] += 1
        return {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "message": message(), "finish_reason": "stop"}],
            "usage": usage,
        }

    async def stream():
        global in_flight
        try:
            await asyncio.sleep(latency * 0.3)
            # 실제 공급자처럼 프롬프트를 다 읽은 뒤(첫 토큰 무렵)에야 캐시에 들어간다.
            # 동시에 보낸 요청끼리는 서로의 캐시를 못 쓴다.
            seen_prefixes.add(prefix)

            def chunk(delta: dict[str, Any], finish: str | None = None, **extra):
                payload = {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    **extra,
                }
                return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

            if tool_mode:
                yield chunk(
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": schema, "arguments": ""},
                            }
                        ],
                    }
                )
            else:
                yield chunk({"role": "assistant", "content": ""})
            await asyncio.sleep(latency * 0.7)
            if tool_mode:
                yield chunk(
                    {"tool_calls": [{"index": 0, "function": {"arguments": content}}]}
                )
            else:
                yield chunk({"content": content})
            yield chunk({}, "stop")
            if (body.get("stream_options") or {}).get("include_usage"):
                yield (
                    "data: "
                    + json.dumps(
                        {
                            "id": cid,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model,
                            "choices": [],
                            "usage": usage,
                        }
                    )
                    + "\n\n"
                )
            yield "data: [DONE]\n\n"
            stats["ok"] += 1
        finally:
            in_flight -= 1

    return StreamingResponse(stream(), media_type="text/event-stream")
