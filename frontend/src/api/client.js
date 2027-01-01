import { ANSWER_MAX_LENGTH, PROBLEM_CONTENT_MAX_LENGTH, assertLength } from '../utils/limits';

// 기본값 '/api'는 Vite 프록시를 거쳐 백엔드로 전달된다. 프런트와 API가 같은 주소를
// 쓰므로 Cloudflare Tunnel 같은 외부 주소 하나로 전체 앱을 열 수 있다.
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '');
const WS_BASE_URL = API_BASE_URL.replace(/^http/, 'ws');
const AUTH_STORAGE_KEY = 'paragraphy.auth';

function getWebSocketBaseUrl() {
  if (API_BASE_URL.startsWith('/') && typeof window !== 'undefined') {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${protocol}//${window.location.host}${API_BASE_URL}`;
  }
  if (import.meta.env.DEV && typeof window !== 'undefined') {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${protocol}//${window.location.host}`;
  }

  return WS_BASE_URL;
}

function getAuthStorage() {
  return typeof window === 'undefined' ? null : window.sessionStorage;
}

function readStoredAuth() {
  const storage = getAuthStorage();
  if (!storage) return null;
  try {
    const auth = JSON.parse(storage.getItem(AUTH_STORAGE_KEY) ?? 'null');
    return auth?.identifier && auth?.token ? auth : null;
  } catch {
    return null;
  }
}

function storeAuth(auth) {
  getAuthStorage()?.setItem(AUTH_STORAGE_KEY, JSON.stringify(auth));
}

function clearStoredAuth() {
  getAuthStorage()?.removeItem(AUTH_STORAGE_KEY);
}

function saveToken(response) {
  accessToken = response.access_token;
  const auth = {
    identifier: response.user_name,
    token: response.access_token,
    isGuest: !!response.is_guest,
  };
  storeAuth(auth);
  return auth;
}

const storedAuth = readStoredAuth();
let accessToken = storedAuth?.token ?? null;

function toProblem(problem) {
  return {
    id: problem.id,
    title: problem.title,
    content: problem.content,
    source: problem.created_by_user ? '직접 입력' : (problem.university ?? '등록 문제'),
    meta: {
      school: problem.university ?? (problem.created_by_user ? '직접 입력' : '등록 문제'),
      exam_type: problem.created_by_user ? '사용자 문제' : '논술 문제',
      year: problem.year?.toString() ?? '',
    },
    rubric: problem.rubrics ?? [],
    raw: problem,
  };
}

function getHelpFields(help) {
  return {
    note: help?.comment ?? '',
    examples: help?.examples ?? [],
    ruleArticle: help?.rule_article ?? '',
  };
}

function deriveCorrections(grammarResult) {
  const helps = grammarResult?.helps ?? {};
  const helpEntries = Object.values(helps);
  const corrections = (grammarResult?.revised_blocks ?? []).flatMap((block) => {
    if (block.origin === block.revised) return [];
    const revisions = block.revisions?.length ? block.revisions : [{ revised: block.revised }];
    return revisions.map((revision) => {
      const help = revision.help_id
        ? (helps[revision.help_id] ?? helpEntries.find((item) => item.id === revision.help_id))
        : null;
      return {
        type: '첨삭',
        before: block.origin,
        after: revision.revised ?? block.revised,
        ...getHelpFields(help),
      };
    });
  });

  const referencedHelpIds = new Set(
    (grammarResult?.revised_blocks ?? []).flatMap((block) =>
      (block.revisions ?? []).map((revision) => revision.help_id),
    ),
  );
  const sentenceHelpCandidates = helpEntries.filter((help) => !referencedHelpIds.has(help.id));
  const sentenceHelp =
    sentenceHelpCandidates.length === 1
      ? sentenceHelpCandidates[0]
      : helpEntries.length === 1
        ? helpEntries[0]
        : null;

  const sentenceCorrections = (grammarResult?.revised_sentences ?? [])
    .filter((item) => item.origin !== item.revised)
    .map((item) => ({
      type: '첨삭',
      before: item.origin,
      after: item.revised,
      ...getHelpFields(sentenceHelp),
    }));

  if (corrections.length) return corrections;
  return sentenceCorrections;
}

// 맞춤법 검사 서버 장애로 검사하지 못한 결과. failed 필드가 생기기 전에 저장된 결과는
// 검사한 원문(origin)이 비어 있는 것으로 구분한다.
export function isGrammarFailed(grammarResult) {
  return Boolean(grammarResult?.failed) || grammarResult?.origin === '';
}

function toResult(result, answerMeta) {
  const scores = (result.criteria_scores ?? []).map((item) => ({
    label: item.criterion,
    value: item.score,
    maxScore: 5,
    rationale: item.rationale ?? '',
    improvement: item.improvement ?? '',
  }));
  const corrections = deriveCorrections(result.grammar_result);

  return {
    id: result.id,
    answerId: answerMeta.id,
    name: answerMeta.name,
    answerCreatedAt: answerMeta.created_at,
    score: scores.reduce((total, item) => total + item.value, 0),
    totalMax: scores.length * 5,
    createdAt: result.created_at,
    answer: answerMeta.user_answer,
    commentary: result.overall_comment ?? '',
    scores,
    errors: corrections,
    grammarFailed: isGrammarFailed(result.grammar_result),
  };
}

function toSession(session) {
  const rawAnswers = session.user_answers ?? [];
  const latestAnswer = rawAnswers.at(-1);
  const results = rawAnswers
    .filter((item) => item.analysis_result)
    .map((item) => toResult(item.analysis_result, item));
  const answers = rawAnswers.map((item) => ({
    id: item.id,
    name: item.name,
    createdAt: item.created_at,
    status: item.status,
    userAnswer: item.user_answer,
    result: item.analysis_result ? toResult(item.analysis_result, item) : null,
  }));

  return {
    id: session.id,
    problem: toProblem(session.problem),
    answer: latestAnswer?.user_answer ?? '',
    answerId: latestAnswer?.id ?? null,
    answerName: latestAnswer?.name ?? '',
    answerCreatedAt: latestAnswer?.created_at ?? null,
    answerSubmitted: Boolean(latestAnswer?.analysis_result),
    answers,
    results,
    createdAt: session.created_at,
  };
}

function toRubricPayload(rubrics) {
  const items = (Array.isArray(rubrics) ? rubrics : [])
    .map((item) => ({
      criteria: item.criteria?.trim() ?? '',
      description: item.description?.trim() || null,
    }))
    .filter((item) => item.criteria);
  return items.length ? items : [{ criteria: '논리적 주장과 근거 제시', description: null }];
}

async function sendRequest(path, options = {}) {
  const { skipAuthExpired: _skip, ...fetchOptions } = options;
  const headers = new Headers(options.headers);
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`);

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...fetchOptions, headers });
  } catch {
    const error = new Error('서버에 연결할 수 없습니다. 잠시 후 다시 시도해주세요.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  if (!response.ok) {
    let detail = null;
    try {
      const body = await response.clone().json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch {
      // JSON이 아닌 오류 응답은 아래 기본 메시지를 쓴다.
    }
    if (response.status === 401 && !options.skipAuthExpired) {
      accessToken = null;
      clearStoredAuth();
      window.dispatchEvent(new Event('paragraphy:auth-expired'));
    }
    const message = detail
      ? detail
      : response.status === 429
        ? '요청이 너무 많아요. 잠시 후 다시 시도해주세요.'
        : response.status === 401
          ? '로그인이 만료되었거나 인증이 필요합니다.'
          : response.status === 403
            ? '이 요청을 수행할 권한이 없습니다.'
            : response.status === 404
              ? '요청한 데이터를 찾을 수 없습니다.'
              : response.status >= 500
                ? '서버 오류가 발생했습니다. 잠시 후 다시 시도해주세요.'
                : '요청을 처리하지 못했습니다. 입력 내용을 확인해주세요.';
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return response;
}

async function request(path, options = {}) {
  const response = await sendRequest(path, options);
  if (response.status === 204) return null;

  try {
    return await response.json();
  } catch {
    const error = new Error('서버에서 올바르지 않은 응답을 받았습니다.');
    error.status = response.status;
    throw error;
  }
}

// Server-Sent Events를 읽는다. EventSource는 Authorization 헤더를 못 실어서
// fetch 스트림을 직접 읽고 `id:` / `event:` / `data:` 줄을 나눈다.
// lastEventId를 주면 Last-Event-ID 헤더로 그 다음 이벤트부터 받는다.
async function streamEvents(path, onEvent, { lastEventId } = {}) {
  const headers = { Accept: 'text/event-stream' };
  if (lastEventId) headers['Last-Event-ID'] = lastEventId;
  const response = await sendRequest(path, { headers });
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    let chunk;
    try {
      chunk = await reader.read();
    } catch {
      const error = new Error('진행 상황 연결이 끊겼어요.');
      error.code = 'NETWORK_ERROR';
      throw error;
    }
    const { value, done } = chunk;
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    let boundary = buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      let event = 'message';
      let id = null;
      const data = [];
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
        else if (line.startsWith('id:')) id = line.slice(3).trim();
      }
      if (data.length) onEvent(event, JSON.parse(data.join('\n')), id);
      boundary = buffer.indexOf('\n\n');
    }
    if (done) return;
  }
}

const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

export const api = {
  async guestLogin() {
    const response = await request('/auth/guest', { method: 'POST', skipAuthExpired: true });
    return saveToken(response);
  },
  async getOAuthProviders() {
    try {
      const response = await request('/auth/oauth/providers', { skipAuthExpired: true });
      return Array.isArray(response?.providers) ? response.providers : [];
    } catch {
      return [];
    }
  },
  // 브라우저 전체를 이 주소로 이동시키면 백엔드가 제공자 동의 화면으로 리다이렉트한다.
  getOAuthLoginUrl(provider) {
    return `${API_BASE_URL}/auth/oauth/${encodeURIComponent(provider)}/login`;
  },
  async exchangeOAuthCode(code) {
    const response = await request('/auth/oauth/exchange', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
      skipAuthExpired: true,
    });
    return saveToken(response);
  },
  getStoredUser() {
    const auth = readStoredAuth();
    return auth
      ? { identifier: auth.identifier, token: auth.token, isGuest: !!auth.isGuest }
      : null;
  },
  async getMyProfile() {
    return request('/auth/me');
  },
  async updateMyProfile({ email }) {
    return request('/auth/me', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: email?.trim() || null }),
    });
  },
  // 관리자 모니터링 (백엔드가 요청마다 권한을 확인한다. 아니면 403)
  async getAdminMetrics(days = 14) {
    return request(`/admin/metrics?days=${days}`);
  },
  async getAdminUsers(days = 14, limit = 20) {
    return request(`/admin/users?days=${days}&limit=${limit}`);
  },
  async getAdminQueue() {
    return request('/admin/queue');
  },
  clearToken() {
    accessToken = null;
    clearStoredAuth();
  },
  async getProblems() {
    return (await request('/problems/')).map(toProblem);
  },
  async generateRubric({ content }) {
    assertLength(content, PROBLEM_CONTENT_MAX_LENGTH, '문제 본문은');
    const rubrics = await request('/problems/rubric-gen', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, model_answer: null }),
    });
    return rubrics;
  },
  async recommendProblems(keyword) {
    return request('/problems/recommend', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keyword }),
    });
  },
  async createProblem({ title, content, rubrics }) {
    assertLength(content, PROBLEM_CONTENT_MAX_LENGTH, '문제 본문은');
    return toProblem(
      await request('/problems/custom', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          content,
          model_answer: null,
          rubrics: toRubricPayload(rubrics),
        }),
      }),
    );
  },
  async deleteProblem(problemId) {
    await request(`/problems/${problemId}`, { method: 'DELETE' });
  },
  async createSession(problem) {
    return toSession(
      await request('/sessions/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ problem_id: problem.id }),
      }),
    );
  },
  async saveAnswer(session, answer, { createNew = false, name } = {}) {
    assertLength(answer, ANSWER_MAX_LENGTH, '답안은');
    const useExisting = !createNew && session.answerId;
    const payload = { user_answer: answer, status: 'draft', name: name?.trim() || null };
    const response = useExisting
      ? await request(`/sessions/${session.id}/answers/${session.answerId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        })
      : await request(`/sessions/${session.id}/answers`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
    const answerId = response.answer_id;
    const answerName = response.name;
    const answerCreatedAt = useExisting ? session.answerCreatedAt : response.created_at;
    const answers = useExisting
      ? session.answers.map((item) =>
          item.id === answerId ? { ...item, name: answerName, userAnswer: answer } : item,
        )
      : [
          ...session.answers,
          {
            id: answerId,
            name: answerName,
            createdAt: answerCreatedAt,
            status: 'draft',
            userAnswer: answer,
            result: null,
          },
        ];
    return {
      ...session,
      answer,
      answerId,
      answerName,
      answerCreatedAt,
      answerSubmitted: false,
      answers,
    };
  },
  // 채점은 비동기 작업이다. 작업을 큐에 넣고(202) 작업 이벤트를 SSE로 받는다.
  // onProgress({ stage, done, total })는 단계가 바뀔 때마다 불린다.
  // stage: queued → started → input_checked → grammar_done → grading(n/N)
  // → grading_done → output_checked.
  // 연결이 끊겨도 작업은 서버에서 계속 돌므로, 마지막으로 받은 이벤트 다음부터 다시 받는다.
  async grade(session, onProgress) {
    if (!session.answerId) throw new Error('답안을 먼저 저장해주세요.');
    const job = await request(`/sessions/${session.id}/answers/${session.answerId}/grading/jobs`, {
      method: 'POST',
    });
    let response = null;
    let failure = null;
    let lastEventId = null;
    const onEvent = (event, data, id) => {
      if (id) lastEventId = id;
      if (event === 'progress') onProgress?.(data);
      else if (event === 'grammar') onProgress?.({ stage: 'grammar', grammar: data });
      else if (event === 'result') response = data;
      else if (event === 'error') failure = data;
    };
    for (let attempt = 0; attempt <= 3 && !response && !failure; attempt += 1) {
      if (attempt > 0) await sleep(1000 * attempt);
      try {
        await streamEvents(`/grading/jobs/${job.job_id}/events`, onEvent, { lastEventId });
      } catch (error) {
        if (error.code !== 'NETWORK_ERROR' || attempt === 3) throw error;
      }
    }
    if (failure || !response) {
      const error = new Error(failure?.detail || '채점 결과를 받지 못했어요. 다시 시도해주세요.');
      error.status = failure?.status;
      throw error;
    }
    return toResult(response, {
      id: session.answerId,
      name: session.answerName,
      created_at: session.answerCreatedAt,
      user_answer: session.answer,
    });
  },
  async renameAnswer(sessionId, answerId, name) {
    const response = await request(`/sessions/${sessionId}/answers/${answerId}/name`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    return response.name;
  },
  async deleteAnswer(sessionId, answerId) {
    await request(`/sessions/${sessionId}/answers/${answerId}`, { method: 'DELETE' });
  },
  async deleteSession(sessionId) {
    await request(`/sessions/${sessionId}`, { method: 'DELETE' });
  },
  async getSessions() {
    return (await request('/sessions/')).map(toSession);
  },
  async getSession(sessionId) {
    return toSession(await request(`/sessions/${sessionId}`));
  },
  async getRanking(resultId) {
    return request(`/results/${resultId}/ranking`);
  },
  async getSkillReports() {
    return request('/skill-reports/');
  },
  async getSkillReport(reportId) {
    return request(`/skill-reports/${reportId}`);
  },
  async createWeeklySkillReport() {
    return request('/skill-reports/weekly', { method: 'POST' });
  },
  async sendSkillReportEmail(reportId, recipientEmail) {
    return request(`/skill-reports/${reportId}/email`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ recipient_email: recipientEmail }),
    });
  },
  async generateProblemFromReport(reportId) {
    return toProblem(
      await request(`/skill-reports/${reportId}/generated-problem`, { method: 'POST' }),
    );
  },
  async getChat(resultId) {
    try {
      const messages = await request(`/results/${resultId}/chat`);
      return messages.map((message) => ({
        id: message.id,
        role: message.role,
        text: message.content,
      }));
    } catch (error) {
      if (error.status === 404) return [];
      throw error;
    }
  },
  async chat(resultId, content) {
    const response = await request(`/results/${resultId}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    });
    if (response.error) throw new Error(response.error);
    return response.reply;
  },
  // 스트리밍 + 가드레일 Tutor Chat WS 엔드포인트. 브라우저 WebSocket 핸드셰이크는
  // 커스텀 헤더를 못 실으므로 토큰을 쿼리 파라미터로 붙인다(서버가 동일하게 파싱).
  chatSocketUrl(resultId) {
    const token = accessToken ?? '';
    return `${getWebSocketBaseUrl()}/results/${resultId}/chat/ws?token=${encodeURIComponent(token)}`;
  },
};
