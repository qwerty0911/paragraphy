import { Link, useLocation } from 'react-router-dom';
import Brand from './Brand';

// 24px 선 아이콘 (장식용이라 스크린리더에서는 숨긴다)
const icons = {
  problems: <path d="M4 5h16M4 12h16M4 19h10" />,
  history: (
    <>
      <path d="M6 3h9l4 4v14H6z" />
      <path d="M9 12h7M9 16h5" />
    </>
  ),
  compare: <path d="M5 20V10M12 20V4M19 20v-7" />,
  admin: (
    <>
      <path d="M4 20h16" />
      <path d="M6 16l4-5 3 3 5-7" />
    </>
  ),
  weekly: (
    <>
      <rect x="4" y="5" width="16" height="15" rx="2" />
      <path d="M4 10h16M9 3v4M15 3v4" />
    </>
  ),
};

const items = [
  ['/problems', '문제 선택', 'problems'],
  ['/history', '답안 기록', 'history'],
  ['/compare', '채점 비교', 'compare'],
  ['/weekly-reports', '주간 분석', 'weekly'],
];

// 관리자 메뉴는 /auth/me가 is_admin=true일 때만 보인다(실제 권한은 백엔드가 검사).
const adminItem = ['/admin', '운영 모니터링', 'admin'];

export default function Sidebar({
  isOpen = false,
  onNavigate,
  user,
  isAdmin = false,
  onLogout,
  onLogin,
}) {
  const { pathname } = useLocation();
  // 답안 작성 화면(/sessions)은 문제 선택에서 이어지는 화면이다.
  const isActive = (path) =>
    pathname.startsWith(path) || (path === '/problems' && pathname.startsWith('/sessions/'));
  const menu = isAdmin ? [...items, adminItem] : items;
  return (
    <nav className={`sidebar ${isOpen ? 'is-open' : ''}`} aria-label="주요 메뉴">
      <div className="sidebar-brand">
        <Brand />
      </div>
      <ul className="sidebar-menu">
        {menu.map(([path, label, icon]) => (
          <li key={path}>
            <Link
              to={path}
              onClick={onNavigate}
              className={`sidebar-item ${isActive(path) ? 'active' : ''}`}
              aria-current={isActive(path) ? 'page' : undefined}
            >
              <svg className="sidebar-icon" viewBox="0 0 24 24" aria-hidden="true">
                {icons[icon]}
              </svg>
              {label}
            </Link>
          </li>
        ))}
      </ul>
      {user && (
        <div className="sidebar-user">
          {user.isGuest ? (
            <>
              <div className="sidebar-user-name">
                게스트 <span className="sidebar-user-badge">로그인 전</span>
              </div>
              <div className="sidebar-user-sub">
                Google로 로그인하면 답안과 채점 기록이 계속 저장돼요
              </div>
              {/* 게스트는 로그아웃 대신 로그인으로 넘어간다. 로그인하면 게스트 세션은 새 토큰으로 바뀐다. */}
              <button type="button" className="primary-btn full-width" onClick={onLogin}>
                로그인
              </button>
            </>
          ) : (
            <>
              <div className="sidebar-user-name">{user.identifier}</div>
              <div className="sidebar-user-sub">Google 계정으로 로그인됨</div>
              <button type="button" className="ghost-btn full-width" onClick={onLogout}>
                로그아웃
              </button>
            </>
          )}
        </div>
      )}
    </nav>
  );
}
