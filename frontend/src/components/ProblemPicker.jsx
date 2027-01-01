import { useState } from 'react';
import { useConfirm } from './ConfirmDialog';

const NATIONAL_KOREAN_LANGUAGE_INSTITUTE = '국립국어원';

function compareKoreanText(left, right) {
  return left.localeCompare(right, 'ko-KR');
}

function compareProblemTitle(left, right) {
  return compareKoreanText(left.title, right.title);
}

function compareOfficialProblems(left, right) {
  const leftIsNational = left.raw.university === NATIONAL_KOREAN_LANGUAGE_INSTITUTE;
  const rightIsNational = right.raw.university === NATIONAL_KOREAN_LANGUAGE_INSTITUTE;
  if (leftIsNational !== rightIsNational) return leftIsNational ? 1 : -1;

  const leftSchool = left.raw.university?.trim() ?? '';
  const rightSchool = right.raw.university?.trim() ?? '';
  const leftHasSchool = Boolean(leftSchool);
  const rightHasSchool = Boolean(rightSchool);
  if (leftHasSchool !== rightHasSchool) return leftHasSchool ? -1 : 1;

  const schoolComparison = compareKoreanText(leftSchool, rightSchool);
  if (schoolComparison !== 0) return schoolComparison;

  const leftYear = Number(left.raw.year);
  const rightYear = Number(right.raw.year);
  const leftHasYear = Number.isFinite(leftYear);
  const rightHasYear = Number.isFinite(rightYear);
  if (leftHasYear !== rightHasYear) return leftHasYear ? -1 : 1;
  if (leftHasYear && leftYear !== rightYear) return leftYear - rightYear;
  return compareProblemTitle(left, right);
}

const ALL = '전체';
const SCHOOL_TONES = ['navy', 'green', 'orange', 'purple'];

function schoolOf(problem) {
  return problem.raw.created_by_user ? '내 문제' : problem.meta.school || '기타';
}

export default function ProblemPicker({
  problems,
  selectedId,
  bestScores = new Map(),
  onSelect,
  onRefresh,
  onDelete,
}) {
  const confirm = useConfirm();
  const [deletingId, setDeletingId] = useState(null);
  const [filter, setFilter] = useState(ALL);
  const [query, setQuery] = useState('');
  const personalizedProblems = problems.filter((problem) => problem.raw.source_report_id);
  const regularProblems = problems.filter((problem) => !problem.raw.source_report_id);
  const userProblems = regularProblems
    .filter((problem) => problem.raw.created_by_user)
    .sort(compareProblemTitle);
  const officialProblems = regularProblems
    .filter((problem) => !problem.raw.created_by_user)
    .sort(compareOfficialProblems);
  const sortedRegularProblems = [...userProblems, ...officialProblems];
  const schools = [...new Set(sortedRegularProblems.map(schoolOf))];
  const toneOf = (school) =>
    school === '내 문제' ? 'gray' : SCHOOL_TONES[schools.indexOf(school) % SCHOOL_TONES.length];
  const keyword = query.trim().toLowerCase();
  const visibleProblems = sortedRegularProblems.filter(
    (problem) =>
      (filter === ALL || schoolOf(problem) === filter) &&
      (!keyword || `${problem.title} ${problem.meta.school}`.toLowerCase().includes(keyword)),
  );

  const removeProblem = async (event, problem) => {
    event.stopPropagation();
    if (
      !(await confirm({
        title: '이 문제를 삭제할까요?',
        description: `‘${problem.title}’로 쓴 답안과 채점 결과도 함께 삭제되고, 되돌릴 수 없어요.`,
        confirmLabel: '문제 삭제',
      }))
    )
      return;
    setDeletingId(problem.id);
    try {
      await onDelete(problem.id);
    } finally {
      setDeletingId(null);
    }
  };

  const renderCard = (problem, { personalized = false } = {}) => {
    const school = personalized ? 'AI 맞춤' : schoolOf(problem);
    const best = bestScores.get(problem.id);
    const deletable = onDelete && (problem.raw.created_by_user || personalized);
    return (
      <article
        key={problem.id}
        className={`problem-tile ${selectedId === problem.id ? 'selected' : ''} ${personalized ? 'personalized' : ''} ${deletable ? 'deletable' : ''}`}
      >
        <button type="button" className="problem-tile-main" onClick={() => onSelect(problem)}>
          <span className="problem-tile-top">
            <span className={`tag tone-${personalized ? 'navy' : toneOf(school)}`}>{school}</span>
            {problem.meta.year && <span className="problem-tile-year">{problem.meta.year}</span>}
          </span>
          <span className="problem-tile-title">{problem.title}</span>
          {personalized && (
            <span className="problem-tile-desc">
              최근 분석 리포트에서 약했던 부분을 보완하도록 만든 문제예요.
            </span>
          )}
          <span className="problem-tile-foot">
            <span>
              {problem.rubric?.length
                ? `채점 항목 ${problem.rubric.length}개`
                : problem.meta.exam_type}
            </span>
            <span className={best ? 'problem-tile-best' : ''}>
              {best ? `최고 ${best.score} / ${best.totalMax}` : '아직 안 풀었어요'}
            </span>
          </span>
        </button>
        {deletable && (
          <button
            type="button"
            className="problem-tile-delete"
            disabled={deletingId === problem.id}
            onClick={(event) => removeProblem(event, problem)}
            aria-label={`${problem.title} 삭제`}
          >
            {deletingId === problem.id ? '삭제 중...' : '삭제'}
          </button>
        )}
      </article>
    );
  };

  return (
    <div className="picker">
      {personalizedProblems.length > 0 && (
        <section className="picker-section">
          <h2 className="section-title">AI 맞춤 문제</h2>
          <div className="problem-grid">
            {personalizedProblems.map((problem) => renderCard(problem, { personalized: true }))}
          </div>
        </section>
      )}
      <div className="picker-toolbar">
        <div className="chip-row" role="group" aria-label="출처로 거르기">
          {[ALL, ...schools].map((school) => (
            <button
              key={school}
              type="button"
              className={`chip ${filter === school ? 'active' : ''}`}
              aria-pressed={filter === school}
              onClick={() => setFilter(school)}
            >
              {school}
            </button>
          ))}
        </div>
        <div className="picker-toolbar-right">
          <label className="search-field">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="M20 20l-4-4" />
            </svg>
            <span className="sr-only">문제 검색</span>
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="주제로 찾기 (예: 로봇세)"
            />
          </label>
          <button type="button" className="ghost-btn" onClick={onRefresh}>
            새로고침
          </button>
        </div>
      </div>
      {visibleProblems.length ? (
        <div className="problem-grid">{visibleProblems.map((problem) => renderCard(problem))}</div>
      ) : (
        <div className="picker-empty">
          {problems.length
            ? '조건에 맞는 문제가 없어요. 검색어나 필터를 바꿔 보세요.'
            : '등록된 문제가 아직 없어요.'}
        </div>
      )}
    </div>
  );
}
