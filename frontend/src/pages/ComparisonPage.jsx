import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import CompareTable from '../components/CompareTable';
import EmptyState from '../components/EmptyState';
import { formatDelta } from '../utils/score';
import ComparisonChart from '../components/ComparisonChart';
import {
  COMPARISON_ITEM_MAX_WIDTH,
  COMPARISON_ITEM_MIN_WIDTH,
  COMPARISON_LABEL_MAX_WIDTH,
  COMPARISON_LABEL_MIN_WIDTH,
} from '../utils/comparisonData';

export default function ComparisonPage({ user, session, onLoad }) {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const isCurrentSession = String(session?.id) === sessionId;
  const comparisonScrollRef = useRef(null);
  const [comparisonAvailableWidth, setComparisonAvailableWidth] = useState(0);
  const loadAttemptRef = useRef(null);
  const loadKey = user ? `${user.identifier}:${sessionId}` : null;
  useEffect(() => {
    if (!user || isCurrentSession || loadAttemptRef.current === loadKey) return;
    loadAttemptRef.current = loadKey;
    onLoad(sessionId).catch(() => {});
  }, [user, sessionId, isCurrentSession, onLoad, loadKey]);
  useEffect(() => {
    const element = comparisonScrollRef.current;
    if (!element) return undefined;

    const updateAvailableWidth = () => {
      const horizontalPadding =
        Number.parseFloat(
          getComputedStyle(element).getPropertyValue('--comparison-horizontal-padding'),
        ) || 38;
      setComparisonAvailableWidth(Math.max(0, element.clientWidth - horizontalPadding));
    };

    updateAvailableWidth();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(updateAvailableWidth);
    observer.observe(element);
    return () => observer.disconnect();
  }, [sessionId, isCurrentSession]);
  if (!isCurrentSession) return <div className="panel-empty">세션을 불러오는 중입니다.</div>;

  const resultCount = session.results.length;
  const totalDelta = resultCount > 1 ? session.results.at(-1).score - session.results[0].score : 0;
  const comparisonMinContentWidth =
    COMPARISON_LABEL_MIN_WIDTH + COMPARISON_ITEM_MIN_WIDTH * resultCount;
  const comparisonMaxContentWidth =
    COMPARISON_LABEL_MAX_WIDTH + COMPARISON_ITEM_MAX_WIDTH * resultCount;
  const targetContentWidth = Math.min(
    comparisonMaxContentWidth,
    Math.max(comparisonMinContentWidth, comparisonAvailableWidth || comparisonMinContentWidth),
  );
  const labelRoom = COMPARISON_LABEL_MAX_WIDTH - COMPARISON_LABEL_MIN_WIDTH;
  const itemRoom = COMPARISON_ITEM_MAX_WIDTH - COMPARISON_ITEM_MIN_WIDTH;
  const totalRoom = labelRoom + itemRoom * resultCount;
  const contentExpansion = targetContentWidth - comparisonMinContentWidth;
  const comparisonLabelWidth = Math.round(
    COMPARISON_LABEL_MIN_WIDTH + (contentExpansion * labelRoom) / totalRoom,
  );
  const comparisonItemWidth = Math.round(
    COMPARISON_ITEM_MIN_WIDTH + (contentExpansion * itemRoom) / totalRoom,
  );
  const comparisonContentWidth = comparisonLabelWidth + comparisonItemWidth * resultCount;

  return (
    <div className="page">
      <button type="button" className="back-link" onClick={() => navigate('/compare')}>
        ← 채점 비교
      </button>
      <header className="page-header">
        <div>
          <h1 className="page-title">{session.problem.title}</h1>
          <p className="page-sub">{session.problem.source} · 채점 비교</p>
        </div>
      </header>
      {resultCount > 1 && (
        <div className="round-summary" aria-label="차수별 총점">
          {session.results.map((result, index) => (
            <div key={result.id} className="round-summary-item">
              {index > 0 && (
                <svg className="round-summary-arrow" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M5 12h14M13 6l6 6-6 6" />
                </svg>
              )}
              <button
                type="button"
                className={`round-stat ${index === resultCount - 1 ? 'latest' : ''}`}
                onClick={() => navigate(`/history/${sessionId}/answers/${result.answerId}`)}
              >
                <span className="round-stat-label">{result.name || `${index + 1}차`}</span>
                <span className="round-stat-value">
                  <strong>{result.score}</strong> / {result.totalMax}
                </span>
              </button>
            </div>
          ))}
          <span
            className={`badge ${totalDelta > 0 ? 'badge-up' : totalDelta < 0 ? 'badge-down' : ''}`}
          >
            첫 채점 대비 {formatDelta(totalDelta)}점
          </span>
        </div>
      )}
      {session.results.length > 1 ? (
        <div
          ref={comparisonScrollRef}
          className="comparison-scroll"
          style={{
            '--comparison-content-width': `${comparisonContentWidth}px`,
            '--comparison-label-width': `${comparisonLabelWidth}px`,
            '--comparison-item-width': `${comparisonItemWidth}px`,
          }}
        >
          <div className="comparison-scroll-content">
            <ComparisonChart
              results={session.results}
              truncate={false}
              labelWidth={comparisonLabelWidth}
            />
            <CompareTable
              results={session.results}
              truncate={false}
              onSelectRound={(answerId) => navigate(`/history/${sessionId}/answers/${answerId}`)}
            />
          </div>
        </div>
      ) : (
        <EmptyState
          title="아직 한 번만 채점했어요"
          description="같은 문제를 고쳐 쓰고 다시 채점하면 점수 변화를 비교할 수 있어요."
          actionLabel="다시 써 보기"
          onAction={() => navigate(`/sessions/${sessionId}`, { state: { startNew: true } })}
        />
      )}
    </div>
  );
}
