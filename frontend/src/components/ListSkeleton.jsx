// 목록을 불러오는 동안 보여 준다. "아직 답안이 없어요" 같은 빈 화면이 먼저 스치지 않게 한다.
export default function ListSkeleton() {
  return (
    <div className="page" role="status">
      <span className="sr-only">목록을 불러오는 중이에요.</span>
      <div className="skeleton skeleton-title" />
      <div className="skeleton-list" aria-hidden="true">
        {[0, 1, 2].map((index) => (
          <div key={index} className="skeleton skeleton-card" />
        ))}
      </div>
    </div>
  );
}
