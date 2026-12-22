import EmptyState from './EmptyState';
import ListSkeleton from './ListSkeleton';

export default function SessionLoading({ error, onRetry }) {
  if (!error) return <ListSkeleton />;
  return (
    <EmptyState
      title="답안을 불러오지 못했어요"
      description={error}
      actionLabel="다시 시도"
      onAction={onRetry}
    />
  );
}
