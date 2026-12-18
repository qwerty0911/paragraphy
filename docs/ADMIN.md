# 관리자 운영 모니터링 (`/admin`)

AI 서비스를 운영하면서 매일 봐야 하는 값을 한 화면에 모았다.

| 영역 | 보는 것 | 데이터 출처 |
| --- | --- | --- |
| 요약 카드 | 기간 AI 비용·토큰·요청 수, 채점 수·실패율, 채점 지연시간 p50/p95, 신규 가입(회원/게스트), 한도 초과 횟수 | `ai_requests`, `users`, `ai_quota_rejections` |
| 일별 AI 비용 | 모든 AI 기능 합계(USD) | `ai_requests.cost_usd` |
| 채점 지연시간 | 일별 p50 / p95 (성공한 채점, 워커 처리 시간) | `ai_requests.latency_ms` (`feature=grading`) |
| 일별 채점 수 | 성공 / 실패 누적 막대 | `ai_requests.status` |
| 채점 큐 | 대기, 처리 중, dead letter, 워커별 처리 중·마지막 활동, 최근 dead letter 사유 | Redis Streams `XINFO GROUPS/CONSUMERS`, `dead` 스트림 |
| 사용자별 사용량 | 비용 순 상위 20명: 요청·오류·토큰·비용·한도 초과·마지막 사용 | `ai_requests`, `ai_quota_rejections` |

기간은 7 / 14 / 30일(API는 최대 90일), 날짜는 KST 자정 기준. 큐 카드는 15초마다 새로 고친다.
일별 수치는 "일별 수치 표로 보기"에서 표로도 볼 수 있다.

## 관리자 지정

`backend/.env`에 관리자 Google 계정 이메일을 넣고 백엔드를 다시 만든다.

```bash
ADMIN_EMAILS=me@gmail.com,other@gmail.com
docker compose up -d --force-recreate backend
```

그 계정으로 Google 로그인하면 사이드바에 **운영 모니터링** 메뉴가 생긴다.

### 권한 규칙

- 비교 대상은 Google 로그인 때 `email_verified=true`인 경우에만 저장되는 `oauth_accounts.email`이다.
  `users.email`은 사용자가 주간 리포트 수신 주소로 직접 바꿀 수 있어서(`PATCH /auth/me`) 권한에 쓰지 않는다.
  테스트로 "프로필 이메일을 관리자 주소로 바꿔도 403"을 확인한다.
- 게스트는 허용 목록과 상관없이 관리자가 아니다.
- JWT에 관리자 여부를 넣지 않는다. 요청마다 DB와 환경변수로 판단하므로, 목록에서 빼고 재시작하면
  이미 발급된 토큰으로도 바로 403이 된다.
- 백엔드: `/admin/*` 라우터 전체에 `require_admin` 의존성. 로그인 안 함 401, 관리자 아님 403.
- 프론트: `/auth/me`의 `is_admin`이 참일 때만 메뉴를 보인다. 메뉴 숨김은 편의일 뿐이고 실제 차단은 백엔드가 한다.

## API

| 엔드포인트 | 내용 |
| --- | --- |
| `GET /admin/metrics?days=14` | `totals`(기간 합계) + `daily`(일별 행, 빈 날도 0으로 채움) |
| `GET /admin/users?days=14&limit=20` | 사용자별 사용량 상위 |
| `GET /admin/queue` | `backend`(redis/memory), `waiting`, `in_flight`, `dead`, `consumers`, `recent_dead`. Redis 장애 시 503 |

- **실패율** = 끝난 채점(`ok`+`error`) 중 `error` 비율. `queued`/`running`은 분모에서 뺀다.
- **대기**(`waiting`)는 컨슈머 그룹의 `lag`(Redis 7+), **처리 중**(`in_flight`)은 그룹의 pending(가져갔지만 ack 전).
  워커가 죽어 ack하지 못한 작업도 회수 전까지 처리 중으로 잡힌다.
- **지연시간**은 워커가 작업을 잡은 뒤 끝날 때까지다. 큐 대기 시간은 포함하지 않는다.

## 한도 초과 기록

일일 한도에 막힌 요청은 LLM을 부르지 않으므로 `ai_requests`에 남지 않는다. 한도가 너무 빡빡한지 보려고
429를 낼 때 `ai_quota_rejections`에 한 줄(사용자, 기능, 넘은 한도 종류)을 남긴다. 기록이 실패해도 429 응답은 그대로 나간다.

마이그레이션 `0003`이 이 테이블과 `ai_requests.created_at` 인덱스(사용자 구분 없이 기간으로 모으는 쿼리용)를 추가한다.
서버 시작 시 `alembic upgrade head`로 자동 적용된다.

## 집계 방식과 한계

일별 합계는 SQL `GROUP BY date(created_at)`(SQLite·Postgres 공통)로 구한다. p50/p95는 DB마다
백분위 함수가 달라(Postgres `percentile_cont`, SQLite 없음) 기간 내 채점 지연시간만 읽어 파이썬에서
선형 보간으로 계산한다(`percentile_cont`와 같은 방식). 하루 수백 건·최대 90일이면 충분하고,
규모가 커지면 Postgres 전용 쿼리나 일별 롤업 테이블로 옮기면 된다.
