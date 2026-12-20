import EmptyState from './EmptyState';

export default function SessionLoading({ error, onRetry }) {
  if (!error) return <div className="panel-empty">세션을 불러오는 중입니다.</div>;
  return (
    <EmptyState
      title="답안을 불러오지 못했어요"
      description={error}
      actionLabel="다시 시도"
      onAction={onRetry}
    />
  );
}
