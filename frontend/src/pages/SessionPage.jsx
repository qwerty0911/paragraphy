import { useLocation, useParams } from 'react-router-dom';
import Workbench from '../components/Workbench';
import SessionLoading from '../components/SessionLoading';
import { useCurrentSession } from '../hooks/useCurrentSession';

export default function SessionPage({
  user,
  session,
  onLoad,
  onSave,
  onGrade,
  onRename,
  onNewAnswerStateChange,
  gradingBusy,
}) {
  const { sessionId } = useParams();
  const location = useLocation();
  const startNew = location.state?.startNew === true;
  const { isCurrentSession, loadError, loadCurrentSession } = useCurrentSession({
    user,
    session,
    sessionId,
    onLoad,
  });
  if (!isCurrentSession) return <SessionLoading error={loadError} onRetry={loadCurrentSession} />;
  return (
    <Workbench
      userId={user?.identifier}
      gradingBusy={gradingBusy}
      problem={session.problem}
      session={session}
      onSave={onSave}
      onGrade={onGrade}
      onRename={onRename}
      onNewAnswerStateChange={onNewAnswerStateChange}
      startNew={startNew}
    />
  );
}
