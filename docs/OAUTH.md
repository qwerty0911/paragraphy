# Google 로그인(OAuth) 설정 가이드

## 동작 방식

```
브라우저 ─(1) /api/auth/oauth/google/login ─▶ 백엔드
        ◀─ 302 Google 동의 화면 + state 쿠키(HttpOnly, 서명, 10분)
브라우저 ─(2) Google 로그인/동의 ─▶ Google
        ◀─ 302 /api/auth/oauth/google/callback?code&state
브라우저 ─(3) 콜백 ─▶ 백엔드: state 검증 → code+PKCE verifier로 토큰 교환 → 프로필 조회
        ◀─ 302 /oauth/callback?code=<60초 일회용 교환 코드>
프런트 ─(4) POST /api/auth/oauth/exchange ─▶ 백엔드 ◀─ JWT
```

- **CSRF 방지**: state를 서명된 HttpOnly·SameSite=Lax 쿠키에 담아 콜백에서 비교한다.
- **PKCE(S256)**: 인가 코드가 가로채져도 verifier 없이 토큰으로 바꿀 수 없다.
- **토큰을 URL에 싣지 않음**: 콜백은 JWT 대신 60초짜리 일회용 코드만 넘긴다.
  JWT가 브라우저 기록·Referer·프록시 로그에 남지 않는다.
- **계정 연결은 제공자 고유 ID(`sub`) 기준**: 같은 이메일의 기존 계정에 자동으로 합치지
  않는다(이메일 기반 계정 탈취 방지). 연결 정보는 `oauth_accounts` 테이블에 저장된다.
- 클라이언트 ID/시크릿이 없으면 버튼이 숨겨지고 엔드포인트도 404를 낸다.

## 1. Google Cloud에서 OAuth 클라이언트 만들기

1. <https://console.cloud.google.com/> 에서 프로젝트를 하나 만든다(예: `paragraphy`).
2. **Google Auth Platform → 브랜딩(Branding)**: 앱 이름 `Paragraphy`, 지원 이메일 입력.
3. **대상(Audience)**: 사용자 유형 **외부(External)**. 게시 상태가 "테스트"인 동안은
   **테스트 사용자**에 등록한 Google 계정만 로그인할 수 있다. 데모를 누구나 쓰게 하려면
   "앱 게시"를 누른다(`openid email profile` 범위만 쓰므로 별도 심사 없이 게시 가능).
4. **클라이언트(Clients) → 클라이언트 만들기**: 애플리케이션 유형 **웹 애플리케이션**.
   개발용과 운영용을 **따로** 만들고, 승인된 리디렉션 URI를 각각 하나씩만 등록한다.
     - 개발용: `http://localhost:5173/api/auth/oauth/google/callback`
     - 운영용: `https://<공개 주소>/api/auth/oauth/google/callback`
5. 만들어진 **클라이언트 ID / 클라이언트 보안 비밀번호**를 복사한다.

> Google은 `localhost`가 아니면 https 주소만 허용한다. 주소가 매번 바뀌는 Quick Tunnel은
> 매번 리디렉션 URI를 다시 등록해야 하므로, 고정 주소(도메인+Cloudflare Tunnel 또는
> Tailscale Funnel)가 정해진 뒤 데모 주소를 등록하는 것을 권장한다.

## 2. 환경변수 (`backend/.env`)

```env
OAUTH_GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
OAUTH_GOOGLE_CLIENT_SECRET=GOCSPX-xxxx
# 브라우저가 보는 API 주소. 콜백 = <이 값>/auth/oauth/google/callback
OAUTH_REDIRECT_BASE_URL=http://localhost:5173/api
# 로그인 후 돌아갈 프런트 주소
FRONTEND_URL=http://localhost:5173
JWT_SECRET_KEY=<openssl rand -hex 32>   # state 쿠키 서명에도 쓰인다
```

데모 배포 시에는 `OAUTH_REDIRECT_BASE_URL=https://<데모 주소>/api`,
`FRONTEND_URL=https://<데모 주소>` 로 바꾸고, 같은 콜백 주소를 Google 콘솔에도 등록한다.
https 주소이면 state 쿠키에 `Secure`가 자동으로 붙는다.

## 3. 실행

```bash
docker compose up -d --build --force-recreate backend
docker compose up -d frontend
```

로그인 창에 **Google로 계속하기** 버튼이 보이면 설정 완료.

## 제약

- 교환 코드와 속도 제한은 메모리에 저장하므로 백엔드는 단일 프로세스(`--workers 1`)를
  전제로 한다. 여러 인스턴스로 늘리면 Redis 등 공유 저장소로 옮겨야 한다.
- 아이디/비밀번호 가입은 없앴다. 로그인 수단은 Google과 게스트 두 가지다. 예전에 비밀번호로
  만든 계정은 더 이상 로그인할 수 없다(`users.password_hash` 컬럼은 DB 호환을 위해 남겨 둠).
