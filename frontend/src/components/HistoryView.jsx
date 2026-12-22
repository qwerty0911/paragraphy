import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { formatCreatedAt } from '../utils/formatters';
import { useConfirm } from './ConfirmDialog';
import EmptyState from './EmptyState';

export default function HistoryView({ sessions, compareOnly, onResume, onDelete }) {
  const confirm = useConfirm();
  const [deletingId, setDeletingId] = useState(null);
  const navigate = useNavigate();
  const list = compareOnly ? sessions.filter((session) => session.results.length >= 2) : sessions;
  const empty = compareOnly
    ? {
        title: '비교할 답안이 아직 없어요',
        description: '같은 문제를 두 번 이상 채점하면 점수 변화를 나란히 비교할 수 있어요.',
      }
    : {
        title: '아직 작성한 답안이 없어요',
        description: '첫 문제를 풀면 여기에서 답안과 점수를 다시 볼 수 있어요.',
      };

  const removeSession = async (event, session) => {
    event.stopPropagation();
    if (
      !(await confirm({
        title: '이 문제의 답안을 모두 삭제할까요?',
        description: `‘${session.problem.title}’의 답안 ${session.answers.length}개와 채점 결과, 튜터 대화가 삭제되고, 되돌릴 수 없어요.`,
        confirmLabel: '모두 삭제',
      }))
    )
      return;
    setDeletingId(session.id);
    try {
      await onDelete(session.id);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 className="page-title">{compareOnly ? '채점 비교' : '답안 기록'}</h1>
          <p className="page-sub">
            {compareOnly
              ? '두 번 이상 채점한 문제에서 점수가 어떻게 바뀌었는지 확인해요.'
              : '작성한 답안을 다시 열어 고쳐 쓰고 다시 채점할 수 있어요.'}
          </p>
        </div>
      </header>
      <div className="history-list">
        {list.length ? (
          list.map((session) => {
            const result = session.results.at(-1);
            const resultCount = session.results.length;
            const best = session.results.reduce(
              (top, item) =>
                !top || item.score / item.totalMax > top.score / top.totalMax ? item : top,
              null,
            );
            const status = best
              ? `최고 ${best.score} / ${best.totalMax}${resultCount > 1 ? ` · ${resultCount}회 채점` : ''}`
              : '아직 채점 전';
            return (
              <div className="history-card round-card" key={session.id}>
                <button
                  className="history-card-main round-card-main"
                  onClick={() => onResume(session)}
                >
                  <div className="history-card-title">{session.problem.title}</div>
                  <div className="history-card-meta">
                    {session.problem.source} · 답안 {session.answers.length}개
                  </div>
                </button>
                <div className="history-card-result">
                  <span className={`history-card-score ${result ? '' : 'pending'}`}>{status}</span>
                  {result?.createdAt && (
                    <span className="history-card-time">{formatCreatedAt(result.createdAt)}</span>
                  )}
                </div>
                {onDelete && (
                  <button
                    className="ghost-btn round-delete-btn"
                    disabled={deletingId === session.id}
                    onClick={(event) => removeSession(event, session)}
                  >
                    {deletingId === session.id ? '삭제 중...' : '답안 삭제'}
                  </button>
                )}
              </div>
            );
          })
        ) : (
          <EmptyState
            title={empty.title}
            description={empty.description}
            actionLabel="문제 고르러 가기"
            onAction={() => navigate('/problems')}
          />
        )}
      </div>
    </div>
  );
}
