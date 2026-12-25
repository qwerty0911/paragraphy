# 개발·운영 환경 분리

| | 개발 | 운영 |
| --- | --- | --- |
| 위치 | Mac의 Docker | 라즈베리파이, https://paragraphy.bkkim.dev |
| compose | `docker-compose.yml` | `docker-compose.prod.yml` |
| 브랜치 | `dev` (CI만) | `main` (CI 통과 후 자동 배포) |
| `APP_ENV` | `development` | `production` |
| DB | 로컬 `db` 컨테이너 | Supabase (Session pooler) |
| Redis | Mac의 `redis` 컨테이너 | 파이의 `redis` 컨테이너 |
| `JWT_SECRET_KEY` | 개발용 값 | 운영용 값 |
| Google OAuth 클라이언트 | 개발용 (`http://localhost:5173/...`) | 운영용 (`https://paragraphy.bkkim.dev/...`) |
| `FRONTEND_URL` 등 주소 | `localhost:5173` | 공개 주소 |
| Langfuse 환경 | `development` | `production` |
| 터널 토큰(루트 `.env`) | 두지 않는다 | `CLOUDFLARE_TUNNEL_TOKEN` |
| 설정 예시 | `backend/.env.example` | `backend/.env.production.example` |

`APP_ENV`와 Langfuse 환경은 compose 파일이 정한다. `.env`에 넣을 필요가 없다.

## 운영 DB 보호 장치

서버가 켜질 때 Alembic 마이그레이션이 자동 적용된다. 그래서 개발 서버가 운영 DB에 붙으면
개발 중인 스키마가 운영에 바로 반영되고, 운영 서버는 모르는 리비전 때문에 켜지지 않을 수 있다.

- **개발**: `DATABASE_URL`이 로컬이 아니면 서버·워커·Alembic이 **연결 전에** 멈춘다.
  `APP_ENV`가 없거나 모르는 값일 때도 개발로 본다(`uv run`으로 직접 실행할 때 포함).
- **운영**: 주소가 localhost이거나 `JWT_SECRET_KEY`가 비어 있으면 로그에 경고만 남기고 켜진다.

구현은 `backend/src/backend/environment.py`, 검사 위치는 `orm/session.py`의 `build_engine()`.

일회성 작업으로 꼭 원격 DB에 붙어야 하면 그 명령에만 허용한다. `.env`에는 넣지 않는다.

```bash
docker compose run --rm -e ALLOW_REMOTE_DB=true backend <명령>
```

## 설정이 맞는지 보기

```bash
# 개발(Mac): development / db
docker compose exec backend python -c "from backend.environment import app_env; from backend.orm.session import db_engine; print(app_env(), db_engine.url.host)"

# 운영(파이): production / ...pooler.supabase.com
docker compose -f docker-compose.prod.yml exec backend python -c "from backend.environment import app_env; from backend.orm.session import db_engine; print(app_env(), db_engine.url.host)"

# 운영 설정 경고 확인(없어야 정상)
docker compose -f docker-compose.prod.yml logs backend | grep "APP_ENV=production"
```

## 아직 공유되는 것

- **Langfuse 프롬프트**: 기록은 환경별로 나뉘지만 프롬프트는 같은 프로젝트를 쓰면 공유된다.
  `agent/scripts/register_prompts.py`를 개발에서 돌리면 운영에도 영향을 줄 수 있다. 완전히 나누려면
  개발용 Langfuse 프로젝트를 만들고 Mac의 `agent/.env` 키를 바꾼다.
- **OpenAI·bareun 키**: 같은 키를 쓰면 비용과 한도를 함께 쓴다. 개발용 키를 따로 만들면 나눠 볼 수 있다.
