import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useMatch,
  useNavigate,
} from 'react-router-dom';
import { api } from './api/client';
import AgentProgress, { applyGradingEvent } from './components/AgentProgress';
import Brand from './components/Brand';
import { ConfirmProvider } from './components/ConfirmDialog';
import EmptyState from './components/EmptyState';
import ListSkeleton from './components/ListSkeleton';
import LoginModal from './components/LoginModal';
import RouteEffects from './components/RouteEffects';
import Sidebar from './components/Sidebar';
import TutorChatModal from './components/TutorChatModal';
import useAppData from './hooks/useAppData';
import AnswerDetailPage from './pages/AnswerDetailPage';
import AnswerListPage from './pages/AnswerListPage';
import ComparePage from './pages/ComparePage';
import HistoryPage from './pages/HistoryPage';
import LandingPage from './pages/LandingPage';
import OAuthCallbackPage from './pages/OAuthCallbackPage';
import PrivacyPage from './pages/PrivacyPage';
import ProblemsPage from './pages/ProblemsPage';
import SessionPage from './pages/SessionPage';
import WeeklyReportDetailPage from './pages/WeeklyReportDetailPage';
import WeeklyReportsPage from './pages/WeeklyReportsPage';

// 차트 라이브러리를 쓰는 화면은 열 때만 내려받는다.
const AdminPage = lazy(() => import('./pages/AdminPage'));
const ComparisonPage = lazy(() => import('./pages/ComparisonPage'));

const ERROR_DISMISS_SECONDS = 8;

function AppLayout({
  user,
  setUser,
  data,
  actions,
  error,
  errorProgress,
  clearError,
  notice,
  clearNotice,
  agentTask,
}) {
  const navigate = useNavigate();
  const [isWritingNewAnswer, setIsWritingNewAnswer] = useState(false);
  const [isNavOpen, setIsNavOpen] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const [isLoginOpen, setIsLoginOpen] = useState(false);
  useEffect(() => {
    if (!user || user.isGuest) {
      setIsAdmin(false);
      return undefined;
    }
    let cancelled = false;
    api
      .getMyProfile()
      .then((profile) => !cancelled && setIsAdmin(!!profile?.is_admin))
      .catch(() => !cancelled && setIsAdmin(false));
    return () => {
      cancelled = true;
    };
  }, [user]);
  const isSessionPage = useMatch('/sessions/:sessionId');
  const historyAnswerMatch = useMatch('/history/:sessionId/answers/:answerId');
  const historyAnswer =
    historyAnswerMatch && String(data.session?.id) === historyAnswerMatch.params.sessionId
      ? data.session?.answers?.find((item) => item.id === historyAnswerMatch.params.answerId)
      : null;
  const tutorResult = historyAnswerMatch
    ? historyAnswer?.result
    : isSessionPage && !isWritingNewAnswer && data.session?.answerSubmitted
      ? data.session.results.at(-1)
      : null;
  // 목록을 못 불러왔으면 "불러오는 중"이나 빈 목록 대신 이유와 다시 시도 버튼을 보여 준다.
  const withLists = (page) =>
    data.loadError ? (
      <EmptyState
        title="목록을 불러오지 못했어요"
        description={data.loadError}
        actionLabel="다시 시도"
        onAction={data.loadLists}
      />
    ) : data.listsLoaded ? (
      page
    ) : (
      <ListSkeleton />
    );
  const isGrading = agentTask?.label === '채점';
  const logout = () => {
    api.clearToken();
    actions.clear();
    setUser(null);
    navigate('/problems');
  };

  return (
    <>
      {error && (
        <div className="error-banner" role="alert">
          <div className="error-banner-row">
            <span className="error-banner-message">{error}</span>
            <button type="button" onClick={clearError} aria-label="오류 메시지 닫기">
              닫기 ✕
            </button>
          </div>
          <div className="error-banner-progress" aria-hidden="true">
            <div className="error-banner-progress-value" style={{ width: `${errorProgress}%` }} />
          </div>
        </div>
      )}
      {notice && (
        <div className="notice-banner" role="status">
          <span>{notice.text}</span>
          <Link to={notice.to} onClick={clearNotice}>
            결과 보기
          </Link>
          <button type="button" onClick={clearNotice} aria-label="알림 닫기">
            ✕
          </button>
        </div>
      )}
      <div className="page-wrap">
        <a className="skip-link" href="#main-content">
          본문으로 건너뛰기
        </a>
        <header className="topbar">
          <button
            type="button"
            className="nav-toggle"
            aria-label={isNavOpen ? '메뉴 닫기' : '메뉴 열기'}
            aria-expanded={isNavOpen}
            onClick={() => setIsNavOpen((open) => !open)}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              {isNavOpen ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
            </svg>
          </button>
          <Brand />
        </header>
        <AgentProgress task={agentTask} />
        <div className="app-shell">
          <Sidebar
            isOpen={isNavOpen}
            onNavigate={() => setIsNavOpen(false)}
            user={user}
            isAdmin={isAdmin}
            onLogout={logout}
            onLogin={() => {
              setIsNavOpen(false);
              setIsLoginOpen(true);
            }}
          />
          {isNavOpen && <div className="sidebar-backdrop" onClick={() => setIsNavOpen(false)} />}
          <main className="main-content" id="main-content" tabIndex={-1}>
            <Suspense fallback={<ListSkeleton />}>
              <Routes>
                <Route
                  path="/problems"
                  element={withLists(
                    <ProblemsPage
                      user={user}
                      problems={data.problems}
                      sessions={data.sessions}
                      onRefresh={actions.refreshProblems}
                      onSelect={actions.createSession}
                      onGenerate={actions.generateRubric}
                      onCreate={actions.createProblem}
                      onDeleteProblem={actions.deleteProblem}
                      onRecommend={actions.recommendProblems}
                    />,
                  )}
                />
                <Route
                  path="/sessions/:sessionId"
                  element={
                    <SessionPage
                      user={user}
                      session={data.session}
                      onLoad={actions.loadSession}
                      onSave={actions.saveAnswer}
                      onGrade={actions.grade}
                      onRename={actions.renameAnswer}
                      onNewAnswerStateChange={setIsWritingNewAnswer}
                      gradingBusy={isGrading}
                    />
                  }
                />
                <Route
                  path="/history"
                  element={withLists(
                    <HistoryPage sessions={data.sessions} onDelete={actions.deleteSession} />,
                  )}
                />
                <Route
                  path="/history/:sessionId"
                  element={
                    <AnswerListPage
                      user={user}
                      session={data.session}
                      onLoad={actions.loadSession}
                      onDelete={actions.deleteAnswer}
                    />
                  }
                />
                <Route
                  path="/history/:sessionId/answers/:answerId"
                  element={
                    <AnswerDetailPage
                      user={user}
                      session={data.session}
                      onLoad={actions.loadSession}
                      onSave={actions.saveAnswer}
                      onGrade={actions.grade}
                      gradingBusy={isGrading}
                    />
                  }
                />
                <Route
                  path="/compare"
                  element={withLists(<ComparePage sessions={data.sessions} />)}
                />
                <Route
                  path="/compare/:sessionId"
                  element={
                    <ComparisonPage
                      user={user}
                      session={data.session}
                      onLoad={actions.loadSession}
                    />
                  }
                />
                <Route
                  path="/weekly-reports"
                  element={
                    <WeeklyReportsPage
                      user={user}
                      onCreateReport={actions.createWeeklySkillReport}
                    />
                  }
                />
                <Route
                  path="/weekly-reports/:reportId"
                  element={
                    <WeeklyReportDetailPage
                      user={user}
                      onRefreshProblems={actions.refreshProblems}
                      onGenerateProblem={actions.generateProblemFromReport}
                    />
                  }
                />
                <Route path="/admin" element={<AdminPage user={user} />} />
                <Route path="*" element={<Navigate to="/problems" replace />} />
              </Routes>
            </Suspense>
          </main>
        </div>
      </div>
      {user && tutorResult && <TutorChatModal session={data.session} result={tutorResult} />}
      {!user && <LoginModal onGuestLogin={actions.guestLogin} />}
      {user?.isGuest && isLoginOpen && (
        <LoginModal isGuestUpgrade onClose={() => setIsLoginOpen(false)} />
      )}
    </>
  );
}

function ParagraphyApp() {
  const [user, setUser] = useState(() => api.getStoredUser());
  const [error, setError] = useState('');
  const [errorProgress, setErrorProgress] = useState(0);
  const [errorDismissAt, setErrorDismissAt] = useState(null);
  const [notice, setNotice] = useState(null);
  const clearNotice = useCallback(() => setNotice(null), []);
  const [agentTask, setAgentTask] = useState(null);
  const agentTaskId = useRef(0);
  const data = useAppData(user);
  useEffect(() => {
    const handleAuthExpired = () => {
      data.clear();
      setNotice(null);
      setUser(null);
    };
    window.addEventListener('paragraphy:auth-expired', handleAuthExpired);
    return () => window.removeEventListener('paragraphy:auth-expired', handleAuthExpired);
  }, [data.clear]);
  const clearError = useCallback(() => {
    setError('');
    setErrorProgress(0);
    setErrorDismissAt(null);
  }, []);
  const reportError = useCallback((err) => {
    setError(err?.message || '알 수 없는 오류가 발생했습니다. 잠시 후 다시 시도해주세요.');
    setErrorProgress(100);
    setErrorDismissAt(Date.now() + ERROR_DISMISS_SECONDS * 1000);
  }, []);
  useEffect(() => {
    if (!error || errorDismissAt === null) return undefined;

    const updateRemaining = () => {
      const millisecondsRemaining = Math.max(0, errorDismissAt - Date.now());
      setErrorProgress((millisecondsRemaining / (ERROR_DISMISS_SECONDS * 1000)) * 100);
      if (millisecondsRemaining === 0) {
        setError('');
        setErrorDismissAt(null);
      }
    };

    updateRemaining();
    const timer = window.setInterval(updateRemaining, 50);
    return () => window.clearInterval(timer);
  }, [error, errorDismissAt]);
  const protect = useCallback(
    (callback) =>
      async (...args) => {
        try {
          return await callback(...args);
        } catch (err) {
          reportError(err);
          throw err;
        }
      },
    [reportError],
  );
  const runAgentTask = useCallback(async (label, callback) => {
    const id = ++agentTaskId.current;
    setAgentTask({ id, label, startedAt: Date.now() });
    try {
      return await callback();
    } finally {
      setAgentTask((current) => (current?.id === id ? null : current));
    }
  }, []);
  const trackAgent = useCallback(
    (label, callback) =>
      (...args) =>
        runAgentTask(label, () => callback(...args)),
    [runAgentTask],
  );
  // 채점은 SSE로 실제 진행 단계를 받으므로, 시간 추정 대신 그 단계를 진행 바에 보여 준다.
  const gradeWithProgress = useCallback(
    async (session) => {
      const startedAt = window.location.pathname;
      const graded = await runAgentTask('채점', () =>
        protect(data.grade)(session, (event) => {
          setAgentTask((current) =>
            current?.label === '채점'
              ? { ...current, grading: applyGradingEvent(current.grading, event) }
              : current,
          );
        }),
      );
      // 기다리는 동안 다른 화면으로 갔으면 끌고 오지 않고 알림으로 알려 준다.
      if (window.location.pathname !== startedAt) {
        setNotice({
          text: `‘${session.problem.title}’ 채점이 끝났어요.`,
          to: `/history/${session.id}/answers/${session.answerId}`,
        });
      }
      return graded;
    },
    [data.grade, protect, runAgentTask],
  );
  const actions = {
    refreshProblems: protect(data.refreshProblems),
    createSession: protect(data.createSession),
    loadSession: protect(data.loadSession),
    saveAnswer: protect(data.saveAnswer),
    grade: gradeWithProgress,
    renameAnswer: protect(data.renameAnswer),
    deleteAnswer: protect(data.deleteAnswer),
    deleteSession: protect(data.deleteSession),
    createProblem: protect(data.createProblem),
    deleteProblem: protect(data.deleteProblem),
    generateRubric: trackAgent('채점 기준 생성', protect(api.generateRubric)),
    recommendProblems: trackAgent('문제 추천·생성', protect(api.recommendProblems)),
    createWeeklySkillReport: trackAgent('주간 리포트 분석', protect(api.createWeeklySkillReport)),
    generateProblemFromReport: trackAgent(
      'AI 맞춤 문제 생성',
      protect(api.generateProblemFromReport),
    ),
    clear: () => {
      data.clear();
      setNotice(null);
    },
    guestLogin: protect(async () => setUser(await api.guestLogin())),
  };

  return (
    <Routes>
      <Route path="/" element={<LandingPage user={user} onGuestLogin={actions.guestLogin} />} />
      <Route path="/oauth/callback" element={<OAuthCallbackPage onLogin={setUser} />} />
      <Route path="/privacy" element={<PrivacyPage />} />
      <Route
        path="/*"
        element={
          <AppLayout
            user={user}
            setUser={setUser}
            data={data}
            actions={actions}
            error={error}
            errorProgress={errorProgress}
            clearError={clearError}
            notice={notice}
            clearNotice={clearNotice}
            agentTask={agentTask}
          />
        }
      />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter basename={import.meta.env.BASE_URL}>
      <RouteEffects />
      <ConfirmProvider>
        <ParagraphyApp />
      </ConfirmProvider>
    </BrowserRouter>
  );
}
