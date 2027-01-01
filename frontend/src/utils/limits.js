// 입력 길이 상한. 서버(backend/src/backend/limits.py)와 같은 값이다.
export const ANSWER_MAX_LENGTH = 10_000;
export const PROBLEM_CONTENT_MAX_LENGTH = 20_000;
export const KEYWORD_MAX_LENGTH = 200;
export const TUTOR_MESSAGE_MAX_LENGTH = 2_000;

export function assertLength(text, limit, label) {
  if (text.length > limit) {
    throw new Error(
      `${label} ${limit.toLocaleString()}자까지 쓸 수 있어요. 지금은 ${text.length.toLocaleString()}자예요.`,
    );
  }
}
