import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';

function formatPeriod(report) {
  const start = new Date(report.period_start);
  const end = new Date(report.period_end);
  return `${start.getMonth() + 1}.${start.getDate()} ~ ${end.getMonth() + 1}.${end.getDate()}`;
}

export default function WeeklyReportsPage({ user, onCreateReport }) {
  const navigate = useNavigate();
  const [reports, setReports] = useState(null);
  const [email, setEmail] = useState('');
  const [error, setError] = useState('');
  const [emailStatus, setEmailStatus] = useState('');
  const [savingEmail, setSavingEmail] = useState(false);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    if (!user) return;
    api
      .getSkillReports()
      .then(setReports)
      .catch((err) => setError(err.message));
    api
      .getMyProfile()
      .then((profile) => setEmail(profile.email ?? ''))
      .catch((err) => setError(err.message));
  }, [user]);

  const saveEmail = async (event) => {
    event.preventDefault();
    setEmailStatus('');
    setSavingEmail(true);
    try {
      const profile = await api.updateMyProfile({ email });
      setEmail(profile.email ?? '');
      setEmailStatus(
        profile.email
          ? '이메일을 저장했습니다. 매주 월요일 정오에 리포트를 보내드려요.'
          : '이메일을 삭제했습니다. 자동 메일을 받으려면 이메일을 등록해주세요.',
      );
    } catch (err) {
      setEmailStatus(err.message || '이메일 저장에 실패했습니다.');
    } finally {
      setSavingEmail(false);
    }
  };

  const createReport = async () => {
    setError('');
    setGenerating(true);
    try {
      const report = await onCreateReport();
      navigate(`/weekly-reports/${report.id}`);
    } catch (err) {
      setError(err.message || '주간 리포트 생성에 실패했습니다.');
    } finally {
      setGenerating(false);
    }
  };

  if (!reports) return <div className="panel-empty">주간 리포트를 불러오는 중입니다.</div>;

  return (
    <section className="weekly-report-page">
      <div className="weekly-report-header">
        <div>
          <p className="page-eyebrow">WEEKLY INSIGHT</p>
          <h1>주간 분석</h1>
          <p>지난 월요일 정오부터 이번 월요일 정오까지의 채점 결과를 분석합니다.</p>
        </div>
        {reports.length > 0 && (
          <button
            className="primary-btn"
            type="button"
            onClick={createReport}
            disabled={generating}
          >
            {generating ? '분석 중...' : '이번 주 리포트 만들기'}
          </button>
        )}
      </div>
      {error && (
        <div className="weekly-report-error" role="alert">
          {error}
        </div>
      )}
      <form className="weekly-email-settings" onSubmit={saveEmail}>
        <div>
          <strong>주간 리포트 이메일</strong>
          <p>이메일을 등록하면 매주 월요일 정오에 주간 리포트를 보내드려요.</p>
        </div>
        <div className="weekly-email-settings-controls">
          <input
            id="weekly-report-settings-email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            aria-label="주간 리포트 수신 이메일"
          />
          <button className="primary-btn" type="submit" disabled={savingEmail}>
            {savingEmail ? '저장 중...' : '이메일 저장'}
          </button>
        </div>
        {emailStatus && (
          <p className="weekly-email-settings-status" role="status">
            {emailStatus}
          </p>
        )}
      </form>
      {!reports.length ? (
        <div className="panel-empty weekly-report-empty">
          <p>아직 생성된 주간 분석이 없습니다.</p>
          <span>완료된 주간에 채점 결과가 있다면 첫 리포트를 만들어 보세요.</span>
          <button
            className="primary-btn"
            type="button"
            onClick={createReport}
            disabled={generating}
          >
            {generating ? '분석 중...' : '이번 주 리포트 만들기'}
          </button>
        </div>
      ) : (
        <div className="weekly-report-list">
          {reports.map((report) => (
            <button
              key={report.id}
              type="button"
              className="weekly-report-card"
              onClick={() => navigate(`/weekly-reports/${report.id}`)}
            >
              <div className="weekly-report-card-top">
                <span>{formatPeriod(report)}</span>
                <span>{report.review_count}문제 풀이</span>
              </div>
              <div className="weekly-report-score-preview">
                {report.skill_scores.map((score) => (
                  <span key={score.key}>{score.score}</span>
                ))}
              </div>
              <p>{report.overall_skill_comment}</p>
              <strong>리포트 보기 →</strong>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
