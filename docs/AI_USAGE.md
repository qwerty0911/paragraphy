# AI 사용량 미터링과 일일 한도

LLM 호출마다 **누가, 어떤 기능에서, 어떤 모델로, 토큰을 얼마나 쓰고, 얼마나 걸렸는지**를
DB에 남기고, 이 기록을 기준으로 사용자별 일일 한도를 건다.

## 구조

```mermaid
flowchart LR
    R[라우터<br/>dependencies=ai_metered] -->|1. 한도 확인 + running 행| DB[(ai_requests)]
    R --> A[에이전트 그래프]
    A --> M[ChatModel<br/>+ UsageCallbackHandler]
    M -->|토큰·지연시간| C[ContextVar 수집기]
    R -->|2. 끝나면 합계 기록| DB
    C --> L[(llm_calls)]
```

- **수집** (`agent/src/agent/usage.py`): 모든 그래프 노드는 `agent.model`이 만든 모델만 쓴다.
  여기에 LangChain 콜백(`UsageCallbackHandler`)을 붙여 호출부 수정 없이 모든 호출을 잡는다.
  요청마다 `ContextVar`에 수집기를 두므로 LangGraph가 노드를 다른 스레드·태스크에서
  병렬로 돌려도 같은 요청으로 모인다. 스트리밍 응답도 토큰 수를 받도록 `stream_usage=True`를 켰다.
- **기록·한도** (`backend/src/backend/services/ai_usage.py`): `track_ai_request()`가 요청 하나를 감싼다.
  - 시작 시 오늘(KST 자정 기준) 요청 수·토큰 수를 세어 한도를 넘으면 **429 + `Retry-After`**.
  - 바로 `running` 행을 넣으므로 진행 중인 요청도 한도에 잡힌다(연타로 한도 넘기기 방지).
  - 끝나면 호출별 행(`llm_calls`)과 요청 합계(토큰, 비용, 엔드투엔드 지연시간)를 쓴다.
  - 실패한 요청도 LLM을 불렀다면 비용이 들었으므로 `status=error`로 남긴다.
    LLM을 부르기 전에 끝난 실패(404 등)는 기록하지 않아 한도에서 빠진다.
  - 미터링 저장이 실패해도 사용자 응답은 망가지지 않게 로그만 남긴다.
- **적용 위치**: HTTP 엔드포인트는 `dependencies=[ai_metered("grading")]` 한 줄,
  튜터 WebSocket은 대화 한 턴마다 `async with track_ai_request(...)`,
  주간 리포트 스케줄러는 `enforce_quota=False`(사용자가 부른 게 아니므로 한도 제외, 기록만).

예전 게스트 한도는 프로세스 메모리에서 셌기 때문에 재시작하면 초기화되고 워커를 늘리면
워커마다 따로 셌다. 이제 DB가 기준이라 재시작·다중 워커에서도 같은 값이 나온다.

## 테이블

| 테이블 | 단위 | 주요 컬럼 |
| --- | --- | --- |
| `ai_requests` | 사용자 요청 1회 (채점 1번, 튜터 1턴 등) | user_id, feature, status, latency_ms, llm_call_count, 토큰 합계, cost_usd |
| `llm_calls` | LLM API 호출 1회 | request_id, model, input/cached_input/output/reasoning 토큰, latency_ms, ttft_ms, cost_usd, ok |

채점 1번에도 가드레일 + 채점 복제본(`AI_CLOUD_GRADING_REPLICAS`, 기본 3) 등 LLM 호출이 여러 번
일어나서 두 단위를 나눴다.

| `ai_quota_rejections` | 한도에 막힌 요청(429) 1회 | user_id, feature, limit_kind(`requests`/`tokens`) |

`feature` 값: `grading`, `tutor_chat`, `rubric`, `recommend`, `report_problem`, `weekly_report`,
`weekly_report_scheduled`.

## 비용 계산

`input`(캐시 안 된 입력) / `cached_input` / `output` 토큰에 모델 단가(USD / 1M tokens)를 곱한다.
출력 토큰에는 추론 토큰이 이미 포함돼 있다. 기본 단가는 `gpt-5.6-luna`
(입력 $0.20, 캐시 입력 $0.02, 출력 $1.20, 2026-12 OpenAI 문서 기준)이고,
다른 모델은 `AI_MODEL_PRICES`(JSON)로 추가한다. 스냅샷 이름(`gpt-5.6-luna-2026-…`)은 접두사로 찾는다.
단가를 모르는 모델은 `cost_usd`를 비워 둔다.

## 한도 설정 (`backend/.env`, 0이면 끔)

| 변수 | 기본값 | 의미 |
| --- | --- | --- |
| `GUEST_AI_DAILY_LIMIT` | 15 | 게스트 하루 AI 요청 수 |
| `GUEST_AI_DAILY_TOKEN_LIMIT` | 300000 | 게스트 하루 토큰(입력+출력) |
| `MEMBER_AI_DAILY_LIMIT` | 100 | Google 로그인 사용자 하루 AI 요청 수 |
| `MEMBER_AI_DAILY_TOKEN_LIMIT` | 2000000 | Google 로그인 사용자 하루 토큰 |

토큰 한도는 끝난 요청의 누적으로 판단하므로, 그 순간 진행 중이거나 대기 중인 요청만큼은 넘칠 수 있다.
그래서 요청 하나가 쓸 수 있는 양을 입력 길이로 막는다 (`backend/src/backend/limits.py`): 답안 10,000자,
문제 본문 20,000자, 튜터 질문 2,000자 등. 화면 안내용 값은 `frontend/src/utils/limits.js`에 있다.

요청 수는 사용자 행을 잠근 채 세고 넣는다(`lock_user`). 동시에 여러 번 눌러도 한도를 넘지 않는다.

## 조회

- `GET /usage/me?days=7`: 오늘 사용량·남은 한도·초기화 시각, 최근 N일 기능별 요청 수·오류 수·토큰·비용·평균 지연시간.
- 전체 사용자 기준 집계(일별 비용, 채점 p50/p95, 한도 초과)는 관리자 화면 `/admin`에서 본다: [ADMIN.md](ADMIN.md).

기능별 지연시간 분포와 비용 (Postgres):

```sql
select feature,
       count(*)                                                         as requests,
       percentile_cont(0.5)  within group (order by latency_ms)         as p50_ms,
       percentile_cont(0.95) within group (order by latency_ms)         as p95_ms,
       round(avg(input_tokens + output_tokens))                          as avg_tokens,
       round(sum(cached_input_tokens)::numeric / nullif(sum(input_tokens), 0), 3) as cache_hit_ratio,
       round(avg(cost_usd)::numeric, 6)                                  as avg_cost_usd
from ai_requests
where status = 'ok' and created_at >= now() - interval '7 days'
group by feature
order by requests desc;
```
