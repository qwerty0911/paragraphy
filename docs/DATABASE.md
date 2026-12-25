# 데이터베이스 (PostgreSQL / Supabase)

> 개발 환경에서 원격 DB 주소를 넣으면 서버가 켜지지 않는다. 개발·운영 분리는 [ENVIRONMENTS.md](ENVIRONMENTS.md) 참고.

`backend/.env` 의 `DATABASE_URL` 한 줄로 DB를 고른다. 코드는 SQLite·PostgreSQL 둘 다 지원한다.

| 용도 | DATABASE_URL |
|---|---|
| 로컬 개발 (docker compose 의 `db` 컨테이너, 기본) | `postgresql://paragraphy:paragraphy@db:5432/paragraphy` |
| 운영 (Supabase, 파이에서만) | 대시보드 **Connect → Session pooler** 주소 |
| 컨테이너 없이 `uv run` | `postgresql://paragraphy:paragraphy@localhost:5433/paragraphy` |
| 테스트 | 임시 SQLite (`backend/tests/conftest.py`), `TEST_DATABASE_URL` 로 Postgres 지정 가능 |

- `postgres://`, `postgresql://` 주소는 자동으로 psycopg 3 드라이버로 붙는다.
- 로컬이 아닌 Postgres 주소에는 `sslmode=require` 가 자동으로 붙는다.
- 앱은 한국 시각(KST)을 timezone 없는 컬럼에 저장해 왔으므로 Postgres 연결마다 `SET TIME ZONE 'Asia/Seoul'` 을 실행해 SQLite 시절과 같은 값을 저장·조회한다.

## Supabase 연결 방식

Supabase Connect 화면에는 세 가지 주소가 있다.

- **Direct connection**: IPv6 전용(IPv4는 유료 애드온)이라 집 인터넷·Docker Desktop·라즈베리파이에서 안 붙는 경우가 많다.
- **Transaction pooler (6543)**: 서버리스용. 연결마다 `SET` 이 유지되지 않고 prepared statement를 못 써서 이 앱에는 맞지 않는다.
- **Session pooler (5432)**: IPv4, 상시 실행 서버용. **이걸 쓴다.**

사용자 이름이 `postgres.<project-ref>` 형식인지 확인하고, 비밀번호에 `@ : / ? #` 같은 문자가 있으면 퍼센트 인코딩한다(예: `@` → `%40`).

## 스키마 변경 = Alembic

스키마는 `backend/migrations` 의 Alembic 리비전으로 관리한다. 서버가 시작될 때 `alembic upgrade head` 가 자동 실행된다.

- `0001_baseline_schema`: SQLite 시절 구조를 그대로 옮긴 기준점.
- Alembic 도입 전에 만든 SQLite DB는 시작 시 예전 보정(컬럼 추가 등)을 한 번 적용한 뒤 `0001` 로 stamp 된다.

`models.py` 를 바꿨다면:

```bash
docker compose exec backend alembic revision --autogenerate -m "무엇을 바꿨는지"   # 로컬 DB와 비교
# 생성된 파일(backend/migrations/versions/)을 열어 확인한 뒤
docker compose restart backend   # 시작할 때 로컬 DB에 적용된다
```

## 기본 문제 자동 시드

서버가 시작될 때마다 `essay_problems/` 의 기출문제·채점기준을 DB에 넣는다(`backend/misc/db_loader.py`).

- `essay_problems/` 는 저작권 때문에 저장소에 없다. 폴더가 없거나 비어 있으면 시드를 건너뛰고 서버는 그대로 뜬다.
- (제목, 대학, 연도)가 같은 기본 문제가 있으면 새로 만들지 않는다 → 재시작·초기화해도 중복 없음.
- 파일 내용이 바뀐 경우에만 문제·채점기준을 갱신한다.
- 로컬 DB 완전 초기화: `docker compose down -v && docker compose up -d` → 빈 DB에 스키마 생성 + 기본 문제 시드.

## 기존 SQLite 데이터 옮기기 (일회성)

`db/database.db` 의 데이터를 `DATABASE_URL` 이 가리키는 Postgres로 복사한다. UUID를 그대로 옮겨서 답안·결과 연결이 유지된다. 원본 파일은 바꾸지 않는다.

```bash
docker compose up -d db
docker compose run --rm backend python -m backend.misc.migrate_sqlite_to_postgres --dry-run   # 건수만 확인
docker compose run --rm backend python -m backend.misc.migrate_sqlite_to_postgres
```

대상 DB에 이미 데이터가 있으면(예: 서버가 먼저 떠서 기본 문제가 들어감) 멈춘다. 대상 데이터를 지우고 옮기려면 `--replace` 를 붙인다.

## 참고

- 학습 자료 RAG 벡터 DB(ChromaDB)는 그대로 둔다. pgvector 로 합치는 것은 나중 선택사항.
- Supabase에서 Data API를 끄고 RLS 자동 활성화를 켜 두었다. 백엔드는 테이블 소유자(`postgres`)로 직접 붙으므로 RLS 정책 없이도 동작하고, 외부(anon 키)로는 테이블에 접근할 수 없다.
- Supabase 무료 프로젝트는 일주일 동안 요청이 없으면 일시 정지된다. 대시보드에서 다시 켤 수 있다.
