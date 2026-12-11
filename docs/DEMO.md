# 외부 공개 데모 실행 가이드 (Cloudflare Quick Tunnel)

노트북에서 앱을 띄우고, Cloudflare Quick Tunnel로 `https://xxxx.trycloudflare.com`
주소를 만들어 외부에서 접속하게 한다. 계정·도메인·비용이 필요 없고, 노트북과 터미널이
켜져 있는 동안만 열린다.

## 0. 준비 (한 번만)

```bash
brew install cloudflared          # macOS
openssl rand -hex 32              # 출력값을 backend/.env 의 JWT_SECRET_KEY 에 넣기
```

- `backend/.env`, `agent/.env` 에 실제 API 키가 들어 있는지 확인한다.
  Elice `mlapi.run` 키는 하루짜리(당일 23:59 만료)라서 **발표 당일에 새 키로 교체**해야 한다.
- `.env` 를 고친 뒤에는 `docker compose up -d --force-recreate backend` 로 컨테이너를
  다시 만든다. `restart` 만으로는 `.env` 를 다시 읽지 않는다.
- `frontend/.env` 가 있다면 `VITE_API_BASE_URL=/api` 로 맞춘다
  (docker compose에서는 자동으로 `/api` 가 적용된다).

## 1. 앱 실행

```bash
# Docker Desktop을 먼저 실행한다.
lsof -nP -iTCP:5173 -sTCP:LISTEN  # 다른 앱이 5173을 쓰고 있으면 먼저 끈다
docker compose up --build
```

브라우저에서 http://localhost:5173 이 열리고, Google 로그인/게스트 로그인이 되는지 확인한다.

## 2. 터널 열기 (새 터미널)

```bash
cloudflared tunnel --url http://localhost:5173
```

출력에 나오는 `https://<임의의-이름>.trycloudflare.com` 이 공개 주소다.
프런트와 API(`/api`), 튜터 채팅 WebSocket이 모두 이 주소 하나로 동작한다.

- 터널을 껐다 켜면 주소가 바뀐다. 발표 직전에 한 번 열고 끄지 않는다.
- Quick Tunnel은 테스트용이라 가용성 보장이 없다. 화면 녹화 백업을 준비한다.

## 3. 발표 전 리허설 체크리스트

- [ ] 당일 새 LLM 키를 넣고 컨테이너를 다시 만든 뒤, 채점이 한 번 성공하는지 확인
- [ ] 휴대폰(LTE)으로 공개 주소 접속 → 랜딩 화면이 뜬다
- [ ] Google로 계속하기 → 로그아웃 → 다시 Google 로그인하면 같은 계정·기록으로 들어온다
- [ ] 게스트로 둘러보기 → 문제 선택 → 답안 작성 → 채점까지 된다
- [ ] 채점 결과에서 튜터 채팅이 스트리밍으로 답한다
- [ ] 노트북 절전 모드 끄기 (macOS: `caffeinate -d` 를 별도 터미널에서 실행)

## 보안 메모

- 게스트는 24시간당 AI 호출 `GUEST_AI_DAILY_LIMIT`(기본 15회)까지만 쓸 수 있다.
- 로그인은 IP당 분당 10회, 가입·게스트 생성은 IP당 시간당 10회로 제한된다.
- `/webhook/deploy` 는 `DEPLOY_WEBHOOK_SECRET` 이 없으면 꺼져 있다.
