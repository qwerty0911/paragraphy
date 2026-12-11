# 라즈베리파이 배포 가이드

라즈베리파이에서 프로덕션 빌드로 앱을 띄운다. DB는 Supabase(Postgres)를 쓰므로
파이에는 백엔드와 웹(nginx) 컨테이너만 돈다.

```
브라우저 ──▶ 파이 :8080  web(nginx: 빌드된 정적 파일 + gzip)
                          └─ /api/* (튜터 WebSocket 포함) ─▶ backend(FastAPI :8000)
                                                               └─▶ Supabase Postgres (Session pooler)
```

- 개발용 `docker-compose.yml`(Vite dev 서버, 로컬 Postgres)과 달리 `docker-compose.prod.yml`은
  소스 마운트 없이 production 이미지로 돈다.
- 백엔드가 시작될 때 Alembic `upgrade head`가 자동 실행되고, `essay_problems/`의 기본 문제가 멱등 시드된다.
- 웹은 기본적으로 파이 자신(`127.0.0.1:8080`)에만 열린다. 외부 공개(도메인 + Cloudflare Tunnel)는 다음 단계.

## 0. 파이 준비 (한 번만)

```bash
uname -m            # aarch64 여야 한다 (64비트 OS)
free -h             # RAM 4GB 이상이면 파이에서 바로 빌드. 2GB 이하면 아래 6번 참고

# Docker 설치 후 다시 로그인
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
exit
```

다시 접속해서 `docker run --rm hello-world` 가 되면 준비 완료.

## 1. 코드 받기

```bash
# 파이에서
git clone -b dev https://github.com/qwerty0911/paragraphy.git ~/paragraphy
cd ~/paragraphy
```

## 2. 설정 파일 옮기기

`.env`와 RAG 데이터는 git에 없으니 맥에서 복사한다.

```bash
# 맥의 프로젝트 폴더에서 (<파이IP>는 파이에서 `hostname -I` 로 확인)
scp backend/.env pi@<파이IP>:~/paragraphy/backend/.env
scp agent/.env   pi@<파이IP>:~/paragraphy/agent/.env
scp -r agent/chroma_data pi@<파이IP>:~/paragraphy/agent/    # 맥에 있을 때만
```

파이에서 `nano backend/.env` 로 배포용 값만 바꾼다.

| 키 | 파이에서 넣을 값 |
| --- | --- |
| `DATABASE_URL` | Supabase 대시보드 Connect → **Session pooler** 주소 (비밀번호 채운 것) |
| `JWT_SECRET_KEY` | `openssl rand -hex 32` 결과. 비우면 재시작마다 전원 로그아웃 |
| `OAUTH_REDIRECT_BASE_URL` | `http://localhost:8080/api` (지금 단계. 공개 주소가 생기면 `https://<주소>/api`) |
| `FRONTEND_URL` | `http://localhost:8080` |
| `CORS_ORIGIN` | `http://localhost:8080` |
| `PROBLEM_PATH` | 비워 둔다 (이미지에 포함된 경로를 쓴다) |
| `DEPLOY_WEBHOOK_SECRET` | 비워 둔다 (CI/CD 단계에서 설정) |

`agent/.env`(OpenAI 키, 모델명, Langfuse 키)는 맥과 같으면 그대로 둔다.

> 맥 개발 환경의 `DATABASE_URL`도 Supabase를 보고 있으면 맥과 파이가 같은 DB를 쓰고,
> 주간 리포트 메일 스케줄러가 양쪽에서 돈다. 맥은 로컬 `db` 컨테이너 주소로 돌려 두는 걸 권장한다.

## 3. 실행

```bash
cd ~/paragraphy
docker compose -f docker-compose.prod.yml up -d --build     # 첫 빌드는 파이에서 10~20분 걸릴 수 있다
docker compose -f docker-compose.prod.yml ps                # backend 가 (healthy) 가 될 때까지 기다린다
docker compose -f docker-compose.prod.yml logs -f backend   # Alembic, 문제 시드, Uvicorn 시작 로그 (Ctrl+C로 나옴)
```

`restart: unless-stopped` 라서 파이를 재부팅해도 자동으로 다시 뜬다.

## 4. 내부망에서 확인

**파이 안에서**

```bash
curl -I http://127.0.0.1:8080                            # HTTP/1.1 200 OK
curl -s http://127.0.0.1:8080/api/auth/oauth/providers   # {"providers":["google"]} 비슷한 JSON
```

**맥에서 (추천: SSH 포트 포워딩)**

```bash
ssh -N -L 8080:localhost:8080 pi@<파이IP>
```

이 터미널을 켜 둔 채 맥 브라우저에서 http://localhost:8080 을 연다. 맥의 개발용 compose가 8080을
쓰지는 않지만, 다른 앱이 8080을 잡고 있으면 `-L 18080:localhost:8080` 처럼 바꾸고 주소도 맞춘다.

주소가 `localhost`라서 Google 로그인도 시험할 수 있다. Google Cloud 콘솔 → 사용자 인증 정보 →
OAuth 클라이언트의 "승인된 리디렉션 URI"에 아래 주소를 한 줄 추가한다.

```
http://localhost:8080/api/auth/oauth/google/callback
```

확인할 것:

- [ ] 랜딩 화면이 뜬다
- [ ] 게스트로 시작 → 문제 선택 → 답안 작성 → 채점 결과가 나온다
- [ ] 채점 결과에서 튜터 채팅이 스트리밍으로 답한다 (WebSocket)
- [ ] Google 로그인 → 앱으로 돌아와 로그인된다

**다른 기기(휴대폰 등)에서 IP로 열어 보고 싶을 때**

```bash
echo "WEB_BIND=0.0.0.0" >> .env          # 프로젝트 루트 .env (compose 변수용)
docker compose -f docker-compose.prod.yml up -d
```

같은 와이파이에서 `http://<파이IP>:8080`. Google은 사설 IP로의 리디렉션을 허용하지 않아서
이 방법으로는 **게스트 로그인만** 확인된다. 확인 후 `WEB_BIND` 줄을 지우고 다시 `up -d` 해서 닫아 둔다.

## 5. Supabase 연결 확인

```bash
docker compose -f docker-compose.prod.yml exec backend python -c "
from sqlalchemy import text
from backend.orm.session import db_engine
with db_engine.connect() as c:
    print('서버  :', c.execute(text('select version()')).scalar()[:40])
    print('alembic:', c.execute(text('select version_num from alembic_version')).scalar())
    print('문제 수:', c.execute(text('select count(*) from problems')).scalar())
"
```

- `서버 : PostgreSQL ...` 이 나오면 Supabase에 붙은 것. 에러에 `sqlite`가 보이면 `DATABASE_URL`이 안 들어간 것이다.
- `alembic` 에 최신 리비전 번호가 나오고 `문제 수`가 0보다 크면 마이그레이션·시드 완료.
- 게스트로 채점을 한 번 한 뒤 Supabase 대시보드 → Table Editor → `analysis_results` 에 행이 생겼는지 본다.

연결이 안 될 때:

- `password authentication failed` → `DATABASE_URL` 비밀번호 확인(특수문자는 URL 인코딩).
- `Network is unreachable` 또는 IPv6 주소가 보임 → Direct connection 주소를 쓴 것. **Session pooler** 주소(`...pooler.supabase.com:5432`)로 바꾼다.
- `.env` 수정 후에는 `docker compose -f docker-compose.prod.yml up -d --force-recreate backend`.

## 운영 명령

```bash
# 코드 업데이트 반영
git pull && docker compose -f docker-compose.prod.yml up -d --build

# .env 만 바꿨을 때
docker compose -f docker-compose.prod.yml up -d --force-recreate backend

# 멈추기 / 다시 켜기
docker compose -f docker-compose.prod.yml down
docker compose -f docker-compose.prod.yml up -d

# SD카드 정리 (오래된 이미지)
docker image prune -f
```

## 6. RAM이 적은 파이: 맥에서 빌드해서 옮기기

```bash
# 맥(Apple Silicon은 원래 arm64)에서
docker compose -f docker-compose.prod.yml build
docker save paragraphy-backend paragraphy-web | gzip | ssh pi@<파이IP> 'gunzip | docker load'

# 파이에서 (빌드 없이 실행)
docker compose -f docker-compose.prod.yml up -d --no-build
```

`docker-compose.prod.yml` 에 `name: paragraphy` 가 있어서 폴더 이름이 달라도 이미지 이름이 같다.

## 다음 단계: 외부 공개

도메인을 Cloudflare에 연결하고 Named Tunnel을 쓴다. compose에 `cloudflared-named` 프로필이 준비돼 있다.

1. Cloudflare Zero Trust → Networks → Tunnels → 터널 생성 → 토큰 복사. Public Hostname 서비스는 `http://web:80`.
2. 루트 `.env` 에 `CLOUDFLARE_TUNNEL_TOKEN=<토큰>`.
3. `docker compose -f docker-compose.prod.yml --profile cloudflare-named up -d`
4. `backend/.env` 의 `OAUTH_REDIRECT_BASE_URL`, `FRONTEND_URL`, `CORS_ORIGIN` 을 `https://<도메인>` 기준으로 바꾸고,
   Google 콘솔에 `https://<도메인>/api/auth/oauth/google/callback` 추가.

임시로 열어 볼 때는 `--profile cloudflare`(Quick Tunnel, 주소가 매번 바뀜)도 쓸 수 있다.

## 보안 메모

- 게스트 AI 호출 한도(`GUEST_AI_DAILY_LIMIT`)와 rate limit은 그대로 적용된다.
- 외부 공개 전에 OpenAI 대시보드에서 월 사용 한도를 걸어 둔다.
- `.env`는 git에 올리지 않는다. 파이 SSH는 키 로그인을 쓴다.
