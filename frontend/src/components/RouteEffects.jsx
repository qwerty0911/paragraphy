import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';

const TITLES = [
  [/^\/problems/, '문제 선택'],
  [/^\/sessions\//, '답안 작성'],
  [/^\/history\/[^/]+\/answers\//, '채점 결과'],
  [/^\/history/, '답안 기록'],
  [/^\/compare/, '채점 비교'],
  [/^\/weekly-reports/, '주간 분석'],
  [/^\/admin/, '운영 모니터링'],
  [/^\/privacy/, '개인정보처리방침'],
];

// 화면이 바뀌면 탭 제목을 맞추고 맨 위부터 보여 준다.
export default function RouteEffects() {
  const { pathname } = useLocation();
  useEffect(() => {
    const title = TITLES.find(([pattern]) => pattern.test(pathname))?.[1];
    document.title = title ? `${title} · Paragraphy` : 'Paragraphy · AI 논술 채점';
    document.getElementById('main-content')?.scrollTo(0, 0);
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}
