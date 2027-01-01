import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import EmptyState from '../components/EmptyState';
import Workbench from '../components/Workbench';
import SessionLoading from '../components/SessionLoading';
import { useCurrentSession } from '../hooks/useCurrentSession';

export default function AnswerDetailPage({ user, session, onLoad, onSave, onGrade, gradingBusy }) {
  const { sessionId, answerId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  // 문제 선택의 "이어 쓰기"로 들어오면 고치던 상태로 바로 연다.
  const startEditing = location.state?.edit === true;
  const { isCurrentSession, loadError, loadCurrentSession } = useCurrentSession({
    user,
    session,
    sessionId,
    onLoad,
  });
  const [isEditing, setIsEditing] = useState(startEditing);
  // 수정 중에 이미 만들어 둔 다음 회차. 채점이 실패해 다시 시도할 때 회차가 또 늘지 않게 한다.
  const createdAnswerIdRef = useRef(null);
  useEffect(() => {
    setIsEditing(startEditing);
    createdAnswerIdRef.current = null;
  }, [answerId, startEditing]);
  if (!isCurrentSession) return <SessionLoading error={loadError} onRetry={loadCurrentSession} />;

  const answer = session.answers.find((item) => item.id === answerId);
  if (!answer)
    return (
      <EmptyState
        title="답안을 찾을 수 없어요"
        description="삭제된 답안일 수 있어요."
        actionLabel="답안 목록 보기"
        onAction={() => navigate(`/history/${sessionId}`)}
      />
    );

  const saveAsNextRound = async (answerText, options) => {
    const alreadyCreated =
      createdAnswerIdRef.current !== null && createdAnswerIdRef.current === session.answerId;
    const savedSession = await onSave(answerText, { ...options, createNew: !alreadyCreated });
    createdAnswerIdRef.current = savedSession?.answerId ?? null;
    return savedSession;
  };
  const openSavedAnswer = (savedSession) => {
    if (savedSession?.answerId) {
      navigate(`/history/${sessionId}/answers/${savedSession.answerId}`, { replace: true });
    }
  };

  return (
    <Workbench
      userId={user?.identifier}
      gradingBusy={gradingBusy}
      problem={session.problem}
      session={session}
      answerOverride={answer}
      resultOverride={answer.result}
      onSave={isEditing ? saveAsNextRound : undefined}
      onSaveComplete={isEditing ? openSavedAnswer : undefined}
      onGrade={isEditing ? onGrade : undefined}
      onNewAnswer={() => navigate(`/sessions/${sessionId}`, { state: { startNew: true } })}
      onEditAnswer={() => setIsEditing(true)}
      readOnly={!isEditing}
      forceEdit={isEditing}
      historyLayout
    />
  );
}
