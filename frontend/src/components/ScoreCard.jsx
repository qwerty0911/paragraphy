import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { formatCreatedAt } from '../utils/formatters';
import { formatDelta, scoreLevel } from '../utils/score';

// 가장 낮은 점수 항목을 처음부터 펼쳐 두어 어디서 감점됐는지 바로 보이게 한다.
function lowestIndex(scores) {
  let lowest = -1;
  scores.forEach((item, index) => {
    if (
      lowest === -1 ||
      item.value / item.maxScore < scores[lowest].value / scores[lowest].maxScore
    ) {
      lowest = index;
    }
  });
  return lowest;
}

export default function ScoreCard({ result, previousResult = null }) {
  const [ranking, setRanking] = useState(null);
  const [rankingLoading, setRankingLoading] = useState(false);
  const [openIndex, setOpenIndex] = useState(() => lowestIndex(result.scores));

  useEffect(() => {
    setOpenIndex(lowestIndex(result.scores));
  }, [result?.id]);

  useEffect(() => {
    if (!result?.id) return undefined;
    let cancelled = false;
    setRanking(null);
    setRankingLoading(true);
    api
      .getRanking(result.id)
      .then((data) => !cancelled && setRanking(data))
      .catch(() => !cancelled && setRanking(null))
      .finally(() => !cancelled && setRankingLoading(false));
    return () => {
      cancelled = true;
    };
  }, [result?.id]);

  const delta = previousResult ? result.score - previousResult.score : null;

  return (
    <div className="score-card">
      <div className="score-summary">
        <div className="score-total">
          <strong>{result.score}</strong>
          <span>/ {result.totalMax}</span>
        </div>
        <div className="score-summary-meta">
          {delta === null ? (
            <span className="badge">첫 채점</span>
          ) : (
            <span className={`badge ${delta > 0 ? 'badge-up' : delta < 0 ? 'badge-down' : ''}`}>
              {delta === 0 ? '이전 답안과 같은 점수' : `이전 답안보다 ${formatDelta(delta)}점`}
            </span>
          )}
          {rankingLoading && <span className="score-summary-sub">순위 계산 중</span>}
          {ranking && (
            <span
              className="score-summary-sub"
              title={`같은 문제의 풀이 ${ranking.attempt_count}개 기준`}
            >
              같은 문제 풀이 {ranking.attempt_count}개 중 {ranking.rank}위
            </span>
          )}
          {result.createdAt && (
            <span className="score-summary-sub">채점 {formatCreatedAt(result.createdAt)}</span>
          )}
        </div>
      </div>
      {result.commentary && <p className="overall-comment">{result.commentary}</p>}

      <ul className="criteria-list">
        {result.scores.map((item, index) => {
          const level = scoreLevel(item.value, item.maxScore);
          const open = openIndex === index;
          const hasFeedback = Boolean(item.rationale || item.improvement);
          const panelId = `criteria-panel-${index}`;
          return (
            <li className={`criteria-item ${open ? 'open' : ''}`} key={item.label}>
              <button
                type="button"
                className="criteria-toggle"
                onClick={() => setOpenIndex(open ? -1 : index)}
                aria-expanded={open}
                aria-controls={panelId}
                disabled={!hasFeedback}
              >
                <span className="criteria-label">{item.label}</span>
                <span className={`criteria-score level-${level}`}>
                  {item.value} / {item.maxScore}
                </span>
                {hasFeedback && <span className="criteria-chevron" aria-hidden="true" />}
              </button>
              <div className={`bar level-${level}`} aria-hidden="true">
                <span style={{ width: `${(item.value / item.maxScore) * 100}%` }} />
              </div>
              {open && hasFeedback && (
                <div className="criteria-feedback" id={panelId}>
                  {item.rationale && (
                    <p>
                      <strong>평가</strong>
                      {item.rationale}
                    </p>
                  )}
                  {item.improvement && (
                    <p className="criteria-improve">
                      <strong>개선 제안</strong>
                      {item.improvement}
                    </p>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
