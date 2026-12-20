import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import Workbench from '../components/Workbench';
import SessionLoading from '../components/SessionLoading';
import { useCurrentSession } from '../hooks/useCurrentSession';

export default function AnswerDetailPage({ user, session, onLoad, onSave, onGrade }) {
  const { sessionId, answerId } = useParams();
  const navigate = useNavigate();
  const { isCurrentSession, loadError, loadCurrentSession } = useCurrentSession({
    user,
    session,
    sessionId,
    onLoad,
  });
  const [isEditing, setIsEditing] = useState(false);
  useEffect(() => {
    setIsEditing(false);
  }, [answerId]);
  if (!isCurrentSession) return <SessionLoading error={loadError} onRetry={loadCurrentSession} />;

  const answer = session.answers.find((item) => item.id === answerId);
  if (!answer) return <div className="panel-empty">해당 답안을 찾을 수 없습니다.</div>;

  const saveAsNextRound = (answerText, options) =>
    onSave(answerText, { ...options, createNew: true });
  const openSavedAnswer = (savedSession) => {
    if (savedSession?.answerId) {
      navigate(`/history/${sessionId}/answers/${savedSession.answerId}`, { replace: true });
    }
  };

  return (
    <Workbench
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
