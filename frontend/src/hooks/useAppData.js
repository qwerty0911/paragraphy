import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import { removeDraftsWhere } from '../utils/drafts';

export default function useAppData(user) {
  const [problems, setProblems] = useState([]);
  const [session, setSession] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [loadError, setLoadError] = useState('');
  const [listsLoaded, setListsLoaded] = useState(false);

  const refreshProblems = useCallback(async () => {
    setProblems(await api.getProblems());
  }, []);

  const refreshSessions = useCallback(async () => {
    setSessions(await api.getSessions());
  }, []);

  const loadLists = useCallback(async () => {
    setLoadError('');
    try {
      const [loadedProblems, loadedSessions] = await Promise.all([
        api.getProblems(),
        api.getSessions(),
      ]);
      setProblems(loadedProblems);
      setSessions(loadedSessions);
      setListsLoaded(true);
    } catch (err) {
      // 로그인 만료(401)는 로그인 창이 따로 안내한다.
      if (err.status !== 401) setLoadError(err.message);
    }
  }, []);

  useEffect(() => {
    if (user) loadLists();
  }, [user, loadLists]);

  const createSession = useCallback(async (problem) => {
    const created = await api.createSession(problem);
    setSession(created);
    return created;
  }, []);

  const loadSession = useCallback(async (sessionId) => {
    const loaded = await api.getSession(sessionId);
    setSession(loaded);
    return loaded;
  }, []);

  const saveAnswer = useCallback(
    async (answer, options) => {
      if (!session) return;
      const updated = await api.saveAnswer(session, answer, options);
      setSession(updated);
      await refreshSessions();
      return updated;
    },
    [refreshSessions, session],
  );

  const grade = useCallback(
    async (sessionToGrade, onProgress) => {
      if (!sessionToGrade) return;
      await api.grade(sessionToGrade, onProgress);
      // 서버가 재채점 시 기존 결과를 갱신할 수 있으므로, 결과를 단순히
      // 현재 배열에 추가하지 않고 채점 완료 후의 세션을 다시 읽는다.
      const reloaded = await api.getSession(sessionToGrade.id);
      // 채점하는 동안 다른 답안을 열었으면 그 화면을 바꾸지 않는다.
      setSession((prev) => (!prev || prev.id === reloaded.id ? reloaded : prev));
      await refreshSessions();
      return reloaded;
    },
    [refreshSessions],
  );

  const renameAnswer = useCallback(
    async (answerId, name) => {
      if (!answerId) return;
      await api.renameAnswer(session.id, answerId, name);
      setSession((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          answerName: prev.answerId === answerId ? name : prev.answerName,
          results: prev.results.map((item) =>
            item.answerId === answerId ? { ...item, name } : item,
          ),
          answers: prev.answers.map((item) => (item.id === answerId ? { ...item, name } : item)),
        };
      });
    },
    [session],
  );

  const deleteAnswer = useCallback(
    async (sessionId, answerId) => {
      await api.deleteAnswer(sessionId, answerId);
      removeDraftsWhere((draft) => draft.answerId === answerId);
      const reloaded = await api.getSession(sessionId);
      setSession((prev) => (prev && prev.id === sessionId ? reloaded : prev));
      await refreshSessions();
      return reloaded;
    },
    [refreshSessions],
  );

  const deleteSession = useCallback(
    async (sessionId) => {
      await api.deleteSession(sessionId);
      removeDraftsWhere((draft) => draft.sessionId === sessionId);
      setSession((prev) => (prev && prev.id === sessionId ? null : prev));
      await refreshSessions();
    },
    [refreshSessions],
  );

  const createProblem = useCallback(
    async (form) => {
      const created = await api.createProblem(form);
      await refreshProblems();
      return createSession(created);
    },
    [createSession, refreshProblems],
  );

  const deleteProblem = useCallback(
    async (problemId) => {
      await api.deleteProblem(problemId);
      removeDraftsWhere((draft) => draft.problemId === problemId);
      setSession((prev) => (prev && prev.problem.id === problemId ? null : prev));
      await Promise.all([refreshProblems(), refreshSessions()]);
    },
    [refreshProblems, refreshSessions],
  );

  const clear = useCallback(() => {
    setProblems([]);
    setSession(null);
    setSessions([]);
    setLoadError('');
    setListsLoaded(false);
  }, []);

  return {
    problems,
    session,
    sessions,
    loadError,
    listsLoaded,
    loadLists,
    refreshProblems,
    createSession,
    loadSession,
    saveAnswer,
    grade,
    renameAnswer,
    deleteAnswer,
    deleteSession,
    createProblem,
    deleteProblem,
    clear,
  };
}
