# 채점 진행 상황 스트리밍 (SSE)

> 이후 채점은 비동기 작업 큐로 옮겼다([GRADING_QUEUE.md](GRADING_QUEUE.md)). 이벤트 형식은 같고,
> 이 문서의 `/grading/stream`(API 프로세스가 직접 채점)은 호환용으로 남아 있다.

채점 한 번은 LLM을 여러 번 부르고 수십 초가 걸린다. 예전에는 끝날 때까지 "채점 중..."만
보여 줬고, 진행 바도 30초를 가정한 시간 추정이었다. 이제 채점 그래프의 **실제 진행 단계**를
Server-Sent Events로 받아 보여 준다.

## 왜 토큰 스트리밍이 아니라 단계 스트리밍인가

채점 결과는 항목별 점수·근거가 담긴 구조화 JSON이라, 토큰을 흘려도 화면에 보여 줄 수 있는 게
없다. 대신 그래프 노드가 끝날 때마다 알리고, 채점보다 먼저 끝나는 맞춤법 결과는 도착하는
대로 보낸다. 전체 시간은 같지만 사용자가 어디까지 왔는지 알 수 있어 체감 대기가 줄어든다.

## 흐름

```mermaid
sequenceDiagram
    participant UI as 브라우저
    participant API as FastAPI
    participant G as 채점 그래프
    UI->>API: GET /sessions/{id}/answers/{id}/grading/stream
    API->>API: 일일 한도 확인 (넘으면 HTTP 429)
    API-->>UI: progress started
    API->>G: astream(updates, custom, values)
    G-->>API: guardrail_input 끝
    API-->>UI: progress input_checked
    par 맞춤법과 채점은 병렬
        G-->>API: grammar_agent 끝
        API-->>UI: grammar + progress grammar_done
    and
        G-->>API: 복제본 1/3, 2/3, 3/3 (get_stream_writer)
        API-->>UI: progress grading n/3
    end
    G-->>API: guardrail_output 끝
    API-->>UI: progress output_checked
    API->>API: 결과 저장 + 사용량 기록
    API-->>UI: result
```

## 이벤트

| event | data |
| --- | --- |
| `progress` | `{stage}` — `started`, `input_checked`, `grammar_done`, `grading_done`, `output_checked` |
| `progress` | `{stage: "grading", done, total}` — 채점 복제본이 하나 끝날 때마다 |
| `grammar` | 맞춤법 결과(GrammarResult) |
| `result` | 저장된 채점 결과(AnalysisResultPublic) |
| `error` | `{status, detail}` — 스트림이 열린 뒤 실패(가드레일 차단, LLM 오류 등) |

## 구현 메모

- **에이전트** (`agent/facade.py`의 `stream_grading`): `stream_mode=["updates", "custom", "values"]`로
  노드 완료(updates), 복제본 진행(custom, `get_stream_writer`), 최종 상태(values)를 함께 받는다.
  `ainvoke`로 실행하면 writer는 아무 일도 하지 않아 기존 경로는 그대로다.
- **백엔드** (`routers/sessions.py`): 한도 초과는 스트림을 열기 전에 HTTP 429로 돌려준다.
  스트림 본문은 엔드포인트가 반환된 뒤에 돌기 때문에, 요청 범위 DB 세션에 묶인 ORM 객체는
  미리 값으로 꺼내 두고 저장은 새 세션으로 한다. 미터링도 스트림 안에서 `track_ai_request`로 감싼다.
- **프록시**: `X-Accel-Buffering: no`와 `Cache-Control: no-cache`를 붙인다. 운영 nginx는 이미
  `/api`에 `proxy_buffering off`이고 `text/event-stream`은 gzip 대상이 아니다.
- **프론트** (`api/client.js`): `EventSource`는 `Authorization` 헤더를 못 실어서 `fetch` 스트림을 직접
  읽는다. 상단 진행 바(`AgentProgress`)가 단계 칩과 실제 진행률을 보여 준다.
- 기존 `GET …/grading`(한 번에 응답)은 호환을 위해 남겨 두었다.
