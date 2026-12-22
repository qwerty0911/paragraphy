// 비어 있는 화면은 오류처럼 보이지 않게, 이유와 다음에 할 일을 함께 보여준다.
export default function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
  disabled = false,
}) {
  return (
    <div className="empty-state">
      <svg className="empty-state-icon" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M6 3h9l4 4v14H6z" />
        <path d="M9 12h7M9 16h5" />
      </svg>
      <strong className="empty-state-title">{title}</strong>
      {description && <p className="empty-state-desc">{description}</p>}
      {actionLabel && onAction && (
        <button type="button" className="primary-btn" onClick={onAction} disabled={disabled}>
          {actionLabel}
        </button>
      )}
    </div>
  );
}
