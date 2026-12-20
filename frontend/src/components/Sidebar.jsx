import { NavLink } from 'react-router-dom';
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

export default function Sidebar({ isOpen = false, onNavigate, user, isAdmin = false, onLogout }) {
  const menu = isAdmin ? [...items, adminItem] : items;
  return (
    <nav className={`sidebar ${isOpen ? 'is-open' : ''}`} aria-label="주요 메뉴">
      <div className="sidebar-brand">
        <Brand />
      </div>
      <ul className="sidebar-menu">
        {menu.map(([path, label, icon]) => (
          <li key={path}>
            <NavLink
              to={path}
              end={path === '/problems'}
              onClick={onNavigate}
              className={({ isActive }) => `sidebar-item ${isActive ? 'active' : ''}`}
            >
              <svg className="sidebar-icon" viewBox="0 0 24 24" aria-hidden="true">
                {icons[icon]}
              </svg>
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
      {user && (
        <div className="sidebar-user">
          <div className="sidebar-user-name">{user.isGuest ? '게스트' : user.identifier}</div>
          <div className="sidebar-user-sub">
            {user.isGuest ? 'AI 채점은 하루 이용 횟수가 정해져 있어요' : 'Google 계정으로 로그인됨'}
          </div>
          <button type="button" className="ghost-btn full-width" onClick={onLogout}>
            로그아웃
          </button>
        </div>
      )}
    </nav>
  );
}
