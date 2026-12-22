import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import EmptyState from '../components/EmptyState';
import ListSkeleton from '../components/ListSkeleton';
import { averageSkillScore, skillLabel, weakestSkill } from '../utils/skills';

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
  const [loadError, setLoadError] = useState('');
  const [emailStatus, setEmailStatus] = useState('');
  const [savingEmail, setSavingEmail] = useState(false);
  const [generating, setGenerating] = useState(false);

  const loadReports = useCallback(() => {
    setLoadError('');
    api
      .getSkillReports()
      .then(setReports)
      .catch((err) => setLoadError(err.message));
  }, []);

  useEffect(() => {
    if (!user) return;
    loadReports();
    api
      .getMyProfile()
      .then((profile) => setEmail(profile.email ?? ''))
      .catch((err) => setError(err.message));
  }, [user, loadReports]);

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

  if (loadError)
    return (
      <EmptyState
        title="주간 분석을 불러오지 못했어요"
        description={loadError}
        actionLabel="다시 시도"
        onAction={loadReports}
      />
    );
  if (!reports) return <ListSkeleton />;

  return (
    <section className="weekly-report-page">
      <div className="weekly-report-header">
        <div>
          <h1>주간 분석</h1>
          <p>최근 7일 동안의 채점 결과를 분석합니다.</p>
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
          <button className="ghost-btn" type="submit" disabled={savingEmail}>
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
        <EmptyState
          title="아직 만든 주간 분석이 없어요"
          description="최근 7일 안에 채점한 답안이 있으면 첫 리포트를 만들 수 있어요."
          actionLabel={generating ? '분석 중...' : '이번 주 리포트 만들기'}
          onAction={createReport}
          disabled={generating}
        />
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
              {report.skill_scores.length > 0 && (
                <div className="weekly-report-card-score">
                  <span>
                    역량 평균 <b>{averageSkillScore(report.skill_scores).toFixed(1)}</b> / 5
                  </span>
                  <span>보완할 역량: {skillLabel(weakestSkill(report.skill_scores).key)}</span>
                </div>
              )}
              <p>{report.overall_skill_comment}</p>
              <strong>리포트 보기 →</strong>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
