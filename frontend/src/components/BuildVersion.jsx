// 배포 버전 표시: "v1.4.0 · a1b2c3d" (커밋 해시는 GitHub 커밋 링크, 툴팁에 배포 시각)
// 값은 빌드할 때 CD가 넣는다(frontend/Dockerfile 의 build arg). 로컬 개발에서는 "dev".
// 백엔드 쪽은 GET /api/version 으로 같은 정보를 확인할 수 있다.
const REPO_URL = import.meta.env.VITE_REPO_URL || 'https://github.com/qwerty0911/paragraphy';
const version = import.meta.env.VITE_APP_VERSION || '';
const commit = import.meta.env.VITE_GIT_COMMIT || '';
const buildTime = import.meta.env.VITE_BUILD_TIME || '';

function formatKst(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const text = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
  return `${text} KST`;
}

export default function BuildVersion() {
  const shortCommit = commit.slice(0, 7);
  const title = buildTime ? `배포: ${formatKst(buildTime)}` : undefined;

  if (!version && !shortCommit) {
    return <div className="build-version">dev</div>;
  }
  return (
    <div className="build-version" title={title}>
      {version && <span>{version}</span>}
      {version && shortCommit && <span aria-hidden="true"> · </span>}
      {shortCommit && (
        <a
          href={`${REPO_URL}/commit/${commit}`}
          target="_blank"
          rel="noreferrer"
          aria-label={`커밋 ${shortCommit} (GitHub에서 보기)`}
        >
          {shortCommit}
        </a>
      )}
    </div>
  );
}
