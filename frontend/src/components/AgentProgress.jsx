import { useEffect, useState } from 'react';
import { isGrammarFailed } from '../api/client';
import './AgentProgress.css';

const EXPECTED_SECONDS = 30;

function formatElapsed(seconds) {
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;
  return `${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`;
}

// 채점 작업 이벤트를 진행 상태로 모은다. 서버 이벤트 순서:
// queued(대기열) → started(워커가 꺼냄) → [input_checked ∥ (grammar, grammar_done) ∥ grading n/N … → grading_done]
// → output_checked. 대괄호 안은 동시에 돌아서 순서가 정해져 있지 않다.
export function applyGradingEvent(state = {}, event) {
  switch (event.stage) {
    case 'queued':
      return { ...state, queued: true };
    case 'started':
      return { ...state, queued: false };
    case 'cache_hit':
      // 같은 답안의 이전 채점 결과를 그대로 쓴다(LLM 호출 없음).
      return {
        ...state,
        queued: false,
        cached: true,
        inputChecked: true,
        grammarDone: true,
        gradingDone: true,
        outputChecked: true,
      };
    case 'input_checked':
      return { ...state, queued: false, inputChecked: true };
    case 'grammar':
      if (isGrammarFailed(event.grammar)) return { ...state, grammarFailed: true };
      return { ...state, grammarFixes: event.grammar?.revised_blocks?.length ?? 0 };
    case 'grammar_done':
      return { ...state, grammarDone: true };
    case 'grading':
      return { ...state, replicasDone: event.done, replicasTotal: event.total };
    case 'grading_done':
      return { ...state, gradingDone: true };
    case 'output_checked':
      return { ...state, outputChecked: true };
    default:
      return state;
  }
}

function gradingSteps(grading) {
  const replicas = grading.replicasTotal
    ? ` ${grading.replicasDone ?? 0}/${grading.replicasTotal}`
    : '';
  const steps = [
    { key: 'input', label: '입력 검사', done: grading.inputChecked },
    {
      key: 'grammar',
      label: grading.grammarFailed
        ? '맞춤법 검사 못 함'
        : grading.grammarDone && grading.grammarFixes !== undefined
          ? `맞춤법 ${grading.grammarFixes}곳`
          : '맞춤법 검사',
      done: grading.grammarDone,
    },
    { key: 'grading', label: `채점${replicas}`, done: grading.gradingDone },
    { key: 'review', label: '결과 검토', done: grading.outputChecked },
  ];
  // 입력 검사·맞춤법·채점은 동시에 돌고, 결과 검토는 채점이 끝난 뒤에 돈다.
  const active = (step) =>
    !step.done && !grading.queued && (step.key !== 'review' || grading.gradingDone);
  return steps.map((step) => ({ ...step, active: active(step) }));
}

function gradingFraction(grading) {
  let value = grading.queued ? 0.02 : 0.05;
  if (grading.inputChecked) value += 0.1;
  if (grading.replicasTotal) value += 0.6 * ((grading.replicasDone ?? 0) / grading.replicasTotal);
  if (grading.grammarDone) value += 0.05;
  if (grading.gradingDone) value = Math.max(value, 0.85);
  if (grading.outputChecked) value = 0.97;
  return value;
}

export default function AgentProgress({ task }) {
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  useEffect(() => {
    if (!task) return undefined;
    const updateElapsed = () => {
      setElapsedSeconds(Math.max(0, Math.floor((Date.now() - task.startedAt) / 1000)));
    };
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 1000);
    return () => window.clearInterval(timer);
  }, [task?.id, task?.startedAt]);

  if (!task) return null;

  const grading = task.grading;
  const isSlow = !grading && elapsedSeconds >= EXPECTED_SECONDS;
  const progress = grading
    ? gradingFraction(grading) * 100
    : isSlow
      ? 100
      : Math.max(4, (elapsedSeconds / EXPECTED_SECONDS) * 100);

  return (
    <div className={`agent-progress ${isSlow ? 'is-slow' : ''}`} role="status" aria-live="polite">
      <div className="agent-progress-content">
        <span className="agent-progress-spinner" aria-hidden="true" />
        <div className="agent-progress-copy">
          <strong>
            {isSlow
              ? `${task.label}이 생각보다 오래 걸리고 있어요`
              : grading?.queued
                ? `${task.label} 대기 중... 앞선 채점이 끝나면 바로 시작해요`
                : `${task.label} 중...`}
          </strong>
          <span>
            {grading ? '' : '예상 시간 약 30초 · '}경과 {formatElapsed(elapsedSeconds)}
          </span>
        </div>
        {grading ? (
          <ol className="agent-progress-steps" aria-label="채점 단계">
            {gradingSteps(grading).map((step) => (
              <li
                key={step.key}
                className={step.done ? 'is-done' : step.active ? 'is-active' : ''}
                aria-current={step.active ? 'step' : undefined}
              >
                <span className="agent-progress-step-dot" aria-hidden="true" />
                {step.label}
              </li>
            ))}
          </ol>
        ) : null}
      </div>
      <div className="agent-progress-track" aria-hidden="true">
        <div className="agent-progress-bar" style={{ width: `${progress}%` }} />
      </div>
    </div>
  );
}
