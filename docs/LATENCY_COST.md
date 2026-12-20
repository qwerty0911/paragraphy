# 채점 지연·비용 최적화

채점 1건 = LLM 호출 5번(입력 가드레일 1 + 채점 복제본 3 + 출력 가드레일 1). 채점 프롬프트·모델·복제본
수는 그대로 두고, **호출 순서와 중복**만 손봤다. 그래서 채점 점수(MAE)는 구조상 바뀌지 않는다
(아래 "품질" 참고).

## 바꾼 것

### 1. 입력 가드레일을 채점과 동시에 (`AI_GRADING_PARALLEL_GUARDRAIL`, 기본 켬)

```mermaid
flowchart LR
    subgraph 전[이전: 순차]
        direction LR
        A1[입력 가드레일] --> B1[맞춤법 ∥ 채점 ×3] --> C1[출력 가드레일]
    end
    subgraph 후[이후: 병렬]
        direction LR
        A2[입력 가드레일 ∥ 맞춤법 ∥ 채점 ×3] --> C2[출력 가드레일]
    end
```

입력 가드레일 호출 한 번이 채점 앞에서 빠진다. 입력이 차단되면 채점은 이미 돌았지만 출력 단계에서
결과를 버리고 오류로 끝난다(사용자에게 채점 결과가 나가지 않는다는 점은 같다). 차단은 드물어서, 그때
버리는 채점 비용보다 모든 요청에서 줄어드는 지연이 크다. 그래프는 `input_error`를 따로 둬서 병렬
노드가 같은 단계에서 `error`를 두 번 쓰지 않게 했다.

### 2. 같은 답안 결과 캐시 (`GRADING_RESULT_CACHE_TTL_SECONDS`, 기본 7일)

문제 내용·모범답안·채점 기준·답안·모델·복제본 수·채점 프롬프트의 해시가 같으면 이전 결과를 그대로
쓴다(Redis, 없으면 프로세스 메모리). LLM 호출 0번. 사용자가 고치지 않은 답안을 다시 채점하거나, 데모에서
같은 예시 답안을 여러 번 채점할 때 맞는다. 화면에는 `cache_hit` 단계로 바로 끝난다. 사용량은 토큰 0인
요청으로 남는다(일일 요청 수에는 잡힌다). 맞춤법 검사가 장애로 빠진 결과는 캐시하지 않아서, 복구된 뒤 다시
채점하면 검사를 새로 한다.

### 3. 프롬프트 캐시가 잘 맞게 (`AI_CLOUD_PROMPT_CACHE_KEY`, `AI_GRADING_REPLICA_STAGGER_MS`)

채점 프롬프트는 이미 [지시문 + 문제 + 모범답안 + 기준]이 앞, 학생 답안이 뒤라서 같은 문제면 앞부분이
같다. OpenAI는 같은 접두사를 자동으로 캐시하고 캐시된 입력은 10분의 1 가격이다
(gpt-5.6-luna: $0.20 → $0.02 / 1M).

- **`prompt_cache_key`**: 문제별 키를 보내 같은 문제의 채점이 같은 캐시 서버로 가게 한다. 모르는
  파라미터를 거부하는 게이트웨이가 있어 기본은 `api.openai.com`일 때만 켠다.
- **복제본 시차**: 복제본 3개를 동시에 보내면 셋 다 캐시가 비어 있을 때 도착한다. 2·3번을 몇백 ms
  늦게 보내면 1번이 올린 캐시를 맞힌다. 대신 그만큼 늦어지므로 **기본은 끔**. 실측에서 이미 입력의 절반 이상이
  캐시에 맞고 비용의 80%가 출력이라 끈 채로 둔다(아래 실측).

### 4. 가드레일 전용 모델·추론 강도 (`AI_CLOUD_GUARDRAIL_MODEL`, `AI_CLOUD_GUARDRAIL_REASONING_EFFORT`)

가드레일은 예/아니오 분류라 채점만큼 강한 설정이 필요 없다. 채점은 그대로 두고 가드레일만 더 싼 모델이나
낮은 추론 강도로 돌릴 수 있게 했다. 지금 쓰는 gpt-5.6-luna가 이미 후보 중 가장 싼 등급이라, 당장은
추론 강도를 낮추는 쪽이 지연·비용 효과가 크다. 바꾸기 전에 `agent/scripts/evaluate_guardrails.py`로
판단이 같은지 확인한다.

## 측정 (가짜 LLM, 2026-12-18)

[부하 테스트](LOAD_TEST.md)와 같은 가짜 LLM(채점 6초, 가드레일 1초)에 실제 앱을 붙여 한 건씩 8건 채점했다
(`loadtest/latency.py`). 지연의 **구조적 차이**만 보여 준다.

| 설정 | 완료 p50 | p95 | LLM 호출 / 건 | 비고 |
| --- | --- | --- | --- | --- |
| 이전(순차 가드레일) | 8.84초 | 12.05초 | 5 | |
| 병렬 가드레일 | **7.31초** | 9.99초 | 5 | 가드레일 한 번(약 1.5초)이 임계 경로에서 빠짐 |
| 같은 답안 재채점(결과 캐시) | **0.02초** | 0.03초 | **0** | 비용 0 |
| 복제본 시차 2초 | 9.34초 | 11.91초 | 5 | 가짜 LLM은 앞 1024자만 캐시해 절감이 작게 나옴(3%). 실측 필요 |

단위 테스트(`backend/tests/test_grading_graph.py`)도 가드레일 0.3초·채점 0.4초 가짜로 순차 1.0초 →
병렬 0.7초를 확인한다.

## 실측 (실제 OpenAI gpt-5.6-luna, 2026-12-19)

bk Mac의 로컬 compose에서 `loadtest/latency.py --n 10`, 기본 설정(병렬 가드레일 켬, `prompt_cache_key` 자동 켬,
복제본 시차 끔, 결과 캐시는 답안이 모두 달라 적중 없음).

| 지표 | 값 |
| --- | --- |
| 성공 | 10/10 |
| 채점 완료 p50 / 최대 | **19.95초** / 30.05초 (첫 건, 콜드 스타트) |
| 단계 중앙값 | 입력 가드레일 약 4.4초 · 맞춤법 약 3.3초 · 채점 복제본 3개 끝 약 16.7초 · 출력 가드레일 약 2.6초 |
| 토큰 / 건 | 입력 15,010 (그중 캐시 **52.8%**) · 출력 5,106 |
| 비용 / 건 | **$0.0077** (입력 $0.0016 · 캐시 입력 $0.0002 · 출력 $0.0061) |

읽은 것

- **병렬 가드레일의 효과(추정)**: 입력 가드레일이 4.4초 걸리는데 지금은 채점(16.7초)과 겹쳐 돈다. 순차였다면
  채점이 그만큼 늦게 시작하므로 p50이 약 24초였을 것으로 본다(약 4초, 17% 단축). 순차 설정으로 직접 잰 값은 아니다.
- **비용의 80%가 출력 토큰**이다. 입력은 `prompt_cache_key`만으로 이미 절반 이상 캐시에 맞는다.
- **복제본 시차는 기본 끔(0)으로 확정.** 남은 캐시 안 된 입력을 전부 캐시로 바꿔도 절감 상한이 건당 약 $0.0013(17%)인데,
  시차만큼(첫 토큰 시간) 매 건 지연이 늘어난다. 지연을 줄이는 쪽이 이 서비스에 더 중요하다.
- **가드레일 추론 강도는 기본값 유지로 확정.** `evaluate_guardrails.py`(14건)로 비교했다.

  | 설정 | 판단 일치 | 지연 p50 | 지연 최대 | 추론 토큰(합) |
  | --- | --- | --- | --- | --- |
  | 기본값 | 14/14 | **1.43초** | 3.99초 | 171 |
  | `low` | 14/14 | 1.60초 | **2.46초** | 144 |

  판단은 같지만 `low`가 중앙값을 줄이지 못했고(오히려 0.17초 느림, 오차 범위), 추론 토큰도 27개 차이로
  비용 효과가 거의 없다. 모델이 분류 문제에서 이미 추론을 거의 안 쓰기 때문이다. 최대 지연만 줄어 꼬리 지연이
  문제가 되면 다시 볼 값으로 남겨 둔다(`AI_CLOUD_GUARDRAIL_REASONING_EFFORT=low`).
- 남은 큰 몫은 채점 복제본(16.7초)과 출력 토큰이다. 줄이려면 복제본 수·출력 길이를 건드려야 하고, 그때는 MAE를 다시 재야 한다.

## 품질

- 채점 프롬프트·모델·복제본 수·temperature를 바꾸지 않았으므로 채점 점수 분포는 같다. 기존 MAE 벤치마크
  (`agent/scripts/evaluate_grading.py`)도 채점 노드만 돌려서 이번 변경의 영향을 받지 않는다.
- 결과 캐시는 같은 입력에 같은 결과를 돌려주므로 오히려 재채점 점수의 흔들림이 없어진다.
- 바뀔 수 있는 건 가드레일 판단뿐이다(모델·추론 강도를 바꿀 때). `evaluate_guardrails.py`가 민감한 주제를
  다룬 정상 답안 8건과 막아야 할 입력 6건으로 오탐·미탐을 센다.

## 실제 LLM으로 재 보기 (Mac)

```bash
# 1) 단건 지연·토큰·비용 (채점 1건 ≈ LLM 5번 호출)
docker compose up -d --build
uv run --package backend python loadtest/latency.py --n 10 --json before.json   # agent/.env: AI_GRADING_PARALLEL_GUARDRAIL=false
#    agent/.env 수정 후 docker compose up -d --force-recreate backend worker
uv run --package backend python loadtest/latency.py --n 10 --json after.json    # 병렬(기본)
uv run --package backend python loadtest/latency.py --n 5 --repeat               # 결과 캐시

# 2) 복제본 시차: AI_GRADING_REPLICA_STAGGER_MS=500 등으로 바꿔 latency.py의 cached_input_tokens·비용·p50 비교

# 3) 가드레일 설정 바꾸기 전 판단 비교
uv run --package agent python agent/scripts/evaluate_guardrails.py
AI_CLOUD_GUARDRAIL_REASONING_EFFORT=low uv run --package agent python agent/scripts/evaluate_guardrails.py

# 4) 채점 MAE (NIKL 골든셋이 dataset/에 있을 때)
uv run --package agent --group dev python agent/scripts/evaluate_grading.py --limit 12
```

`latency.py`는 실행 중인 앱에 게스트로 붙어 채점하고, `GET /usage/me`에서 토큰·비용을 읽는다.
