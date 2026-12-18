# 채점 부하 테스트 (k6)

"과제 마감 직후 30명이 동시에 채점을 누르면 어떻게 되나"를 재 보았다. 진짜 LLM을 부르면 비용이
들고 지연이 들쭉날쭉해서, **지연과 공급자 rate limit만 흉내 내는 가짜 OpenAI 서버**에 앱을 그대로
붙였다(앱 코드는 바꾸지 않고 `AI_CLOUD_BASE_URL`만 바꾼다). 채점 그래프, 재시도, 미터링, DB, Redis는
모두 실제 코드가 돈다.

## 조건

| 항목 | 값 |
| --- | --- |
| 부하 | 게스트 30명이 동시에 채점 1번씩 (k6 `per-vu-iterations`) + 다른 사용자의 문제 목록 조회 초당 5회 |
| 가짜 LLM | 채점 호출 6초, 가드레일 1초(±20%), 동시 12개를 넘으면 429 (공급자 rate limit 흉내) |
| 채점 1번 | 입력 가드레일 1 + 채점 복제본 3(병렬) + 출력 가드레일 1 = LLM 호출 5번, 혼자 돌리면 약 10초 |
| 앱 | uvicorn 1프로세스, Postgres 16, Redis 7, DB 커넥션 풀 기본값(5 + overflow 5) |
| 비교 | ① 지금 dev(PR 19 동기 SSE) ② 동기 SSE + DB 교착 수정 ③ 큐 + 워커 1개 ④ 큐 + 워커 2개 |

워커 1개(동시성 2)는 라즈베리파이 배포 설정과 같다.

## 결과 (2026-12-18, 30명 동시)

| | 성공 | 채점 완료까지 p50 / p95 | 접수 응답 p95 | 다른 API(문제 목록) p95 | 공급자 429 |
| --- | --- | --- | --- | --- | --- |
| ① dev 동기 SSE | **0/30** | 30초에 전부 실패 | - | 요청이 멈춤(30초 타임아웃) | 0 (LLM까지 못 감) |
| ② 동기 SSE + 교착 수정 | 2/30 | 12.4초 / 13.4초 (대부분 실패로 끝남) | - | 33ms | 677 / 733 호출 |
| ③ 큐 + 워커 1 | **30/30** | 69.9초 / 126.2초 | 428ms | 8ms | **0** |
| ④ 큐 + 워커 2 | **30/30** | 37.7초 / 66.9초 | 434ms | 7ms | **0** |

10명 동시에서도 ①은 0/10(90초 동안 멈춤), ②는 5/10이었다. 5명까지는 ①도 전부 성공(약 10초)했다.

### 읽는 법

- **①이 전부 실패한 이유: DB 커넥션 풀 교착.** 동기 SSE는 요청마다 (a) 인증에 쓴 요청 DB 세션을 스트림이
  끝날 때까지 붙잡고, (b) 한도 확인·미터링용으로 세션을 하나 더 열었다. 그리고 (c) 미터링 DB 호출을
  이벤트 루프에서 동기로 불렀다. 동시 요청이 풀 크기(10)를 넘자 루프가 커넥션을 기다리며 멈추고, 커넥션을
  돌려줄 다른 요청도 그 루프에서 진행하지 못해 서로 기다리다 30초 뒤 모두 실패했다. 그동안 채점과 무관한
  API(문제 목록)도 멈췄다.
- **②가 보여 주는 것: 교착을 고쳐도 동기 방식은 공급자 한도에 부딪힌다.** 30명 × LLM 호출 5번이 한꺼번에
  나가 동시 12개 한도를 넘기고, 재시도까지 429를 맞다가 대부분 실패한다. 호출 733번 중 677번이 429였다.
- **③④: 큐는 LLM 동시 호출을 워커 수 × 동시성으로 묶는다.** 429가 한 번도 없이 전부 성공했다. 대신
  뒤에 선 사용자는 기다린다(대기 시간은 `started` 이벤트의 `waited_ms`로 화면에 "대기 중"으로 보인다).
  워커를 2개로 늘리면 p95가 126초 → 67초로 줄어든다. 공급자 한도 안에서는 워커를 늘리는 만큼 빨라진다.
- 접수 응답(202)이 400ms대인 건 30개 요청이 한꺼번에 들어와 인증·한도 확인 DB 조회가 줄을 서기 때문이다.
  채점 대기와는 무관하다.

## 부하 테스트로 찾아 고친 문제

| 문제 | 증상 | 수정 |
| --- | --- | --- |
| 스트림 동안 요청 DB 세션을 붙잡음 | 동시 스트림 수만큼 커넥션 점유 | SSE 엔드포인트가 스트림을 돌려주기 전에 요청 세션을 닫는다 (`RequestDBDep`) |
| 요청 하나가 커넥션 두 개를 씀 | 풀이 찰 때 서로의 두 번째 커넥션을 기다림 | 한도 확인·`queued` 행 생성을 요청 세션으로 한다 |
| 이벤트 루프에서 동기 DB 호출 | 풀이 차면 루프 전체가 멈춤 → 교착 | 미터링·결과 저장·작업 등록의 DB 호출을 `asyncio.to_thread`로, LLM을 기다리는 동안 커넥션 반납 |
| redis-py 8 기본 `socket_timeout` 5초 | 15초 `XREAD BLOCK`이 끊겨 큐 모드에서 이벤트 스트림 전부 실패 | 소켓 제한을 가장 긴 BLOCK보다 길게 (회귀 테스트 추가) |

## 직접 돌려 보기 (Mac, Docker)

k6 설치: `brew install k6`

```bash
# 가짜 LLM에 붙여 올린다 (원래 .env의 OpenAI 키는 쓰지 않는다)
docker compose -f docker-compose.yml -f loadtest/docker-compose.loadtest.yml up -d --build

k6 run -e MODE=queue -e VUS=30 loadtest/grading.js        # 큐
docker compose -f docker-compose.yml -f loadtest/docker-compose.loadtest.yml up -d --scale worker=2
k6 run -e MODE=queue -e VUS=30 loadtest/grading.js        # 워커 2개
k6 run -e MODE=sync  -e VUS=30 loadtest/grading.js        # 동기 SSE(/grading/stream)
curl localhost:9100/stats                                  # 가짜 LLM 호출·429 수 (curl -XPOST .../stats/reset 로 초기화)

docker compose up -d --build                               # 끝나면 원래 설정으로
```

가짜 LLM 설정은 `loadtest/docker-compose.loadtest.yml`의 `FAKE_GRADING_S`, `FAKE_GUARD_S`,
`FAKE_MAX_CONCURRENCY`로 바꾼다. 게스트 생성은 IP당 시간당 10개로 막혀 있어서 k6 setup은 로컬에서만
`X-Forwarded-For`를 바꿔 만든다. 운영(Cloudflare 뒤)에서는 `CF-Connecting-IP`가 우선이라 통하지 않는다.

위 표의 수치는 Docker 없이 같은 구성을 직접 띄워(Postgres 16, Redis 7, uvicorn, `python -m backend.worker`)
4코어 리눅스에서 잰 값이다. 컴퓨터마다 절대값은 다르지만 차이의 방향은 같아야 한다.
