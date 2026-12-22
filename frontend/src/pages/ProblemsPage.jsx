import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import CustomProblemForm from '../components/CustomProblemForm';
import ProblemPicker from '../components/ProblemPicker';
import { latestDraft } from '../utils/drafts';
import { formatCreatedAt } from '../utils/formatters';

// 가장 최근에 쓰다 만(채점 전) 답안이 있는 세션을 찾는다.
function findDraftSession(sessions) {
  return sessions
    .filter((session) => session.answer?.trim() && !session.answerSubmitted)
    .sort(
      (left, right) =>
        new Date(right.answerCreatedAt ?? right.createdAt) -
        new Date(left.answerCreatedAt ?? left.createdAt),
    )[0];
}

// 문제별 최고 점수 (같은 문제로 여러 세션이 있으면 모두 본다)
function bestScoresByProblem(sessions) {
  const best = new Map();
  sessions.forEach((session) => {
    session.results.forEach((result) => {
      const current = best.get(session.problem.id);
      if (!current || result.score / result.totalMax > current.score / current.totalMax) {
        best.set(session.problem.id, { score: result.score, totalMax: result.totalMax });
      }
    });
  });
  return best;
}

export default function ProblemsPage({
  user,
  problems,
  sessions = [],
  onRefresh,
  onSelect,
  onGenerate,
  onCreate,
  onDeleteProblem,
  onRecommend,
}) {
  const [tab, setTab] = useState('pick');
  const navigate = useNavigate();
  const draft = useMemo(() => {
    // 저장하지 않고 나온 글이 있으면 그것부터, 없으면 임시 저장한 답안을 이어 쓰게 한다.
    const unsaved = latestDraft(user?.identifier);
    if (unsaved) {
      return {
        label: '저장하지 않은 답안',
        title: unsaved.title,
        length: unsaved.answer.trim().length,
        time: unsaved.savedAt,
        to: unsaved.path,
        state: unsaved.state,
      };
    }
    const saved = findDraftSession(sessions);
    return (
      saved && {
        label: '작성 중인 답안',
        title: saved.problem.title,
        length: saved.answer.trim().length,
        time: saved.answerCreatedAt,
        to: `/sessions/${saved.id}`,
      }
    );
  }, [sessions, user?.identifier]);
  const bestScores = useMemo(() => bestScoresByProblem(sessions), [sessions]);
  const selectProblem = async (problem) => {
    const session = await onSelect(problem);
    navigate(`/sessions/${session.id}`, { state: { startNew: true } });
  };
  const createProblem = async (form) => {
    const session = await onCreate(form);
    navigate(`/sessions/${session.id}`);
  };
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 className="page-title">어떤 문제로 연습할까요?</h1>
          <p className="page-sub">문제를 고르면 바로 답안 작성 화면으로 이동해요.</p>
        </div>
      </header>

      {draft && (
        <button
          type="button"
          className="resume-banner"
          onClick={() => navigate(draft.to, { state: draft.state })}
        >
          <span className="resume-banner-copy">
            <span className="resume-banner-eyebrow">{draft.label}</span>
            <span className="resume-banner-title">
              {draft.title} · {draft.length}자
              {draft.time ? ` · ${formatCreatedAt(draft.time)}` : ''}
            </span>
          </span>
          <span className="resume-banner-action">이어 쓰기</span>
        </button>
      )}

      <div className="segmented" role="tablist" aria-label="문제 고르는 방법">
        {[
          ['pick', '등록된 문제'],
          ['custom', '문제 직접 입력'],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`segmented-item ${tab === id ? 'active' : ''}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'pick' ? (
        <ProblemPicker
          problems={problems}
          bestScores={bestScores}
          onSelect={selectProblem}
          onRefresh={onRefresh}
          onDelete={onDeleteProblem}
        />
      ) : (
        <CustomProblemForm
          myProblems={problems.filter((problem) => problem.raw.created_by_user)}
          onGenerate={onGenerate}
          onCreate={createProblem}
          onSelectExisting={selectProblem}
          onDeleteProblem={onDeleteProblem}
          onRecommend={onRecommend}
        />
      )}
    </div>
  );
}
