import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useConfirm } from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import { formatWrittenAt } from '../utils/formatters';
import SessionLoading from '../components/SessionLoading';
import { useCurrentSession } from '../hooks/useCurrentSession';

export default function AnswerListPage({ user, session, onLoad, onDelete }) {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const { isCurrentSession, loadError, loadCurrentSession } = useCurrentSession({
    user,
    session,
    sessionId,
    onLoad,
  });
  const confirm = useConfirm();
  const [deletingId, setDeletingId] = useState(null);
  if (!isCurrentSession) return <SessionLoading error={loadError} onRetry={loadCurrentSession} />;

  const removeAnswer = async (answer) => {
    if (
      !(await confirm({
        title: `${answer.name} 답안을 삭제할까요?`,
        description: '채점 결과와 튜터 대화도 함께 삭제되고, 되돌릴 수 없어요.',
        confirmLabel: '답안 삭제',
      }))
    )
      return;
    setDeletingId(answer.id);
    try {
      await onDelete(sessionId, answer.id);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="page">
      <button type="button" className="back-link" onClick={() => navigate('/history')}>
        ← 답안 기록
      </button>
      <header className="page-header">
        <div>
          <h1 className="page-title">{session.problem.title}</h1>
          <p className="page-sub">
            {session.problem.source} · 지금까지 작성한 답안 {session.answers.length}개
          </p>
        </div>
        <button
          className="primary-btn"
          onClick={() =>
            // 마지막 답안이 쓰다 만 초안이면 이어 쓰고, 이미 채점했으면 새 회차를 시작한다.
            navigate(`/sessions/${sessionId}`, { state: { startNew: session.answerSubmitted } })
          }
        >
          {session.answerSubmitted ? '새 답안 쓰기' : '이어 쓰기'}
        </button>
      </header>
      <div className="history-list">
        {session.answers.length ? (
          session.answers.map((item) => (
            <div className="history-card round-card" key={item.id}>
              <button
                className="history-card-main round-card-main"
                onClick={() => navigate(`/history/${sessionId}/answers/${item.id}`)}
              >
                <div className="history-card-title">{item.name}</div>
                <div className="history-card-meta">{formatWrittenAt(item.createdAt)}</div>
              </button>
              <span className={`history-card-score ${item.result ? '' : 'pending'}`}>
                {item.result ? `${item.result.score} / ${item.result.totalMax}` : '미채점'}
              </span>
              <button
                className="ghost-btn round-delete-btn"
                disabled={deletingId === item.id}
                onClick={() => removeAnswer(item)}
              >
                {deletingId === item.id ? '삭제 중...' : '답안 삭제'}
              </button>
            </div>
          ))
        ) : (
          <EmptyState
            title="아직 작성한 답안이 없어요"
            description="이 문제로 첫 답안을 써 보세요."
            actionLabel="답안 쓰기"
            onAction={() => navigate(`/sessions/${sessionId}`)}
          />
        )}
      </div>
    </div>
  );
}
