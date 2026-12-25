# CLAUDE.md

Paragraphy: 한국어 논술 답안 AI 채점·튜터링 서비스.
사용자와는 **한국어로** 소통한다.

## 구조

uv 워크스페이스(Python 3.14) + Vite/React 프론트엔드.

| 경로 | 내용 |
| --- | --- |
| `backend/` | FastAPI + SQLModel(SQLAlchemy). 진입점 `backend/server.py`, 코드 `backend/src/backend/` (routers, orm, schema, services) |
| `backend/migrations/` | Alembic 마이그레이션 (`alembic.ini`는 `backend/`에 있음) |
| `agent/` | LangGraph 에이전트 (채점·루브릭·튜터·추천·주간 리포트). 자세한 건 `agent/README.md` |
| `shared/` | backend ↔ agent 공용 입출력 계약 (`shared.schema`, `shared.protocol`) |
| `frontend/` | Vite + React (react-router, recharts). API 호출은 `src/api/client.js`, 테마는 `src/styles/theme.css` |
| `essay_problems/` | 기본 논술 문제·채점기준 원본 (서버 시작 시 DB로 시드). 저작권 때문에 **커밋하지 않고** 로컬·서버에만 둔다 |
| `docs/` | `DATABASE.md`, `OAUTH.md`, `DEMO.md`, `ENVIRONMENTS.md`(개발·운영 분리), `DEPLOY_PI.md`(라즈베리파이 배포, `docker-compose.prod.yml`) |

## 실행

Docker는 사용자 Mac에서만 돈다. 코드를 고친 뒤에는 실행 명령을 안내만 하고, 확인은 사용자가 한다.

```bash
docker compose up -d --build          # db(Postgres 17) + redis + backend:8000 + worker + frontend:5173
docker compose up -d --force-recreate backend   # .env 수정 후 반영
docker compose down -v                # DB까지 완전 초기화 (다음 시작 때 스키마 생성 + 문제 자동 시드)
```

- 브라우저는 `/api`로만 요청하고 Vite 프록시가 backend로 넘긴다 (`VITE_API_BASE_URL=/api`).
- 로컬 Postgres는 `localhost:5433`, Redis는 `localhost:6380`에서 접속 가능.
- 채점은 비동기 작업이다: API가 Redis Streams에 넣고 `worker` 컨테이너가 처리한다 (`docs/GRADING_QUEUE.md`). 워커는 핫리로드가 없으니 워커 쪽 코드를 고치면 `docker compose restart worker`를 안내한다. `REDIS_URL`이 없으면 API 안의 메모리 큐로 돈다(테스트).
- Docker Desktop이 켜져 있어야 하고, 5173 포트를 다른 node 앱이 잡고 있는 경우가 있다.

## 검사 (CI와 동일: `.github/workflows/ci.yml`)

```bash
uv sync --all-packages
uvx ruff check .
uvx ruff format --check .
uv run --package backend pytest backend/tests -q   # 임시 SQLite로 실제 앱을 띄워 테스트
cd frontend && npm ci && npm run build
```

테스트를 Postgres로 돌리려면 `TEST_DATABASE_URL`에 빈 테스트 DB 주소를 넣는다.

## 데이터베이스

- **개발과 운영은 분리한다** (`docs/ENVIRONMENTS.md`). 개발(Mac)은 로컬 Postgres(`db` 컨테이너), 운영(파이)은 Supabase. 주소는 각자의 `backend/.env` `DATABASE_URL`에 넣고 compose에서 덮어쓰지 않는다.
- `APP_ENV`는 compose가 정한다(`docker-compose.yml`=development, `docker-compose.prod.yml`=production). 개발에서 원격 DB에 붙으려 하면 서버·워커·Alembic이 멈춘다(`backend/src/backend/environment.py`). 이 장치를 우회하는 설정(`ALLOW_REMOTE_DB`)을 `.env`에 넣지 않는다.
- **스키마 변경은 반드시 Alembic 마이그레이션으로.** `models.py`를 고쳤으면 `backend/`에서
  `uv run alembic revision --autogenerate -m "설명"` 후 생성된 파일을 검토한다. 서버 시작 시 `upgrade head`가 자동 실행된다.
- 앱은 KST naive datetime을 저장한다 (Postgres 세션은 `SET TIME ZONE Asia/Seoul`).
- **초기 문제는 `essay_problems/`에서 멱등 시드한다** (`backend/src/backend/misc/db_loader.py`, 없으면 넣기). DB를 초기화해도 기본 문제가 항상 들어가야 하며, 중복 삽입이 생기면 안 된다.

## 인증

- 로그인은 **Google OAuth + 게스트만** 지원한다. 아이디/비밀번호 가입·로그인은 제거됐으니 되살리지 않는다 (`password_hash` 컬럼은 DB 호환용으로만 남아 있음).
- JWT는 `Authorization: Bearer`. AI 호출은 사용자별로 DB에 미터링되고 일일 한도(요청 수·토큰)가 있다. 새 AI 엔드포인트에는 `dependencies=[ai_metered("기능명")]`을 붙인다 (`docs/AI_USAGE.md`).
- 관리자는 `ADMIN_EMAILS` 허용 목록 + Google이 확인한 이메일(`oauth_accounts.email`)로 판단한다. 사용자가 바꿀 수 있는 `users.email`로 권한을 주지 않는다. 새 관리자 API는 `routers/admin.py`(라우터 전체에 `require_admin`)에 둔다 (`docs/ADMIN.md`).
- OAuth 계정은 Google `sub`로 연결하고, 이메일로 기존 계정과 자동 병합하지 않는다. 자세한 흐름은 `docs/OAUTH.md`.

## Git 규칙

- 작업은 **`dev` 브랜치**에서 한다. 편집 전에 `git branch --show-current`로 확인. 사용자가 확인한 뒤 `main`에 병합한다.
- 커밋 메시지: Conventional Commits 형식 + 한국어 설명. 예) `feat(ui): 모바일 사이드바 메뉴 토글 추가`, `fix(email): 465(SSL) 포트 지원`
  - 타입: feat, fix, refactor, chore, docs, test / 스코프 예: auth, db, ui, report, email, agent
- **비밀 파일 커밋 금지**: `backend/.env`, `agent/.env`, `frontend/.env` 등. 새 환경변수는 해당 `.env.example`에 자리표시자로만 추가한다.
- `essay_problems/`, `설계문서/`, `논술문서 텍스트/`는 저장소에서 제외한다 (`.gitignore`). `db/`(옛 SQLite), `agent/chroma_data/`도 커밋하지 않는다.

## UI 작업

- UI/UX 작업은 **`ui-ux-pro-max` 스킬**을 사용한다.
- 현재 디자인 기준은 `frontend/src/styles/theme.css` (흰 사이드바 테마). `legacy.css`는 옛 스타일.
