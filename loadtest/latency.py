"""채점 한 건의 지연·토큰·비용을 잰다 (부하 없이 순서대로 N건).

실행 중인 앱(로컬 compose 등)에 게스트로 붙어 서로 다른 답안 N개를 하나씩 채점하고,
완료까지 걸린 시간의 p50/p95, 단계별 도착 시각, 사용한 토큰·추정 비용(``GET /usage/me``)을
출력한다. 진짜 LLM에 붙이면 실제 수치, 가짜 LLM(loadtest/fake_llm.py)에 붙이면 구조 차이만 본다.

    uv run --package backend python loadtest/latency.py --n 10
    uv run --package backend python loadtest/latency.py --n 10 --repeat   # 같은 답안 재채점(결과 캐시)
    uv run --package backend python loadtest/latency.py --n 10 --json out.json

설정을 바꿔 비교하려면 backend/.env 또는 agent/.env를 고치고
``docker compose up -d --force-recreate backend worker`` 후 다시 돌린다.
비용: 채점 1건 = LLM 호출 5번(gpt-5.6-luna 기준 1건에 약 1센트 안팎). N을 크게 잡기 전에 확인할 것.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import httpx

ANSWERS = [
    (
        "제시문 (가)는 개인의 자유를, (나)는 공동체의 책임을 강조한다. 나는 두 관점이 대립하기보다 "
        "서로를 보완한다고 본다. 자유는 책임을 질 수 있는 조건 위에서 의미를 가지기 때문이다."
    ),
    (
        "기술 발전은 노동의 형태를 바꾸지만 일 자체를 없애지는 않는다. 산업혁명 이후에도 새로운 "
        "직업이 생겨났듯, 자동화 역시 교육과 제도가 뒷받침된다면 새로운 기회를 만든다."
    ),
    (
        "공정은 같은 출발선을 보장하는 데서 시작한다. 결과의 평등만을 강조하면 개인의 노력이 "
        "무시될 수 있고, 기회의 평등만 강조하면 구조적 불평등을 외면하게 된다."
    ),
    (
        "환경 문제는 개인의 실천만으로 해결되지 않는다. 제도와 시장의 유인 구조를 바꾸는 것이 "
        "선행되어야 하며, 개인의 실천은 그 변화를 요구하는 시민의 목소리로 이어져야 한다."
    ),
    (
        "다수결은 민주주의의 효율적인 수단이지만 그 자체가 목적은 아니다. 소수의 권리를 보호하는 "
        "장치가 없다면 다수결은 오히려 민주주의의 가치를 훼손할 수 있다."
    ),
]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def read_sse(
    response: httpx.Response, started: float
) -> tuple[list[tuple[float, str, dict]], str]:
    events: list[tuple[float, str, dict]] = []
    event, data = None, []
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
        elif not line and event:
            payload = json.loads("\n".join(data)) if data else {}
            events.append((time.perf_counter() - started, event, payload))
            if event in {"result", "error"}:
                return events, event
            event, data = None, []
    return events, "cut"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument("--repeat", action="store_true", help="같은 답안을 다시 채점")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    client = httpx.Client(base_url=args.base_url, timeout=httpx.Timeout(10, read=300))
    token = client.post("/auth/guest").raise_for_status().json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    problems = client.get("/problems/").raise_for_status().json()

    runs = []
    for i in range(args.n):
        problem = problems[0 if args.repeat else i % len(problems)]
        session = client.post("/sessions/", json={"problem_id": problem["id"]})
        if session.status_code == 409 or session.status_code >= 400:
            session_id = next(
                s["id"]
                for s in client.get("/sessions/").json()
                if s["problem_id"] == problem["id"]
            )
        else:
            session_id = session.json()["id"]
        text = ANSWERS[0] if args.repeat else f"{ANSWERS[i % len(ANSWERS)]} ({i})"
        answer_id = (
            client.post(
                f"/sessions/{session_id}/answers",
                json={"user_answer": text, "status": "submitted"},
            )
            .raise_for_status()
            .json()["answer_id"]
        )

        started = time.perf_counter()
        job = (
            client.post(f"/sessions/{session_id}/answers/{answer_id}/grading/jobs")
            .raise_for_status()
            .json()
        )
        with client.stream("GET", job["events_url"]) as response:
            events, outcome = read_sse(response, started)
        total = time.perf_counter() - started
        stages = {
            (payload.get("stage") or name): round(at, 2)
            for at, name, payload in events
            if name == "progress" and payload.get("stage") != "grading"
        }
        runs.append({"seconds": round(total, 2), "outcome": outcome, "stages": stages})
        print(f"{i + 1:>3}/{args.n} {outcome:<6} {total:6.2f}s  {stages}")

    usage = client.get("/usage/me", params={"days": 1}).json()
    grading = next((f for f in usage["by_feature"] if f["feature"] == "grading"), {})
    ok = [r["seconds"] for r in runs if r["outcome"] == "result"]
    summary = {
        "n": args.n,
        "success": len(ok),
        "p50_s": round(statistics.median(ok), 2) if ok else None,
        "p95_s": round(percentile(ok, 0.95), 2) if ok else None,
        "input_tokens": grading.get("input_tokens"),
        "cached_input_tokens": grading.get("cached_input_tokens"),
        "output_tokens": grading.get("output_tokens"),
        "cost_usd": grading.get("cost_usd"),
    }
    if ok and grading.get("cost_usd") is not None:
        summary["cost_per_grading_usd"] = round(grading["cost_usd"] / len(ok), 5)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.json:
        args.json.write_text(
            json.dumps({"summary": summary, "runs": runs}, ensure_ascii=False, indent=2)
        )


if __name__ == "__main__":
    main()
