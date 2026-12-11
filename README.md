# Paragraphy · AI 논술 채점·튜터링 서비스

> 대학 논술 답안을 쓰면 AI가 채점 기준(루브릭)에 따라 점수와 피드백을 주고,
> 튜터와 대화하며 고쳐 쓸 수 있는 한국어 논술 학습 서비스입니다.

<!-- TODO(데모): 데모 앱 주소가 정해지면 아래 두 줄의 주소를 바꾸고 이 주석을 지우세요. -->
**🔗 데모: [데모 링크 준비 중](https://DEMO_URL_HERE)** · Google 계정 또는 게스트로 바로 써볼 수 있습니다.
<!-- 예: **🔗 데모: [https://paragraphy.example.com](https://paragraphy.example.com)** -->

<!-- TODO(스크린샷): 대표 화면(채점 결과 화면 추천)을 docs/images/main.png 로 저장하세요. -->
<p align="center">
  <img src="docs/images/main.png" alt="Paragraphy 채점 결과 화면" width="860">
</p>


---

## 주요 기능

- **AI 채점**: 대학별 기출 문제와 채점 기준에 따라 답안을 항목별로 점수 매기고 근거와 피드백을 줍니다. 맞춤법 검사(바른 API) 결과도 함께 보여줍니다.
- **AI 튜터**: 채점 결과를 바탕으로 튜터와 실시간 대화(WebSocket 스트리밍)를 합니다. 가드레일이 부적절한 입력과 "대신 써 달라"는 요청을 막습니다.
- **문제 추천**: 키워드로 기출 제시문을 찾는 하이브리드 RAG(ChromaDB + 키워드 검색)로 연습할 문제를 추천합니다.
- **주간 분석 리포트**: 최근 답안을 모아 강점·약점을 분석한 리포트를 만들고, 매주 메일로 보냅니다.

<!-- TODO(스크린샷): 기능별 화면을 docs/images/ 에 넣고 아래 표의 파일명을 맞추세요. -->
| 채점 결과 | 튜터 채팅 | 주간 분석 |
| --- | --- | --- |
| ![채점](docs/images/grading.png) | ![튜터](docs/images/tutor.png) | ![주간 분석](docs/images/weekly.png) |

---

## 아키텍처

```mermaid
flowchart LR
    User([사용자 브라우저])

    subgraph FE[Frontend]
        React[React + Vite<br/>react-router · recharts]
    end

    subgraph BE[Backend · FastAPI]
        API[REST API<br/>/auth · /problems · /results · /skill-reports]
        WS[Tutor WebSocket<br/>스트리밍]
        Auth[JWT · Google OAuth PKCE<br/>게스트 · Rate limit]
        Sched[주간 리포트 스케줄러]
    end

    subgraph AG[Agent · LangGraph]
        Grading[채점 그래프]
        Tutor[튜터 그래프]
        Rubric[루브릭 생성]
        Recommend[문제 추천 RAG]
        Report[주간 리포트]
        Guard[가드레일 노드]
    end

    DB[(PostgreSQL<br/>Supabase / 로컬)]
    Chroma[(ChromaDB<br/>제시문 벡터)]
    LLM[[OpenAI 호환 LLM<br/>스트리밍]]
    Bareun[[바른 맞춤법 API]]
    Langfuse[[Langfuse<br/>트레이싱·프롬프트]]
    Google[[Google OAuth]]
    SMTP[[SMTP 메일]]

    User -->|/api| React
    React -->|HTTP /api| API
    React <-->|WebSocket| WS
    API --- Auth
    Auth <--> Google
    API --> AG
    WS --> Tutor
    Sched --> Report
    Sched --> SMTP
    API <--> DB
    Recommend --> Chroma
    Grading --> Bareun
    AG --> LLM
    AG -.-> Langfuse
```

- 브라우저는 `/api` 하나로만 요청하고, Vite 개발 서버(운영에서는 nginx)가 백엔드로 넘깁니다. 그래서 주소 하나로 프론트, API, WebSocket이 모두 동작합니다.
- `backend`(FastAPI)와 `agent`(LangGraph)는 uv 워크스페이스의 별도 패키지이고, 둘 사이의 입출력 계약은 `shared` 패키지에 둡니다.

---

## 기술 스택

| 영역 | 사용 기술 |
| --- | --- |
| AI / LLM | LangGraph, LangChain, OpenAI 호환 API(스트리밍), ChromaDB(하이브리드 RAG), Langfuse, bareunpy, tenacity |
| AI 평가 | Ragas(RAG 검색 평가), DeepEval(채점 모델 비교) |
| Backend | Python 3.14, FastAPI, SQLModel(SQLAlchemy), Alembic, PyJWT, httpx |
| Database | PostgreSQL 17 (로컬 Docker / Supabase) |
| Frontend | React, Vite, React Router, Recharts |
| 인프라 | Docker Compose, GitHub Actions(CI), uv 워크스페이스, Ruff |

---


### 1. 인증과 보안: 누구나 접근 가능한 API → 실제 로그인과 남용 방지

- **문제**: 원래 로그인은 비밀번호 없이 사용자 이름을 base64로 인코딩한 값을 토큰으로 썼습니다. 이름만 알면 누구든 다른 사람으로 로그인해 답안과 리포트를 볼 수 있었고, 서버의 `git pull`을 실행하는 배포 웹훅도 인증 없이 열려 있었습니다.
- **해결**
  - 서명·만료를 검증하는 **JWT**(HS256, `Authorization: Bearer`)로 바꿨습니다. 브라우저가 헤더를 못 싣는 WebSocket은 토큰을 쿼리로 받아 같은 검증 로직을 씁니다.
  - **Google OAuth 로그인**: Authorization Code + **PKCE**, `state` 쿠키로 CSRF 방지, 토큰을 URL에 노출하지 않도록 60초짜리 **일회용 교환 코드**를 거쳐 JWT를 발급합니다. 계정은 Google `sub`로 연결하고 이메일만으로 자동 병합하지 않습니다. ([docs/OAUTH.md](docs/OAUTH.md))
  - **게스트 로그인**: 가입 없이 체험할 수 있게 하되, LLM 비용을 막기 위해 게스트의 AI 호출을 24시간당 `GUEST_AI_DAILY_LIMIT`회로 제한합니다.
  - **Rate limit**: 게스트 생성, OAuth 로그인 시작, 신규 계정 생성에 IP 기준 슬라이딩 윈도 속도 제한을 걸었습니다.
  - **배포 웹훅 HMAC 검증**: GitHub `X-Hub-Signature-256`을 `hmac.compare_digest`로 검증합니다.
  - 비밀번호를 저장하지 않도록 아이디/비밀번호 로그인은 제거하고 Google + 게스트만 남겼습니다.
- **결과**: 인증·OAuth 흐름을 `pytest`로 검증합니다(`backend/tests/test_auth.py`, `test_oauth.py`).

### 2. 데이터베이스: SQLite 파일 → PostgreSQL(Supabase) + Alembic

- **문제**: 컨테이너 안의 SQLite 파일 하나에 데이터가 있어 배포·백업·동시 접속에 불리했고, 스키마 변경 이력이 없었습니다.
- **해결**
  - `DATABASE_URL` 하나로 SQLite / 로컬 Postgres / Supabase를 전환하도록 정리했습니다.
  - **Alembic**을 도입해 스키마를 마이그레이션으로 관리하고, 서버 시작 시 `upgrade head`를 자동 실행합니다. 기존 SQLite DB는 baseline으로 stamp합니다.
  - 기본 논술 문제는 `essay_problems/`에서 **멱등 시드**(없을 때만 삽입)해, DB를 초기화해도 중복 없이 항상 들어가게 했습니다.
  - 기존 데이터를 옮기는 일회성 스크립트(`--dry-run` 지원)를 만들었습니다.
- **결과**: 시드 멱등성을 테스트로 확인합니다(`backend/tests/test_db_seed.py`). ([docs/DATABASE.md](docs/DATABASE.md))

### 3. LLM 안정성: 긴 답안 채점 실패 → 스트리밍 호출

- **문제**: 긴 답안을 채점하면 응답이 잘려 실패했습니다. 원인은 게이트웨이의 비스트리밍 응답 2,000토큰 제한과 최대 토큰 미지정이었습니다.
- **해결**: 최대 토큰(`AI_CLOUD_MAX_TOKENS`)을 명시하고, 모든 LLM 호출을 **스트리밍**으로 받아 조립하도록 바꿨습니다(`AI_CLOUD_STREAMING`으로 전환 가능).
- **결과**: 긴 답안도 채점이 끝까지 완료됩니다.

### 4. CI: 수동 확인 → GitHub Actions

- PR과 `main` 푸시마다 **Ruff lint/format 검사, 백엔드 pytest, 프론트 빌드, Docker 이미지 빌드**를 자동으로 돌립니다. ([.github/workflows/ci.yml](.github/workflows/ci.yml))

### 5. UI/UX 리디자인

- 새 디자인 테마(흰 사이드바)를 적용하고 랜딩, 문제 선택, 채점 결과, 주간 분석 화면을 다시 구성했습니다.
- 모바일 사이드바 토글을 추가하고, 결과 패널 탭이 길면 아래가 잘리던 문제를 고쳤습니다.

### 그 밖의 수정

- 주간 리포트를 직접 만들 때 최근 7일 기준으로 집계하도록 수정
- 메일 발송 실패 원인을 로그로 남기고 465(SSL) 포트 지원

---

## 실행 방법

Docker Desktop이 필요합니다.

```bash
cp backend/.env.example backend/.env    # JWT_SECRET_KEY, OAUTH_GOOGLE_* 등 입력
cp agent/.env.example agent/.env        # OPENAI_API_KEY, BASE_URL 등 LLM 설정 입력
docker compose up -d --build            # db(Postgres) + backend:8000 + frontend:5173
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
| [docs/OAUTH.md](docs/OAUTH.md) | Google OAuth(PKCE) 흐름과 설정 |
| [docs/DATABASE.md](docs/DATABASE.md) | Postgres·Supabase 설정, Alembic, 시드, 데이터 이전 |
| [docs/DEMO.md](docs/DEMO.md) | 터널로 외부 공개 데모 띄우기 |
| [agent/README.md](agent/README.md) | LangGraph 에이전트 구조, 채점 모델 벤치마크, RAG 평가, Langfuse |
