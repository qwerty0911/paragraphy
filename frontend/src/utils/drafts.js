// 저장하지 않은 답안을 탭 안(sessionStorage)에 보관한다. 화면을 옮기거나 새로고침해도 글이 사라지지 않는다.
// 로그인 정보와 같은 저장소라 탭을 닫으면 함께 지워지고, 사용자별로 나눠 둔다.
const PREFIX = 'paragraphy.draft:';

function storage() {
  return typeof window === 'undefined' ? null : window.sessionStorage;
}

const userPrefix = (userId) => `${PREFIX}${userId}:`;

export function draftKey(userId, sessionId, answerId = null) {
  if (!userId || !sessionId) return null;
  return `${userPrefix(userId)}${sessionId}:${answerId ?? 'new'}`;
}

export function readDraft(key) {
  if (!key) return null;
  try {
    return JSON.parse(storage()?.getItem(key) ?? 'null');
  } catch {
    return null;
  }
}

export function writeDraft(key, draft) {
  if (!key) return;
  try {
    storage()?.setItem(key, JSON.stringify({ ...draft, savedAt: Date.now() }));
  } catch {
    // 저장 공간이 없으면 보관만 건너뛴다. 임시 저장 버튼은 그대로 쓸 수 있다.
  }
}

export function removeDraft(key) {
  if (key) storage()?.removeItem(key);
}

function draftEntries(prefix) {
  return Object.keys(storage() ?? {})
    .filter((key) => key.startsWith(prefix))
    .map((key) => ({ key, draft: readDraft(key) }))
    .filter((entry) => entry.draft);
}

export function latestDraft(userId) {
  if (!userId) return null;
  return (
    draftEntries(userPrefix(userId))
      .map((entry) => entry.draft)
      .filter((draft) => draft.answer?.trim())
      .sort((left, right) => right.savedAt - left.savedAt)[0] ?? null
  );
}

// 답안이나 문제를 지우면 거기에 딸린 초안도 지운다.
export function removeDraftsWhere(matches) {
  draftEntries(PREFIX).forEach(({ key, draft }) => matches(draft) && removeDraft(key));
}
