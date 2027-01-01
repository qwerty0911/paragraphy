import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../api/client';
import EmptyState from '../components/EmptyState';
import ListSkeleton from '../components/ListSkeleton';
import { scoreLevel } from '../utils/score';
import { skillLabel, weakestSkill } from '../utils/skills';

export default function WeeklyReportDetailPage({ user, onRefreshProblems, onGenerateProblem }) {
  const { reportId } = useParams();
  const navigate = useNavigate();
  const [report, setReport] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [problemError, setProblemError] = useState('');
  const [recipientEmail, setRecipientEmail] = useState('');
  const [mailStatus, setMailStatus] = useState('');
  const [sendingEmail, setSendingEmail] = useState(false);
  const [generatingProblem, setGeneratingProblem] = useState(false);

  const loadReport = useCallback(() => {
    setLoadError('');
    api
      .getSkillReport(reportId)
      .then(setReport)
      .catch((err) => setLoadError(err.message));
  }, [reportId]);

  useEffect(() => {
    if (!user) return;
    loadReport();
    // 등록해 둔 이메일이 있으면 채워 둔다. 없거나 실패하면 직접 입력하면 된다.
    api
      .getMyProfile()
      .then((profile) => setRecipientEmail((current) => current || (profile.email ?? '')))
      .catch(() => {});
  }, [user, loadReport]);

  if (loadError)
    return (
      <EmptyState
        title="주간 리포트를 불러오지 못했어요"
        description={loadError}
        actionLabel="다시 시도"
        onAction={loadReport}
      />
    );
  if (!report) return <ListSkeleton />;

  const weakest = weakestSkill(report.skill_scores);
  const start = new Date(report.period_start);
  const end = new Date(report.period_end);
  const sendEmail = async (event) => {
    event.preventDefault();
    setMailStatus('');
    setSendingEmail(true);
    try {
      await api.sendSkillReportEmail(report.id, recipientEmail);
      setMailStatus('메일 발송을 요청했습니다. 잠시 후 받은메일함을 확인해 주세요.');
    } catch (err) {
      setMailStatus(err.message || '메일 발송 요청에 실패했습니다.');
    } finally {
      setSendingEmail(false);
    }
  };
  const generateProblem = async () => {
    setProblemError('');
    setGeneratingProblem(true);
    try {
      await onGenerateProblem(report.id);
      await onRefreshProblems();
      navigate('/problems');
    } catch (err) {
      setProblemError(err.message || '맞춤 문제 생성에 실패했습니다.');
    } finally {
      setGeneratingProblem(false);
    }
  };
  return (
    <section className="weekly-report-page weekly-report-detail">
      <button type="button" className="back-link" onClick={() => navigate('/weekly-reports')}>
        ← 주간 분석 목록
      </button>
      <header className="weekly-report-header">
        <div>
          <p className="page-eyebrow">
            {start.getFullYear()}년 {start.getMonth() + 1}월 {Math.ceil(start.getDate() / 7)}주차
          </p>
          <h1>주간 학습 리포트</h1>
          <p>
            {start.toLocaleDateString('ko-KR')} ~ {end.toLocaleDateString('ko-KR')} ·{' '}
            {report.review_count}문제 풀이
          </p>
        </div>
        <form className="weekly-email-form" onSubmit={sendEmail}>
          <label htmlFor="weekly-report-email">리포트 메일 받기</label>
          <div>
            <input
              id="weekly-report-email"
              type="email"
              value={recipientEmail}
              onChange={(event) => setRecipientEmail(event.target.value)}
              placeholder="you@example.com"
              required
            />
            <button className="ghost-btn" type="submit" disabled={sendingEmail}>
              {sendingEmail ? '전송 요청 중...' : '메일로 보내기'}
            </button>
          </div>
          {mailStatus && <p role="status">{mailStatus}</p>}
        </form>
      </header>
      <div className="weekly-overview">
        <section className="weekly-skill-bars" aria-label="역량별 점수">
          <h2>역량별 점수</h2>
          <ul>
            {report.skill_scores.map((score) => {
              const level = scoreLevel(score.score, 5);
              const weak = weakest && score.key === weakest.key;
              return (
                <li key={score.key} className={weak ? 'weak' : ''}>
                  <div className="criteria-row">
                    <span>
                      {skillLabel(score.key)}
                      {weak && <span className="weak-flag">보완 필요</span>}
                    </span>
                    <strong className={`level-${level}`}>{score.score} / 5</strong>
                  </div>
                  <div className={`bar level-${level}`} aria-hidden="true">
                    <span style={{ width: `${(score.score / 5) * 100}%` }} />
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
        <section className="weekly-problem-cta">
          <span className="weekly-cta-eyebrow">이번 주 가장 약한 역량</span>
          <strong className="weekly-cta-title">
            {weakest ? skillLabel(weakest.key) : '취약 영역'}
          </strong>
          <p>{weakest?.improvement || '가장 낮은 역량을 집중적으로 연습할 새 문제를 만들어요.'}</p>
          {problemError && (
            <p className="weekly-cta-error" role="alert">
              {problemError}
            </p>
          )}
          <button type="button" onClick={generateProblem} disabled={generatingProblem}>
            {generatingProblem ? '문제 만드는 중...' : '이 역량 연습 문제 만들기'}
          </button>
        </section>
      </div>
      <div className="skill-score-grid">
        {report.skill_scores.map((score) => (
          <article className="skill-score-card" key={score.key}>
            <div className="skill-score-card-head">
              <span>{skillLabel(score.key)}</span>
              <strong>
                {score.score}
                <small>/5</small>
              </strong>
            </div>
            <p>{score.rationale}</p>
            <div>
              <b>개선 방향</b>
              {score.improvement}
            </div>
          </article>
        ))}
      </div>
      <section className="weekly-summary-card">
        <h2>종합 코멘트</h2>
        <p>{report.overall_skill_comment}</p>
        <h2>다음 학습 목표</h2>
        <p>{report.next_learning_goal}</p>
        <h2>이번 주 실천하기</h2>
        <ul>
          {report.recommended_actions.map((action) => (
            <li key={action}>{action}</li>
          ))}
        </ul>
      </section>
    </section>
  );
}
