// 점수 구간에 따라 막대 색을 3단계로 나눈다: 80% 이상 high, 60% 이상 mid, 그 밖은 low.
export function scoreLevel(value, max = 5) {
  const ratio = max ? value / max : 0;
  if (ratio >= 0.8) return 'high';
  if (ratio >= 0.6) return 'mid';
  return 'low';
}

export function formatDelta(delta) {
  if (delta > 0) return `+${delta}`;
  return String(delta);
}
