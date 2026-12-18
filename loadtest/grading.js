// 채점 부하 테스트 (k6)
//
// 동시에 VUS명이 채점을 누르는 상황(과제 마감 직후)을 만든다.
//   MODE=sync  : PR 19 방식. 요청한 API 프로세스가 채점을 끝까지 돌린다 (GET .../grading/stream)
//   MODE=queue : 작업 큐. POST .../grading/jobs → GET /grading/jobs/{id}/events
// 채점이 도는 동안 다른 사용자가 문제 목록을 보는 요청(probe)도 같이 보내 API 응답성을 잰다.
//
//   k6 run -e MODE=queue -e VUS=30 loadtest/grading.js
//   BASE_URL 기본값 http://127.0.0.1:8000 (compose에서는 http://localhost:8000)
//
// setup에서 게스트 VUS명을 만든다. 게스트 생성은 IP당 시간당 10개로 막혀 있어서
// 로컬 테스트에서만 X-Forwarded-For를 바꿔 우회한다(운영은 Cloudflare가 CF-Connecting-IP를
// 덮어써서 이 방법이 통하지 않는다). AI 일일 한도는 서버 환경변수로 끈다
// (GUEST_AI_DAILY_LIMIT=0, GUEST_AI_DAILY_TOKEN_LIMIT=0).
import http from "k6/http";
import { check } from "k6";
import exec from "k6/execution";
import { Counter, Rate, Trend } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://127.0.0.1:8000";
const MODE = __ENV.MODE || "queue";
const VUS = Number(__ENV.VUS || 30);

const e2e = new Trend("grading_e2e_ms", true);
const ack = new Trend("grading_ack_ms", true);
const firstEvent = new Trend("grading_first_event_ms", true);
const ok = new Rate("grading_success");
const failed = new Counter("grading_failed");

export const options = {
  setupTimeout: "120s",
  scenarios: {
    graders: {
      executor: "per-vu-iterations",
      vus: VUS,
      iterations: 1,
      maxDuration: "10m",
      exec: "grade",
    },
    probe: {
      executor: "constant-arrival-rate",
      rate: 5,
      timeUnit: "1s",
      duration: __ENV.PROBE_DURATION || "60s",
      preAllocatedVUs: 5,
      exec: "probe",
      tags: { kind: "probe" },
    },
  },
  thresholds: {
    grading_success: ["rate>0.95"],
    "http_req_duration{kind:probe}": ["p(95)<500"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "max"],
};

const json = { "Content-Type": "application/json" };

export function setup() {
  const users = [];
  for (let i = 0; i < VUS; i += 1) {
    const ip = `10.77.${Math.floor(i / 250)}.${(i % 250) + 1}`;
    const login = http.post(`${BASE}/auth/guest`, null, {
      headers: { "X-Forwarded-For": ip },
    });
    const token = login.json("access_token");
    const auth = { Authorization: `Bearer ${token}` };
    const problemId = http
      .get(`${BASE}/problems/`, { headers: auth })
      .json("0.id");
    const session = http.post(
      `${BASE}/sessions/`,
      JSON.stringify({ problem_id: problemId }),
      {
        headers: { ...auth, ...json },
      },
    );
    const answer = http.post(
      `${BASE}/sessions/${session.json("id")}/answers`,
      JSON.stringify({
        user_answer: `부하 테스트 답안 ${i}. 저는 제시문의 주장에 동의합니다. 근거는 다음과 같습니다.`,
        status: "submitted",
      }),
      { headers: { ...auth, ...json } },
    );
    users.push({
      token,
      sessionId: session.json("id"),
      answerId: answer.json("answer_id"),
    });
  }
  return { users };
}

function finished(body) {
  return body.includes("event: result")
    ? "ok"
    : body.includes("event: error")
      ? "error"
      : "cut";
}

export function grade(data) {
  // 시나리오 안에서 0..VUS-1로 매겨지는 번호. __VU는 probe VU와 섞여서 쓰지 않는다.
  const user = data.users[exec.scenario.iterationInTest];
  const headers = {
    Authorization: `Bearer ${user.token}`,
    Accept: "text/event-stream",
  };
  const base = `${BASE}/sessions/${user.sessionId}/answers/${user.answerId}`;
  const params = { headers, timeout: "600s", tags: { kind: "grading" } };
  const started = Date.now();
  let res;
  if (MODE === "sync") {
    res = http.get(`${base}/grading/stream`, params);
    firstEvent.add(res.timings.waiting);
  } else {
    const job = http.post(`${base}/grading/jobs`, null, {
      headers,
      tags: { kind: "enqueue" },
    });
    ack.add(job.timings.duration);
    if (!check(job, { "enqueue 202": (r) => r.status === 202 })) {
      ok.add(false);
      failed.add(1);
      return;
    }
    res = http.get(`${BASE}${job.json("events_url")}`, params);
    firstEvent.add(res.timings.waiting);
  }
  const outcome =
    res.status === 200 ? finished(res.body) : `http ${res.status}`;
  e2e.add(Date.now() - started);
  const success = outcome === "ok";
  ok.add(success);
  if (!success) failed.add(1);
  check(res, { "grading result": () => success });
}

export function probe(data) {
  const user = data.users[0];
  http.get(`${BASE}/problems/`, {
    headers: { Authorization: `Bearer ${user.token}` },
    tags: { kind: "probe" },
  });
}
