import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import CompareTable from '../components/CompareTable';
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
    <div className="picker-view">
      <div className="picker-view-header">
        <div>
          <div className="label-title">{session.problem.title}</div>
          <div className="label-sub">{session.problem.source} · 채점 비교</div>
        </div>
      </div>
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
        <div className="panel-empty">아직 2회 이상 채점된 답안이 없습니다.</div>
      )}
    </div>
  );
}
