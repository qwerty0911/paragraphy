export const SKILL_LABELS = {
  claim: '주장',
  evidence_relevance: '이유·근거의 적절성',
  evidence_sufficiency: '이유·근거의 충분성',
  counterargument: '다른 입장에 대한 고려',
  passage_summary: '지문 요약',
};

export const skillLabel = (key) => SKILL_LABELS[key] ?? key;

export function weakestSkill(scores) {
  return scores.reduce((low, score) => (!low || score.score < low.score ? score : low), null);
}

export function averageSkillScore(scores) {
  if (!scores.length) return null;
  return scores.reduce((total, score) => total + score.score, 0) / scores.length;
}
