# 비동기 채점 작업 큐 (Redis Streams)

채점 한 번은 LLM을 여러 번 불러 수십 초가 걸린다. 예전([GRADING_SSE.md](GRADING_SSE.md))에는
요청을 받은 API 프로세스가 SSE 연결을 연 채로 채점을 끝까지 돌렸다. 그러면

- 채점이 몰리면 동시에 도는 LLM 호출 수를 제한할 방법이 없고(전부 API 프로세스 안에서 돈다),
- 브라우저가 새로고침하거나 모바일 망이 끊기면 채점도 같이 끊기고,
- API를 재배포하면 진행 중인 채점이 사라진다.

이제 API는 **작업을 큐에 넣고 바로 202**를 돌려준다. 채점은 별도 **워커**가 큐에서 꺼내
처리하고, 진행 이벤트를 작업별 스트림에 쌓는다. 브라우저는 그 스트림을 SSE로 받는다.

## 구조

```mermaid
flowchart LR
    UI([브라우저])
    subgraph API[FastAPI]
        Enq[POST .../grading/jobs]
        Ev[GET /grading/jobs/id/events]
    end
    subgraph Redis
        Jobs[(jobs 스트림<br/>컨슈머 그룹 graders)]
        Events[(events:id 스트림)]
        State[(job:id 해시)]
    end
    subgraph Workers[worker 컨테이너 N개]
        W1[워커 1]
        W2[워커 2]
    end
    DB[(Postgres<br/>ai_requests · analysis_results)]

    UI -->|1. 채점 요청| Enq
    Enq -->|한도 확인, queued 행| DB
    Enq -->|XADD| Jobs
    Enq -->|202 job_id| UI
    Jobs -->|XREADGROUP| W1 & W2
    W1 -->|진행 XADD| Events
    W1 -->|결과 저장, 사용량 기록| DB
    W1 -->|XACK| Jobs
    UI -->|2. 이벤트 구독| Ev
    Ev -->|XREAD BLOCK| Events
```

```mermaid
sequenceDiagram
    participant UI as 브라우저
    participant API as FastAPI
    participant R as Redis
    participant W as 워커
    UI->>API: POST /sessions/{s}/answers/{a}/grading/jobs
    API->>API: 소유자 확인 + 일일 한도 확인 (넘으면 429)
    API->>API: ai_requests 행 생성 (status=queued)
    API->>R: XADD jobs, events:{id} queued
    API-->>UI: 202 {job_id, events_url}
    UI->>API: GET /grading/jobs/{id}/events
    API->>R: XREAD BLOCK events:{id}
    API-->>UI: progress queued
    W->>R: XREADGROUP graders >
    W->>R: events started (대기 시간 포함)
    API-->>UI: progress started
    loop 채점 그래프 진행
        W->>R: events progress / grammar
        API-->>UI: progress / grammar
    end
    W->>W: 결과 저장 + 같은 ai_requests 행에 사용량 기록
    W->>R: events result, XACK
    API-->>UI: result (스트림 종료)
```

## API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/sessions/{sid}/answers/{aid}/grading/jobs` | 작업 등록. `202 {job_id, status, events_url}`. 한도 초과 429, 큐 연결 실패 503 |
| GET | `/grading/jobs/{job_id}` | 상태 `queued` / `running` / `done` / `failed`, 시도 횟수, `result_id`, `error` |
| GET | `/grading/jobs/{job_id}/events` | 진행 이벤트 SSE. 이벤트마다 `id:`가 붙고 `Last-Event-ID` 헤더로 이어 받는다 |

남의 작업은 404로 존재 여부도 알리지 않는다. 이벤트 종류는 SSE 때와 같고(`progress`, `grammar`,
`result`, `error`) `progress`의 `stage`에 `queued`(대기열에 들어감)와
`started`(`{attempt, waited_ms}`, 워커가 꺼냄), `cache_hit`(같은 답안의 이전 결과를 씀,
[LATENCY_COST.md](LATENCY_COST.md))가 더해졌다.

기존 `GET .../grading/stream`(PR 19의 동기 SSE)은 호환용으로 남아 있다. 프론트엔드는 이제 작업 API를 쓴다.

## Redis 키

| 키 | 타입 | 내용 | 수명 |
| --- | --- | --- | --- |
| `paragraphy:grading:jobs` | Stream | 대기 작업. 컨슈머 그룹 `graders` | 최대 1만 건(MAXLEN) |
| `paragraphy:grading:job:{id}` | Hash | 상태, 소유자, 시도 횟수, 결과 ID | 24시간 |
| `paragraphy:grading:events:{id}` | Stream | 작업 하나의 진행 이벤트 | 끝나고 1시간 |
| `paragraphy:grading:dead` | Stream | 최대 시도 횟수를 넘긴 작업 | 최대 1천 건 |

결과 자체는 DB(`analysis_results`)에 있으니 Redis에는 잠깐 쓰는 상태만 둔다.

## 신뢰성

- **최소 한 번 처리(at-least-once)**: 워커는 결과를 저장한 뒤에 `XACK`한다. ack 전에 워커가 죽으면
  작업은 그룹의 pending 목록에 남고, 다른 워커가 `GRADING_CLAIM_IDLE_MS`(기본 5분)가 지난 뒤
  `XAUTOCLAIM`으로 가져간다. 같은 답안의 결과 행은 덮어쓰고 `answer_id`에 유니크 제약이 있어, 두 번
  처리되거나 동시에 저장돼도 중복되지 않는다.
- **독이 든 작업(poison message)**: 시도 횟수가 `GRADING_MAX_ATTEMPTS`(기본 3)를 넘으면 `error` 이벤트로
  끝내고 `dead` 스트림으로 옮긴다. 같은 작업이 워커를 계속 죽이는 일을 끊는다.
- **LLM 오류**: 일시 오류는 그래프 안에서 이미 재시도한다(`agent.retry`). 여기까지 올라온 예외는 다시 해도
  같을 가능성이 높아 재시도하지 않고 `error`로 끝낸다.
- **멈춘 호출**: LLM 호출은 60초(`AI_CLOUD_TIMEOUT_SECONDS`), 맞춤법 검사는 20초(`BAREUN_TIMEOUT_SECONDS`) 동안
  응답이 없으면 끊고 재시도한다. 재시도까지 합쳐 작업 하나가 `GRADING_JOB_TIMEOUT_SECONDS`(기본 4분)를 넘으면
  `error`로 끝낸다. `GRADING_CLAIM_IDLE_MS`보다 길게 잡으면 아직 도는 작업을 다른 워커가 가져가 두 번 채점한다.
- **그레이스풀 종료**: 워커는 SIGTERM을 받으면 새 작업을 받지 않고 진행 중인 채점을 마친 뒤 끝난다
  (`stop_grace_period: 90s`). Redis는 AOF(`--appendonly yes`)라 재시작해도 대기 작업이 남는다.
- **재접속**: 이벤트는 스트림에 쌓여 있으니 브라우저가 끊겼다 다시 붙으면 `Last-Event-ID` 다음부터 받는다.
  프론트는 최대 3번 다시 붙는다. 15초마다 `: keepalive` 주석을 보내 프록시가 유휴 연결을 끊지 않게 한다.

## 사용량 미터링과의 연결 ([AI_USAGE.md](AI_USAGE.md))

- 작업을 넣을 때 한도를 확인하고 `ai_requests` 행을 `status=queued`로 만든다. **대기 중인 작업도 한도에
  잡혀서** 작업을 잔뜩 쌓아 한도를 넘길 수 없다.
- 워커는 새 행을 만들지 않고 **같은 행**을 `running`으로 바꾼 뒤 LLM 사용량을 채운다
  (`ai_usage.track_existing_request`). 여기서 `latency_ms`는 대기 시간을 뺀 처리 시간이고,
  대기 시간은 `started` 이벤트의 `waited_ms`로 본다.
- LLM을 부르기 전에 실패하거나(답안 삭제 등), 큐에 넣지 못하거나, dead letter로 가면 행을 지워 한도를 돌려준다.

## 실행 모드

| 모드 | 설정 | 워커 위치 |
| --- | --- | --- |
| Redis + 별도 워커 (compose 기본) | `REDIS_URL=redis://redis:6379/0` | `worker` 컨테이너 (`python -m backend.worker`) |
| Redis + API 안 워커 | 위 + `GRADING_WORKER_IN_API=true` | API 프로세스 안 |
| 메모리 큐 (테스트, `uvicorn`만 띄울 때) | `REDIS_URL` 비움 | API 프로세스 안. 재시작하면 대기 작업이 사라진다 |

```bash
docker compose up -d --build                  # db + redis + backend + worker + frontend
docker compose logs -f worker                 # 워커 로그
docker compose up -d --scale worker=3         # 워커 늘리기 (LLM 동시 호출 = 워커 수 × 동시성)
docker compose exec redis redis-cli XINFO GROUPS paragraphy:grading:jobs   # 대기·pending 수
docker compose exec redis redis-cli XRANGE paragraphy:grading:dead - +    # 실패 작업
```

동시에 도는 채점 수는 `워커 수 × GRADING_WORKER_CONCURRENCY`(기본 2)로 정해진다. 라즈베리파이 배포
(`docker-compose.prod.yml`)는 워커 1개, Redis는 메모리 128MB(`noeviction`)로 둔다.

| 환경변수 | 기본값 | 설명 |
| --- | --- | --- |
| `REDIS_URL` | (비움) | 비우면 메모리 큐 |
| `GRADING_WORKER_CONCURRENCY` | 2 | 워커 하나가 동시에 처리하는 작업 수 |
| `GRADING_MAX_ATTEMPTS` | 3 | 넘으면 dead letter |
| `GRADING_CLAIM_IDLE_MS` | 300000 | ack 안 된 작업을 다른 워커가 회수하기까지 대기 |
| `GRADING_JOB_TIMEOUT_SECONDS` | 240 | 채점 한 건의 제한 시간. `GRADING_CLAIM_IDLE_MS`보다 짧게 |
| `GRADING_WORKER_IN_API` | false | Redis를 쓰면서 API 안에서도 워커를 돌릴지 |

## Kafka로 바꾼다면

큐는 `GradingQueue` 인터페이스(`backend/services/grading_queue.py`) 뒤에 있어서 구현체만 추가하면 된다.

| Redis Streams | Kafka |
| --- | --- |
| `jobs` 스트림 | `grading-jobs` 토픽 (파티션으로 워커 수평 확장) |
| 컨슈머 그룹 `graders` | consumer group |
| `XACK` | offset commit |
| `XAUTOCLAIM` (멈춘 작업 회수) | 리밸런싱 후 커밋 안 된 offset부터 재처리 |
| `events:{id}` 스트림 | `grading-events` 토픽(key=job_id) + API 쪽 구독자 |
| `dead` 스트림 | DLQ 토픽 |

지금 규모(파이 한 대, 채점 하루 수십~수백 건)에서는 Redis 하나로 큐·상태·이벤트를 다 처리하는 편이
운영 부담이 훨씬 작아서 Redis Streams를 골랐다.

## 부하 테스트

30명 동시 채점에서 동기 SSE 0/30 → 큐 30/30. 수치와 재현 방법은 [LOAD_TEST.md](LOAD_TEST.md).

## 테스트

`backend/tests/test_grading_queue.py`

- 메모리 큐로 API 전체 흐름: 202 → 이벤트 순서 → 상태 `done` → 같은 `ai_requests` 행에 사용량, `Last-Event-ID` 재개
- 남의 작업 404, 실패 시 `error` 이벤트와 한도 환불, 대기 작업도 한도에 잡힘(429)
- 실제 Redis: 배달과 ack, 워커가 죽은 작업을 다른 워커가 `XAUTOCLAIM`으로 회수, 최대 시도 초과 시 dead letter

Redis 테스트는 `redis-server`가 설치돼 있거나 `REDIS_TEST_URL`(빈 테스트용 Redis, 테스트가 `FLUSHDB`함)이
있을 때만 돈다. CI는 Redis 서비스 컨테이너로 돌린다.
