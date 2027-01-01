import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { draftKey, readDraft, removeDraft, writeDraft } from '../utils/drafts';
import { formatWrittenAt } from '../utils/formatters';
import { ANSWER_MAX_LENGTH } from '../utils/limits';
import AnnotatedAnswer from './AnnotatedAnswer';
import EmptyState from './EmptyState';
import ResultPanel from './ResultPanel';
import RubricModal from './RubricModal';

const initialMode = (session, readOnly, forceEdit, startNew) => {
  if (readOnly) return 'view';
  if (startNew) return 'new';
  if (forceEdit) return 'edit';
  return session?.answerSubmitted ? 'view' : 'edit';
};

export default function Workbench({
  userId,
  gradingBusy = false,
  problem,
  session,
  onSave,
  onSaveComplete,
  onGrade,
  onNewAnswerStateChange,
  answerOverride = null,
  resultOverride,
  onNewAnswer,
  onEditAnswer,
  readOnly = false,
  forceEdit = false,
  historyLayout = false,
  startNew = false,
}) {
  const navigate = useNavigate();
  const answerValue = answerOverride?.userAnswer ?? session?.answer ?? '';
  const answerName = answerOverride?.name ?? session?.answerName ?? '';
  const [answer, setAnswer] = useState(startNew ? '' : answerValue);
  const [name, setName] = useState(startNew || forceEdit ? '' : answerName);
  // 마지막으로 저장된 내용. 지금 글과 다르면 저장하지 않은 상태다.
  const [baseline, setBaseline] = useState({ answer, name });
  // 지금 글을 어느 초안에 보관할지. 화면을 다 맞춘 뒤에만 정해져서, 여는 도중에 초안을 지우지 않는다.
  const [openedDraftKey, setOpenedDraftKey] = useState(null);
  const [restored, setRestored] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showRubric, setShowRubric] = useState(false);
  const [showProblem, setShowProblem] = useState(false);
  const [showAnswer, setShowAnswer] = useState(true);
  const [saved, setSaved] = useState('');
  const [grading, setGrading] = useState(false);
  const [mode, setMode] = useState(() => initialMode(session, readOnly, forceEdit, startNew));
  const [selectedCorrectionIndex, setSelectedCorrectionIndex] = useState(null);
  const [proofFocusId, setProofFocusId] = useState(0);
  const latestResult = resultOverride === undefined ? session?.results.at(-1) : resultOverride;
  const editable = mode !== 'view';
  const pendingNewRound = mode === 'new';
  // 답안을 보는 화면(채점 후 포함)은 왼쪽에 문제·답안, 오른쪽에 결과를 둔다. 쓰는 화면은
  // 오른쪽이 편집기 자리라서, 이전 회차 결과가 있어도 편집기를 결과로 바꾸지 않는다.
  const keepHistoryLayout = historyLayout || readOnly || !editable;
  const result = pendingNewRound || (editable && !keepHistoryLayout) ? null : latestResult;
  // 이미 채점한 답안을 고치면 덮어쓰지 않고 다음 회차로 저장한다(점수와 답안이 어긋나지 않게).
  const editsGradedAnswer = mode === 'edit' && !forceEdit && Boolean(session?.answerSubmitted);
  const savesAsNewRound = pendingNewRound || editsGradedAnswer;
  const resultIndex = result
    ? (session?.results ?? []).findIndex((item) => item.id === result.id)
    : -1;
  const previousResult = resultIndex > 0 ? session.results[resultIndex - 1] : null;
  // 고치거나 새로 쓰는 답안마다 따로 보관한다. 채점된 답안을 고치던 글은 그 답안 화면으로 돌아가 잇는다.
  const editingAnswerId = answerOverride?.id ?? session?.answerId ?? null;
  const draftKeyFor = (nextMode) =>
    draftKey(userId, session?.id, nextMode === 'new' ? null : editingAnswerId);
  const currentDraftKey = draftKeyFor(mode);
  const isDirty =
    editable &&
    (answer !== baseline.answer || name !== baseline.name) &&
    (mode !== 'new' || Boolean(answer.trim() || name.trim()));

  // 화면을 열거나 모드를 바꿀 때 한 번에 맞춘다. 저장하지 않고 떠났던 글이 있으면 되살린다.
  const openMode = (nextMode) => {
    const base = {
      answer: nextMode === 'new' ? '' : answerValue,
      // 채점된 답안을 고치면 다음 회차가 되므로 이름을 비워 둔다.
      name: nextMode === 'new' || nextMode === 'edit-next' ? '' : answerName,
    };
    const resolvedMode = nextMode === 'edit-next' ? 'edit' : nextMode;
    const draft = resolvedMode === 'view' ? null : readDraft(draftKeyFor(resolvedMode));
    setBaseline(base);
    setAnswer(draft?.answer ?? base.answer);
    setName(draft?.name ?? base.name);
    setRestored(Boolean(draft));
    setOpenedDraftKey(draftKeyFor(resolvedMode));
    setSaved('');
    setMode(resolvedMode);
    setShowProblem(false);
    setShowAnswer(true);
    setSelectedCorrectionIndex(null);
  };
  useEffect(() => {
    openMode(
      forceEdit && !readOnly ? 'edit-next' : initialMode(session, readOnly, forceEdit, startNew),
    );
  }, [session?.id, answerOverride?.id, readOnly, forceEdit, startNew]);
  useEffect(() => {
    if (!editable || openedDraftKey !== currentDraftKey) return;
    if (!isDirty) {
      removeDraft(currentDraftKey);
      return;
    }
    const continuesSaved = mode === 'edit' && !forceEdit && !session?.answerSubmitted;
    writeDraft(currentDraftKey, {
      answer,
      name,
      title: problem?.title ?? '',
      sessionId: session?.id,
      problemId: problem?.id,
      answerId: mode === 'new' ? null : editingAnswerId,
      path:
        mode === 'new' || continuesSaved
          ? `/sessions/${session?.id}`
          : `/history/${session?.id}/answers/${editingAnswerId}`,
      state: mode === 'new' ? { startNew: true } : continuesSaved ? null : { edit: true },
    });
  }, [answer, name, mode, isDirty, currentDraftKey, openedDraftKey]);
  // 탭을 닫으면 보관한 글도 사라지므로 브라우저가 한 번 더 묻게 한다.
  useEffect(() => {
    if (!isDirty) return undefined;
    const warn = (event) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [isDirty]);
  useEffect(() => {
    onNewAnswerStateChange?.(mode === 'new');
  }, [mode, onNewAnswerStateChange]);
  if (!problem)
    return (
      <EmptyState
        title="먼저 문제를 골라 주세요"
        description="등록된 문제를 고르거나 직접 문제를 입력하면 여기에서 답안을 쓸 수 있어요."
        actionLabel="문제 고르러 가기"
        onAction={() => navigate('/problems')}
      />
    );
  const startNewAnswer = () => {
    if (onNewAnswer) {
      onNewAnswer();
      return;
    }
    openMode('new');
  };
  const editAnswer = () => {
    if (onEditAnswer) {
      onEditAnswer();
      return;
    }
    openMode('edit-next');
  };
  // 저장이 끝난 글은 더 보관하지 않는다. 다음 저장은 방금 만든 답안에 덮어쓴다.
  const markSaved = (savedSession) => {
    removeDraft(currentDraftKey);
    const savedName = savedSession?.answerName ?? name;
    setBaseline({ answer, name: savedName });
    setName(savedName);
    setRestored(false);
    setOpenedDraftKey(
      draftKey(userId, session?.id, answerOverride?.id ?? savedSession?.answerId ?? null),
    );
    setMode('edit');
  };
  const discardRestored = () => {
    setAnswer(baseline.answer);
    setName(baseline.name);
    setRestored(false);
  };
  const save = async () => {
    setSaving(true);
    try {
      const savedSession = await onSave(answer, { createNew: savesAsNewRound, name });
      markSaved(savedSession);
      onSaveComplete?.(savedSession);
      setSaved('임시 저장되었습니다.');
      setTimeout(() => setSaved(''), 2200);
    } catch (err) {
      setSaved(err.message || '임시 저장에 실패했습니다.');
    } finally {
      setSaving(false);
    }
  };
  const grade = async () => {
    setGrading(true);
    setSaved('');
    const startedAt = window.location.pathname;
    try {
      const savedSession = await onSave(answer, { createNew: savesAsNewRound, name });
      // 저장은 끝났으니, 채점이 실패해 다시 눌러도 새 회차를 또 만들지 않고 같은 답안을 쓴다.
      markSaved(savedSession);
      await onGrade(savedSession);
      // 기다리는 동안 다른 화면으로 갔으면 알림(App)이 결과로 안내한다.
      if (window.location.pathname !== startedAt) return;
      setMode('view');
      navigate(`/history/${savedSession.id}/answers/${savedSession.answerId}`, {
        replace: true,
        state: { fromGrading: true },
      });
    } catch (err) {
      setSaved(err.message || '채점 요청에 실패했습니다.');
    } finally {
      setGrading(false);
    }
  };
  const isAnswerView = !editable;
  const editor = (
    <section
      className={`answer-box ${keepHistoryLayout ? 'answer-view-module' : ''} ${isAnswerView ? `${showAnswer ? 'expanded' : 'collapsed'}` : ''}`}
    >
      <div className="answer-header">
        {isAnswerView ? (
          <button
            type="button"
            className="module-toggle"
            onClick={() => setShowAnswer((visible) => !visible)}
            aria-expanded={showAnswer}
            aria-controls="answerBody"
          >
            <span className={`module-chevron ${showAnswer ? 'expanded' : ''}`} aria-hidden="true" />
            <span className="answer-title">답안 보기</span>
          </button>
        ) : (
          <div className="answer-title">답안 작성</div>
        )}
        {editable && (
          <input
            className="answer-name-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={50}
            placeholder={
              savesAsNewRound || forceEdit ? '답안 이름 (비워두면 자동으로 N회차)' : '답안 이름'
            }
            aria-label="답안 이름"
            readOnly={grading}
          />
        )}
        <div className="word-counter">
          {answer.trim().length}자
          {answer.length > ANSWER_MAX_LENGTH && ` · ${ANSWER_MAX_LENGTH.toLocaleString()}자까지`}
        </div>
      </div>
      <div
        id="answerBody"
        className={`module-body ${!isAnswerView || showAnswer ? 'is-open' : ''}`}
        aria-hidden={isAnswerView && !showAnswer}
      >
        {pendingNewRound && session?.answers?.length > 0 && (
          <div className="new-round-notice">
            <span>
              이 문제에 이전 답안 {session.answers.length}개가 있습니다. 새 답안은 새 회차로
              저장됩니다.
            </span>
            <button
              type="button"
              className="ghost-btn"
              onClick={() => navigate(`/history/${session.id}`)}
            >
              이전 답안 보기
            </button>
          </div>
        )}
        {((forceEdit && answerOverride) || editsGradedAnswer) && (
          <div className="new-round-notice">
            <span>
              현재 답안을 수정합니다. 저장하거나 채점하면 수정 내용이 다음 회차로 추가됩니다.
            </span>
          </div>
        )}
        {editable && restored && (
          <div className="new-round-notice" role="status">
            <span>저장하지 않고 나갔던 글을 되살렸어요.</span>
            <button type="button" className="ghost-btn" onClick={discardRestored}>
              {mode === 'new' ? '지우고 새로 쓰기' : '저장된 답안으로 되돌리기'}
            </button>
          </div>
        )}
        <div className="highlight-wrap">
          {!editable && result ? (
            <AnnotatedAnswer
              text={answer}
              corrections={result.errors}
              selectedIndex={selectedCorrectionIndex}
              onSelect={(index) => {
                setSelectedCorrectionIndex(index);
                if (index !== null) setProofFocusId((value) => value + 1);
              }}
            />
          ) : (
            <textarea
              className="answer-input"
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="여기에 답안을 작성하세요."
              aria-label="답안"
              readOnly={grading}
              spellCheck="false"
            />
          )}
        </div>
        {editable ? (
          <div className="answer-actions">
            <span className="save-status" role="status">
              {saved || (isDirty ? '저장하지 않은 내용이 있어요' : '')}
            </span>
            <button
              className="ghost-btn"
              disabled={saving || grading || !answer.trim()}
              onClick={save}
            >
              {saving ? '저장 중...' : '임시 저장'}
            </button>
            <button
              className="primary-btn"
              disabled={saving || grading || gradingBusy || !answer.trim()}
              onClick={grade}
            >
              {grading || gradingBusy ? '채점 중...' : '채점 요청'}
            </button>
          </div>
        ) : (
          <div className="answer-actions">
            <span className="save-status" />
            <button className="primary-btn" onClick={startNewAnswer}>
              새로 풀기
            </button>
            <button className="ghost-btn" onClick={editAnswer}>
              수정하기
            </button>
          </div>
        )}
      </div>
    </section>
  );
  const detail = (
    <section className="problem-box">
      <div className="problem-header">
        <h2 className="problem-title">문제</h2>
        <div className="problem-header-actions">
          <button className="ghost-btn" onClick={() => setShowRubric(true)}>
            채점 기준 보기
          </button>
        </div>
      </div>
      <div id="problemBody">
        <div className="problem-text">{problem.content}</div>
      </div>
    </section>
  );
  const problemView = (
    <section className={`problem-box answer-view-module ${showProblem ? 'expanded' : 'collapsed'}`}>
      <div className="problem-header">
        <button
          type="button"
          className="module-toggle"
          onClick={() => setShowProblem((visible) => !visible)}
          aria-expanded={showProblem}
          aria-controls="problemBody"
        >
          <span className={`module-chevron ${showProblem ? 'expanded' : ''}`} aria-hidden="true" />
          <span className="problem-title">문제 보기</span>
        </button>
        <div className="problem-header-actions">
          <button className="ghost-btn" onClick={() => setShowRubric(true)}>
            채점 기준 보기
          </button>
        </div>
      </div>
      <div
        id="problemBody"
        className={`module-body ${showProblem ? 'is-open' : ''}`}
        aria-hidden={!showProblem}
      >
        <div className="problem-text">{problem.content}</div>
      </div>
    </section>
  );
  return (
    <>
      <header className="work-header">
        <Link className="back-link" to={historyLayout ? `/history/${session?.id}` : '/problems'}>
          {historyLayout ? '← 답안 목록' : '← 문제 선택'}
        </Link>
        <h1 className="work-title">{problem.title}</h1>
        <p className="page-sub">
          {[
            problem.source,
            historyLayout && answerName,
            historyLayout && formatWrittenAt(answerOverride?.createdAt),
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </header>
      <div className="work-columns">
        <section className="column-slot">
          {keepHistoryLayout ? (
            <div className="answer-view-modules">
              {problemView}
              {editor}
            </div>
          ) : (
            detail
          )}
        </section>
        <section className="column-slot">
          {keepHistoryLayout || result || readOnly ? (
            <ResultPanel
              result={result}
              previousResult={previousResult}
              selectedCorrectionIndex={selectedCorrectionIndex}
              proofFocusId={proofFocusId}
              onSelectCorrection={setSelectedCorrectionIndex}
            />
          ) : (
            editor
          )}
        </section>
      </div>
      {showRubric && (
        <RubricModal rubric={problem.rubric} onClose={() => setShowRubric(false)} readOnly />
      )}
    </>
  );
}
