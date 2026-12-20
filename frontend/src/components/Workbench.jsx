import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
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
  const [showRubric, setShowRubric] = useState(false);
  const [showProblem, setShowProblem] = useState(false);
  const [showAnswer, setShowAnswer] = useState(true);
  const [saved, setSaved] = useState('');
  const [grading, setGrading] = useState(false);
  const [mode, setMode] = useState(() => initialMode(session, readOnly, forceEdit, startNew));
  const [selectedCorrectionIndex, setSelectedCorrectionIndex] = useState(null);
  const [proofFocusId, setProofFocusId] = useState(0);
  const startedNewRoundRef = useRef(false);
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
  useEffect(() => {
    if (startNew && !startedNewRoundRef.current) {
      startedNewRoundRef.current = true;
      setAnswer('');
      setName('');
      setSaved('');
      setMode('new');
      setShowProblem(false);
      setShowAnswer(true);
      setSelectedCorrectionIndex(null);
      return;
    }
    if (!startNew) startedNewRoundRef.current = false;
    setAnswer(startNew ? '' : answerValue);
    setName(startNew || forceEdit ? '' : answerName);
    setSaved('');
    setMode(initialMode(session, readOnly, forceEdit, startNew));
    setShowProblem(false);
    setShowAnswer(true);
    setSelectedCorrectionIndex(null);
  }, [session?.id, answerOverride?.id, readOnly, forceEdit, startNew]);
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
    setAnswer('');
    setName('');
    setSaved('');
    setShowProblem(false);
    setShowAnswer(true);
    setMode('new');
  };
  const editAnswer = () => {
    if (onEditAnswer) {
      onEditAnswer();
      return;
    }
    setName('');
    setSaved('');
    setMode('edit');
  };
  const save = async () => {
    try {
      const savedSession = await onSave(answer, { createNew: savesAsNewRound, name });
      onSaveComplete?.(savedSession);
      setMode('edit');
      setSaved('임시 저장되었습니다.');
      setTimeout(() => setSaved(''), 2200);
    } catch (err) {
      setSaved(err.message || '임시 저장에 실패했습니다.');
    }
  };
  const grade = async () => {
    setGrading(true);
    try {
      const savedSession = await onSave(answer, { createNew: savesAsNewRound, name });
      // 저장은 끝났으니, 채점이 실패해 다시 눌러도 새 회차를 또 만들지 않고 같은 답안을 쓴다.
      setMode('edit');
      await onGrade(savedSession);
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
          />
        )}
        <div className="word-counter">{answer.trim().length}자</div>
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
              spellCheck="false"
            />
          )}
        </div>
        {editable ? (
          <div className="answer-actions">
            <span className="save-status">{saved}</span>
            <button className="ghost-btn" onClick={save}>
              임시 저장
            </button>
            <button className="primary-btn" disabled={grading || !answer.trim()} onClick={grade}>
              {grading ? '채점 중...' : '채점 요청'}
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
        <div className="problem-title">{problem.title}</div>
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
          <span className="problem-title">문제 보기 · {problem.title}</span>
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
