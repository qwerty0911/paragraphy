import { useCallback, useEffect, useRef, useState } from 'react';

// 주소의 세션을 불러온다. 실패하면 "불러오는 중"에 머물지 않도록 이유와 다시 시도 함수를 돌려준다.
export function useCurrentSession({ user, session, sessionId, onLoad }) {
  const isCurrentSession = String(session?.id) === sessionId;
  const loadKey = user ? `${user.identifier}:${sessionId}` : null;
  const loadAttemptRef = useRef(null);
  const [loadError, setLoadError] = useState('');

  const loadCurrentSession = useCallback(() => {
    loadAttemptRef.current = loadKey;
    setLoadError('');
    onLoad(sessionId).catch((err) => {
      // 그사이 다른 세션으로 옮겼으면 이전 세션의 오류는 버린다.
      if (loadAttemptRef.current === loadKey) setLoadError(err.message);
    });
  }, [onLoad, sessionId, loadKey]);

  useEffect(() => {
    if (!user || isCurrentSession || loadAttemptRef.current === loadKey) return;
    loadCurrentSession();
  }, [user, isCurrentSession, loadKey, loadCurrentSession]);

  return { isCurrentSession, loadError, loadCurrentSession };
}
