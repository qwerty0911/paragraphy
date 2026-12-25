# Paragraphy · AI 논술 채점·튜터링 서비스

> 대학 논술 답안을 쓰면 LangGraph 에이전트가 채점 기준(루브릭)에 따라 항목별 점수와 피드백을 주고,
> AI 튜터와 대화하며 고쳐 쓸 수 있는 한국어 논술 학습 서비스입니다.

**🔗 데모: [https://paragraphy.bkkim.dev](https://paragraphy.bkkim.dev)** · Google 계정 또는 게스트로 바로 써볼 수 있습니다.

<!-- TODO(스크린샷): 대표 화면(채점 결과 화면 추천)을 docs/images/main.png 로 저장하세요. -->
<p align="center">
  <img src="docs/images/grading.gif" alt="Paragraphy 채점 결과 화면" width="860">
</p>

| 항목 | 내용 |
| --- | --- |
| 프로젝트 | 팀 프로젝트 → 이후 개인 레포에서 단독으로 서비스화 |
| 원본 레포 | [bookyoulove/paragraphy](https://github.com/bookyoulove/paragraphy) (팀) |
| 팀 내 담당 | <!-- TODO(담당 범위): 팀 프로젝트 당시 맡은 부분을 적으세요. --> _작성 예정_ |
| 이후 개선 | 인증·보안, PostgreSQL 이관, LLM 안정화, CI/CD, 라즈베리파이 셀프 호스팅 배포, UI 리디자인 (전부 단독) |

**목차**: [AI 파이프라인](#1-ai-파이프라인) · [평가](#2-평가) · [백엔드와 인프라](#3-백엔드와-인프라) · [기술 스택](#기술-스택) · [실행 방법](#실행-방법) · [문서](#문서)

---

## 1. AI 파이프라인

기능마다 LangGraph 그래프를 하나씩 두고, FastAPI는 `shared` 패키지의 입출력 계약(Protocol)으로만 에이전트를 호출합니다.

| 그래프 | 하는 일 |
| --- | --- |
| **채점** (`grading`) | 입력 검증 → 맞춤법 검사와 채점을 병렬 실행 → 출력 검증 |
| **튜터** (`tutor`) | 채점 결과를 맥락으로 학생 질문에 답합니다. WebSocket으로 토큰 단위 스트리밍 |
| **문제 추천** (`recommend`) | 키워드로 기출 제시문을 찾는 하이브리드 RAG, 맞는 문제가 없으면 새 문제 생성 |
| **루브릭 생성** (`rubric`) | 문제와 해설에서 채점 기준을 구조화된 형태로 만듭니다 |
| **주간 리포트** (`skill_report`) | 최근 답안을 모아 강점·약점을 분석하고 매주 메일로 보냅니다 |

### 채점 그래프

```mermaid
flowchart LR
    S([START]) --> SV[supervisor<br/>루브릭·답안 검증]
    SV -->|오류| E([END])
    SV --> GI[guardrail_input<br/>위험 입력·프롬프트 인젝션 차단]
    GI -->|차단| E
    GI --> ST[grading_start]
    ST --> GR[grammar_agent<br/>바른 맞춤법 API]
    ST --> GA[grading_agent<br/>LLM 3회 병렬 채점 → 항목별 중위값]
    GR --> GO[guardrail_output<br/>대필 수준 피드백 감지]
    GA --> GO
    GO --> E
```

### 설계 포인트

- **채점 편차 줄이기**: 같은 답안을 `AI_CLOUD_GRADING_REPLICAS`(기본 3)번 `asyncio.gather`로 동시에 채점하고, 항목별 **중위값**을 점수로 씁니다. 설명은 중위값에 가장 가까운 채점 결과에서 가져옵니다. 동시에 보내므로 대기 시간은 1회 호출 수준입니다.
- **구조화 출력 + 재시도**: 모든 LLM 응답은 Pydantic 스키마로 받고(`with_structured_output`), 일시적 오류와 스키마 불일치는 `tenacity` 지수 백오프로 재시도합니다.
- **가드레일은 fail-open**: 입력 가드레일은 민감한 사회 이슈를 논제로 다루는 답안은 통과시키고, 실제 위협·자해 토로·프롬프트 인젝션만 막습니다. 출력 가드레일은 피드백이 "방향 안내"를 넘어 그대로 베낄 수 있는 문단을 써 주는지 검사합니다. 가드레일 호출이 실패해도 채점 전체가 실패하지 않게 통과 처리합니다.
- **하이브리드 RAG**: 키워드 정확 일치 결과를 먼저 두고, ChromaDB 벡터 검색 결과를 중복 제거해 뒤에 붙입니다.
- **스트리밍**: 모든 LLM 호출을 스트리밍으로 받아, 게이트웨이의 비스트리밍 응답 토큰 제한에 걸리지 않게 했습니다. 튜터는 WebSocket으로 `chunk / done / blocked / error` 메시지를 보냅니다.
- **관측성과 프롬프트 관리 (Langfuse)**: 요청마다 trace를 만들고 노드마다 span을 남기며, `user_id`·`session_id`로 필터링할 수 있습니다. 시스템 프롬프트는 Langfuse Prompt Management에서 버전 관리하고, Langfuse가 없으면 로컬 템플릿으로 동작합니다.

---

## 2. 평가

평가 스크립트는 `agent/scripts/`에 있고, 결과는 gitignore된 `dataset/`에 저장됩니다. 자세한 방법은 [agent/README.md](agent/README.md)를 참고하세요.

| 평가 | 방법 | 결과 |
| --- | --- | --- |
| 채점 모델 비교 | 국립국어원(NIKL) 쓰기 채점 골든셋에서 사람 채점자 2명의 항목별 중위값과 비교. DeepEval 사용자 정의 metric, 모델·temperature·replica 조합별 실행 | <!-- TODO(평가 결과): 총점 MAE, 구조화 출력 성공률, 평균 지연시간 --> 총점 MAE `TODO` · 구조화 출력 성공률 `TODO` |
| 문제 추천 RAG | 7개 주제 골든셋, Ragas `context_precision` / `context_recall`. 하이브리드 검색과 키워드만 쓰는 기준선 비교 | <!-- TODO(평가 결과): 두 전략의 precision / recall --> hybrid `TODO` vs keyword `TODO` |

<!-- TODO(평가 그래프): visualize_grading.py 로 만든 리포트의 정확도-지연시간 산점도를 docs/images/eval.png 로 넣으면 좋습니다. -->

---

## 3. 백엔드와 인프라

팀 프로젝트를 마친 뒤 개인 레포로 옮겨, **실제로 외부에 공개해 운영할 수 있는 서비스**를 목표로 혼자 개선했습니다.

```mermaid
flowchart LR
    User([브라우저]) -->|HTTPS| CF[Cloudflare<br/>paragraphy.bkkim.dev]

    subgraph Pi[Raspberry Pi · Docker Compose]
        Tunnel[cloudflared<br/>Named Tunnel]
        Web[nginx<br/>정적 파일 + /api 프록시]
        API[FastAPI<br/>REST + WebSocket]
        Redis[(Redis Streams<br/>채점 작업 큐)]
        Worker[채점 워커]
        Agent[LangGraph 에이전트]
        Chroma[(ChromaDB)]
        Runner[GitHub Actions<br/>self-hosted runner]
    end

    CF <-->|아웃바운드 연결만| Tunnel
    Tunnel --> Web --> API --> Agent
    API <-->|작업·진행 이벤트| Redis
    Redis --> Worker --> Agent
    Worker --> DB
    Agent --> Chroma
    API --> DB[(Supabase<br/>PostgreSQL)]
    API <--> Google[[Google OAuth]]
    Agent --> LLM[[OpenAI 호환 LLM]]
    Agent --> Bareun[[바른 맞춤법 API]]
    Agent -.-> Langfuse[[Langfuse]]
    GH[GitHub Actions CI] -.->|main 통과 시| Runner
```

### 인증과 보안

- **문제**: 원래 로그인은 비밀번호 없이 사용자 이름을 base64로 인코딩한 값을 토큰으로 썼습니다. 이름만 알면 누구든 다른 사람으로 로그인해 답안과 리포트를 볼 수 있었고, 서버의 `git pull`을 실행하는 배포 웹훅도 인증 없이 열려 있었습니다.
- **해결**
  - 서명·만료를 검증하는 **JWT**(HS256, `Authorization: Bearer`)로 바꿨습니다. 헤더를 못 싣는 WebSocket은 토큰을 쿼리로 받아 같은 검증 로직을 씁니다.
  - **Google OAuth**: Authorization Code + **PKCE**, `state` 쿠키로 CSRF 방지. 토큰을 URL에 노출하지 않도록 60초짜리 **일회용 교환 코드**를 거쳐 JWT를 발급합니다. 계정은 Google `sub`로 연결하고 이메일만으로 자동 병합하지 않습니다.
  - **게스트 로그인**과 **LLM 비용 보호**: 게스트의 AI 호출에 일일 한도를 두고(아래 미터링 참고), 게스트 생성·OAuth 시작·신규 계정 생성에 IP 기준 슬라이딩 윈도 속도 제한을 걸었습니다.
  - 배포 웹훅은 GitHub `X-Hub-Signature-256`을 `hmac.compare_digest`로 검증합니다.
  - 비밀번호를 저장하지 않도록 아이디/비밀번호 로그인은 없애고 Google + 게스트만 남겼습니다.

### 데이터베이스: SQLite → PostgreSQL(Supabase) + Alembic

- **문제**: 컨테이너 안 SQLite 파일 하나에 데이터가 있어 배포·백업에 불리했고, 스키마 변경 이력이 없었습니다.
- **해결**: `DATABASE_URL` 하나로 SQLite / 로컬 Postgres / Supabase를 전환합니다. **Alembic**으로 스키마를 관리하고 서버 시작 시 `upgrade head`를 자동 실행합니다. 기본 논술 문제는 `essay_problems/`(저작권 때문에 저장소에는 없음)에서 **멱등 시드**(없을 때만 삽입)해 DB를 초기화해도 중복 없이 항상 들어갑니다. 기존 데이터는 일회성 이전 스크립트(`--dry-run` 지원)로 옮겼습니다.

### LLM 안정성

- **문제**: 긴 답안 채점이 응답이 잘려 실패했습니다. 원인은 게이트웨이의 비스트리밍 응답 2,000토큰 제한과 최대 토큰 미지정이었습니다.
- **해결**: 최대 토큰(`AI_CLOUD_MAX_TOKENS`)을 명시하고 모든 LLM 호출을 스트리밍으로 바꿔 긴 답안도 끝까지 채점됩니다.

### AI 사용량 미터링과 일일 한도

- **문제**: LLM 호출이 비용의 대부분인데, 누가 어떤 기능에서 토큰을 얼마나 쓰는지 알 수 없었습니다. 게스트 한도는 프로세스 메모리에서 세어 재시작하면 초기화됐습니다.
- **해결** ([docs/AI_USAGE.md](docs/AI_USAGE.md))
  - 모든 모델에 LangChain 콜백을 붙여 **호출부 수정 없이** LLM 호출마다 모델, 입력·캐시·출력·추론 토큰, 지연시간, 첫 토큰 시간(TTFT), 추정 비용을 기록합니다. 요청별 `ContextVar` 수집기라 LangGraph가 노드를 병렬로 돌려도 한 요청으로 모입니다.
  - 요청 단위(`ai_requests`)와 호출 단위(`llm_calls`)를 나눠 저장합니다. 채점 1번 = LLM 호출 여러 번이기 때문입니다.
  - 이 기록을 기준으로 사용자별 **일일 요청 수·토큰 한도**를 걸고 넘으면 `429 + Retry-After`를 돌려줍니다. 진행 중인 요청도 한도에 잡혀 연타로 한도를 넘길 수 없습니다.
  - `GET /usage/me`로 오늘 사용량과 남은 한도, 기능별 토큰·비용·지연시간을 볼 수 있습니다.

### 채점 진행 상황 스트리밍 (SSE)

- **문제**: 채점은 LLM을 여러 번 불러 수십 초가 걸리는데, 화면은 끝날 때까지 시간 추정 진행 바만 보여 줬습니다.
- **해결** ([docs/GRADING_SSE.md](docs/GRADING_SSE.md)): 채점 결과는 구조화 JSON이라 토큰 대신 **그래프 진행 단계**를 SSE로 보냅니다. LangGraph `astream`의 updates·custom 모드로 노드 완료와 채점 복제본 진행(n/3)을 받고, 먼저 끝나는 맞춤법 결과는 바로 보냅니다. 한도 초과는 스트림을 열기 전에 429로, 스트림 중 실패는 `error` 이벤트로 알리고, 스트림 안의 LLM 호출도 미터링합니다.

### 비동기 채점 작업 큐 (Redis Streams)

- **문제**: 채점을 요청한 API 프로세스가 끝까지 돌려서, 채점이 몰리면 LLM 동시 호출을 제한할 수 없고 새로고침·네트워크 끊김·재배포에 채점이 같이 사라졌습니다.
- **해결** ([docs/GRADING_QUEUE.md](docs/GRADING_QUEUE.md)): API는 작업을 **Redis Streams**에 넣고 바로 `202`를 돌려주고, 별도 **워커 컨테이너**가 컨슈머 그룹으로 꺼내 채점합니다. 진행 이벤트는 작업별 스트림에 쌓여 SSE로 중계되고, 끊겨도 `Last-Event-ID`로 이어 받습니다.
  - 결과 저장 뒤에 ack(at-least-once). 죽은 워커의 작업은 `XAUTOCLAIM`으로 다른 워커가 회수하고, 최대 시도를 넘으면 dead letter로 보냅니다.
  - 동시 채점 수 = 워커 수 × 동시성이라 `--scale worker=N`으로 늘립니다. 큐는 인터페이스 뒤에 있어 Kafka로 바꿀 수 있습니다.
  - 미터링과 연결: 대기 중인 작업도 한도에 잡히고, 워커는 큐에 넣을 때 만든 사용량 행을 채웁니다.
- **부하 테스트** ([docs/LOAD_TEST.md](docs/LOAD_TEST.md)): k6로 30명이 동시에 채점하는 상황을 지연·rate limit을 흉내 낸 가짜 LLM에 붙여 쟀습니다. 기존 동기 SSE는 **0/30** 성공(DB 커넥션 풀 교착으로 다른 API까지 멈춤), 교착을 고쳐도 공급자 429 폭주로 2/30이었고, 큐는 워커 1개(파이 설정)에서 **30/30**, 429 0회, 다른 API p95 8ms였습니다. 워커 2개면 채점 완료 p95가 126초 → 67초로 줄었습니다.

### 트러블슈팅: 동시 채점 시 DB 커넥션 풀 교착

직접 추가한 채점 SSE·미터링 코드에서 생긴 문제를 부하 테스트로 찾아 고친 사례입니다.

- **문제**: k6로 30명이 동시에 채점하자 **0/30** 성공. 30초 뒤 전부 `QueuePool limit ... timed out`으로 실패했고, 그동안 채점과 무관한 문제 목록 API도 멈췄습니다. 5명까지는 정상, 10명부터 무너졌습니다.
- **원인** (`pg_stat_activity`에서 커넥션 10개가 전부 `idle in transaction`인 것을 확인):
  1. SSE 엔드포인트가 인증에 쓴 요청 DB 세션을 스트림이 끝날 때까지(약 10초) 붙잡았습니다.
  2. 같은 요청이 한도 확인·미터링용으로 커넥션을 하나 더 열어, 요청 하나가 커넥션 2개를 썼습니다.
  3. 미터링 DB 호출을 `async` 코드에서 동기로 불러, 풀이 차면 **이벤트 루프 자체가 커넥션을 기다리며 멈췄습니다.** 커넥션을 돌려줄 다른 요청도 같은 루프에서 진행하지 못해 서로 기다리는 교착이 됐습니다.
- **해결**:
  - 스트림을 돌려주기 전에 요청 세션을 닫아 커넥션을 반납하고, 요청당 커넥션을 1개로 줄였습니다.
  - `async` 경로의 동기 DB 호출(미터링, 결과 저장, 작업 등록)은 `asyncio.to_thread`로 옮기고, LLM을 기다리는 동안에는 커넥션을 붙잡지 않게 했습니다.
  - 교착을 고쳐도 30명 × LLM 5회가 한꺼번에 나가 공급자 429가 폭주(733회 중 677회)해서, 채점을 Redis Streams 큐 + 워커로 옮겨 LLM 동시 호출을 `워커 수 × 동시성`으로 묶었습니다.
  - 같은 테스트에서 redis-py 8의 기본 `socket_timeout`(5초)이 15초짜리 `XREAD BLOCK`을 끊는 버그도 찾아 고치고 회귀 테스트를 넣었습니다.
- **결과**: **30/30** 성공, 공급자 429 0회, 다른 API p95 8ms. 워커를 2개로 늘리면 채점 완료 p95가 126초 → 67초로 줄었습니다.
- **AsyncSession으로 전부 옮기지 않은 이유**: CRUD 계층 전체가 동기 SQLModel이라 전환 범위가 큰 데 비해, 문제는 "async 경로에서 동기 DB 호출이 루프를 막는 몇 군데"였습니다. 그 경계만 스레드로 옮기는 편이 작고 검증하기 쉬웠고, 채점 동시성은 큐가 따로 제한합니다.
- 수치는 지연(채점 6초, 가드레일 1초)과 rate limit(동시 12개)을 흉내 낸 가짜 LLM에 실제 앱을 붙여 잰 값입니다. 재현 방법과 전체 표는 [docs/LOAD_TEST.md](docs/LOAD_TEST.md).

### 채점 지연·비용 최적화

- **해결** ([docs/LATENCY_COST.md](docs/LATENCY_COST.md)): 채점 프롬프트·모델은 그대로 두고 호출 순서와 중복만 줄였습니다.
  - 입력 가드레일을 맞춤법·채점과 **동시에** 시작해 LLM 왕복 한 번을 임계 경로에서 뺐습니다(가짜 LLM 기준 p50 8.8초 → 7.3초). 차단된 입력의 채점 결과는 버립니다.
  - 같은 문제·기준·답안이면 이전 결과를 쓰는 **결과 캐시**: 재채점 0.02초, LLM 호출 0번.
  - 문제별 `prompt_cache_key`와 복제본 시차 옵션으로 공급자 프롬프트 캐시(입력 1/10 가격)를 노리고, 가드레일만 더 싼 모델·낮은 추론 강도로 돌릴 수 있게 했습니다. 판단이 바뀌지 않는지 확인하는 스크립트를 함께 두었습니다.
  - **실측**(실제 OpenAI, 10건): 채점 p50 **19.95초**, 건당 **$0.0077**, 입력 토큰의 **52.8%**가 프롬프트 캐시 적중. 비용의 80%가 출력 토큰이라 지연을 늘리는 복제본 시차는 끈 채로 두었습니다. 병렬 가드레일은 채점과 겹친 입력 가드레일 약 4초를 임계 경로에서 뺀 것으로 추정합니다.

### CI/CD와 셀프 호스팅 배포

- **CI** ([ci.yml](.github/workflows/ci.yml)): PR과 `main` 푸시마다 Ruff lint/format, 백엔드 pytest, 프론트 빌드, Docker 이미지 빌드.
- **CD** ([deploy.yml](.github/workflows/deploy.yml)): `main`의 CI가 통과하면 라즈베리파이의 self-hosted runner가 fast-forward로 코드를 받고, `docker compose up --build --wait` 후 내부·공개 주소 헬스체크를 합니다. 실패하면 직전 커밋으로 자동 롤백합니다.
- **배포**: 비용을 들이지 않으려고 집의 라즈베리파이(ARM64)에서 운영합니다. Cloudflare Named Tunnel은 파이에서 바깥으로 나가는 연결만 쓰므로 공유기 포트를 열지 않습니다. DB는 Supabase에 두어 파이에는 상태가 거의 없습니다.

### UI/UX

- 새 디자인 테마로 랜딩, 문제 선택, 채점 결과, 주간 분석 화면을 다시 구성하고 모바일 사이드바를 추가했습니다. Google OAuth 동의 화면용 개인정보처리방침 페이지(`/privacy`)도 추가했습니다.

<!-- TODO(스크린샷): 기능별 화면을 docs/images/ 에 넣으세요. -->
| 채점 결과 | 튜터 채팅 | 주간 분석 |
| --- | --- | --- |
| ![채점](docs/images/grading.png) | ![튜터](docs/images/tutor.png) | ![주간 분석](docs/images/weekly.png) |

---

## 기술 스택

| 영역 | 사용 기술 |
| --- | --- |
| AI / LLM | LangGraph, LangChain, OpenAI 호환 API(스트리밍), ChromaDB, Langfuse, bareunpy, tenacity |
| AI 평가 | DeepEval, Ragas, Plotly |
| Backend | Python 3.14, FastAPI, SQLModel(SQLAlchemy), Alembic, PyJWT, httpx |
| Database | PostgreSQL 17 (Supabase / 로컬 Docker), Redis 7 (Streams, 작업 큐) |
| Frontend | React, Vite, React Router, Recharts |
| Infra | Docker Compose, k6, nginx, Cloudflare Tunnel, Raspberry Pi, GitHub Actions(CI/CD), uv 워크스페이스, Ruff |

---

## 실행 방법

Docker Desktop이 필요합니다.

```bash
cp backend/.env.example backend/.env    # JWT_SECRET_KEY, OAUTH_GOOGLE_* 등 입력
cp agent/.env.example agent/.env        # OPENAI_API_KEY, BASE_URL 등 LLM 설정 입력
docker compose up -d --build            # db(Postgres) + redis + backend:8000 + worker + frontend:5173
```

http://localhost:5173 에서 접속합니다. 첫 실행 때 스키마가 만들어지고 기본 문제가 자동으로 들어갑니다.

<details>
<summary>로컬 검사 (CI와 동일)</summary>

```bash
uv sync --all-packages
uvx ruff check . && uvx ruff format --check .
uv run --package backend pytest backend/tests -q
cd frontend && npm ci && npm run build
```

</details>

---

## 문서

| 문서 | 내용 |
| --- | --- |
| [agent/README.md](agent/README.md) | 에이전트 구조, 채점 모델 벤치마크, RAG 평가, Langfuse |
| [docs/OAUTH.md](docs/OAUTH.md) | Google OAuth(PKCE) 흐름과 설정 |
| [docs/ENVIRONMENTS.md](docs/ENVIRONMENTS.md) | 개발·운영 환경 분리, 환경별 설정, 운영 DB 보호 장치 |
| [docs/DATABASE.md](docs/DATABASE.md) | Postgres·Supabase 설정, Alembic, 시드, 데이터 이전 |
| [docs/AI_USAGE.md](docs/AI_USAGE.md) | AI 사용량 미터링과 일일 한도 |
| [docs/GRADING_SSE.md](docs/GRADING_SSE.md) | 채점 진행 상황 SSE |
| [docs/GRADING_QUEUE.md](docs/GRADING_QUEUE.md) | 비동기 채점 작업 큐(Redis Streams), 워커, 재처리·dead letter |
| [docs/LATENCY_COST.md](docs/LATENCY_COST.md) | 채점 지연·비용 최적화(병렬 가드레일, 결과·프롬프트 캐시)와 측정 방법 |
| [docs/LOAD_TEST.md](docs/LOAD_TEST.md) | k6 부하 테스트: 동기 SSE vs 큐, 찾아 고친 교착 문제, 재현 방법 |
| [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md) | 라즈베리파이 배포, Cloudflare Tunnel, GitHub Actions 자동 배포(CD) |
| [docs/DEMO.md](docs/DEMO.md) | 터널로 외부 공개 데모 띄우기 |
| [agent/README.md](agent/README.md) | LangGraph 에이전트 구조, 채점 모델 벤치마크, RAG 평가, Langfuse |

