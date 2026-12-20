import { useCallback, useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api/client';
import './AdminPage.css';

const PERIODS = [7, 14, 30];
const QUEUE_REFRESH_MS = 15_000;
// 검증한 2색(밝은 쪽은 3:1 미만이라 범례 + 표 보기로 보완). 실패는 상태색(주황).
const COLOR_DARK = '#2a4a9c';
const COLOR_LIGHT = '#7d97dc';
const COLOR_FAIL = '#c2410c';
const GRID = '#e3e6ef';
const AXIS_TICK = { fill: '#5a6378', fontSize: 12 };

// 범례 글자는 계열색이 아니라 본문 색으로(색 옆의 표식이 계열을 나타낸다).
const legendText = (value) => <span style={{ color: '#3d4660' }}>{value}</span>;

const numberFormat = new Intl.NumberFormat('ko-KR');

function formatUsd(value) {
  if (value == null) return '–';
  if (value === 0) return '$0';
  return value < 1 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

function formatTokens(value) {
  if (value == null) return '–';
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return numberFormat.format(value);
}

function formatSeconds(ms) {
  return ms == null ? '–' : `${(ms / 1000).toFixed(1)}초`;
}

function formatPercent(rate) {
  return rate == null ? '–' : `${(rate * 100).toFixed(1)}%`;
}

function formatDay(day) {
  const [, month, date] = day.split('-');
  return `${Number(month)}.${Number(date)}`;
}

function formatDateTime(value) {
  if (!value) return '–';
  const d = new Date(value);
  return `${d.getMonth() + 1}.${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(
    d.getMinutes(),
  ).padStart(2, '0')}`;
}

function StatTile({ label, value, sub, tone }) {
  return (
    <div className={`admin-stat ${tone ? `admin-stat-${tone}` : ''}`}>
      <div className="admin-stat-label">{label}</div>
      <div className="admin-stat-value">{value}</div>
      {sub && <div className="admin-stat-sub">{sub}</div>}
    </div>
  );
}

function ChartTooltip({ active, payload, label, format }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="admin-tooltip">
      <div className="admin-tooltip-title">{formatDay(label)}</div>
      {payload.map((item) => (
        <div key={item.dataKey} className="admin-tooltip-row">
          <i aria-hidden="true" style={{ backgroundColor: item.color }} />
          <span>{item.name}</span>
          <strong>{format(item.value)}</strong>
        </div>
      ))}
    </div>
  );
}

function ChartCard({ title, desc, children }) {
  return (
    <section className="admin-card">
      <h2 className="admin-card-title">{title}</h2>
      {desc && <p className="admin-card-desc">{desc}</p>}
      <div className="admin-chart">
        <ResponsiveContainer width="100%" height="100%">
          {children}
        </ResponsiveContainer>
      </div>
    </section>
  );
}

const axisProps = {
  x: {
    dataKey: 'day',
    tickFormatter: formatDay,
    tick: AXIS_TICK,
    tickLine: false,
    axisLine: { stroke: GRID },
    minTickGap: 16,
  },
  y: { tick: AXIS_TICK, tickLine: false, axisLine: false, width: 56 },
};

function QueueCard({ queue, error }) {
  if (error) {
    return (
      <section className="admin-card">
        <h2 className="admin-card-title">채점 큐</h2>
        <p className="admin-error" role="alert">
          {error}
        </p>
      </section>
    );
  }
  if (!queue) {
    return (
      <section className="admin-card">
        <h2 className="admin-card-title">채점 큐</h2>
        <p className="panel-empty">불러오는 중…</p>
      </section>
    );
  }
  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <h2 className="admin-card-title">채점 큐</h2>
        <span className="admin-pill">
          {queue.backend === 'redis' ? 'Redis Streams' : '메모리 큐'}
        </span>
      </div>
      <p className="admin-card-desc">15초마다 새로 고칩니다.</p>
      <div className="admin-queue-grid">
        <StatTile label="대기" value={queue.waiting ?? '–'} sub="아직 워커가 안 가져감" />
        <StatTile label="처리 중" value={queue.in_flight} sub="가져갔고 완료 전" />
        <StatTile
          label="Dead letter"
          value={queue.dead}
          sub="최대 시도 초과"
          tone={queue.dead > 0 ? 'warn' : undefined}
        />
        <StatTile
          label="워커"
          value={queue.backend === 'redis' ? queue.consumers.length : 'API 내장'}
          sub={queue.backend === 'redis' ? '컨슈머 그룹 graders' : 'REDIS_URL 없음'}
        />
      </div>
      {queue.consumers.length > 0 && (
        <ul className="admin-list">
          {queue.consumers.map((c) => (
            <li key={c.name}>
              <span className="admin-mono">{c.name}</span>
              <span>
                처리 중 {c.pending} · 마지막 활동 {formatSeconds(c.idle_ms)} 전
              </span>
            </li>
          ))}
        </ul>
      )}
      {queue.recent_dead.length > 0 && (
        <>
          <h3 className="admin-subtitle">최근 dead letter</h3>
          <ul className="admin-list">
            {queue.recent_dead.map((d) => (
              <li key={d.id || d.job_id}>
                <span className="admin-mono">{d.job_id.slice(0, 10)}</span>
                <span className="admin-list-reason">{d.reason || '(사유 없음)'}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function DailyTable({ daily }) {
  return (
    <details className="admin-card admin-details">
      <summary>일별 수치 표로 보기</summary>
      <div className="admin-table-wrap">
        <table className="admin-table">
          <thead>
            <tr>
              <th scope="col">날짜</th>
              <th scope="col">가입(회원/게스트)</th>
              <th scope="col">AI 요청</th>
              <th scope="col">토큰</th>
              <th scope="col">비용</th>
              <th scope="col">채점</th>
              <th scope="col">채점 실패</th>
              <th scope="col">p50</th>
              <th scope="col">p95</th>
              <th scope="col">한도 초과</th>
            </tr>
          </thead>
          <tbody>
            {[...daily].reverse().map((d) => (
              <tr key={d.day}>
                <th scope="row">{formatDay(d.day)}</th>
                <td>
                  {d.signups_member} / {d.signups_guest}
                </td>
                <td>{numberFormat.format(d.ai_requests)}</td>
                <td>{formatTokens(d.tokens)}</td>
                <td>{formatUsd(d.cost_usd)}</td>
                <td>{d.gradings}</td>
                <td>{d.grading_errors}</td>
                <td>{formatSeconds(d.grading_p50_ms)}</td>
                <td>{formatSeconds(d.grading_p95_ms)}</td>
                <td>{d.quota_hits}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function UsersTable({ users }) {
  if (!users.length) return <p className="panel-empty">이 기간에 AI를 쓴 사용자가 없어요.</p>;
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr>
            <th scope="col">사용자</th>
            <th scope="col">요청</th>
            <th scope="col">오류</th>
            <th scope="col">토큰</th>
            <th scope="col">비용</th>
            <th scope="col">한도 초과</th>
            <th scope="col">마지막 사용</th>
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.user_id}>
              <th scope="row">
                {u.user_name}
                {u.is_guest && <span className="admin-pill admin-pill-muted">게스트</span>}
              </th>
              <td>{numberFormat.format(u.requests)}</td>
              <td>{u.errors}</td>
              <td>{formatTokens(u.tokens)}</td>
              <td>{formatUsd(u.cost_usd)}</td>
              <td className={u.quota_hits > 0 ? 'admin-warn-text' : undefined}>{u.quota_hits}</td>
              <td>{formatDateTime(u.last_active)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AdminPage({ user }) {
  const [days, setDays] = useState(14);
  const [metrics, setMetrics] = useState(null);
  const [users, setUsers] = useState([]);
  const [queue, setQueue] = useState(null);
  const [queueError, setQueueError] = useState('');
  const [error, setError] = useState('');
  const [forbidden, setForbidden] = useState(false);
  const [loading, setLoading] = useState(false);

  const loadQueue = useCallback(async () => {
    try {
      setQueue(await api.getAdminQueue());
      setQueueError('');
    } catch (err) {
      if (err.status === 403) setForbidden(true);
      else setQueueError(err.message || '큐 상태를 불러오지 못했어요.');
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [m, u] = await Promise.all([api.getAdminMetrics(days), api.getAdminUsers(days)]);
      setMetrics(m);
      setUsers(u);
    } catch (err) {
      if (err.status === 403) setForbidden(true);
      else setError(err.message || '지표를 불러오지 못했어요.');
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    if (!user || user.isGuest) return;
    load();
  }, [user, load]);

  useEffect(() => {
    if (!user || user.isGuest) return undefined;
    loadQueue();
    const timer = window.setInterval(loadQueue, QUEUE_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [user, loadQueue]);

  if (!user || user.isGuest || forbidden) {
    return (
      <section className="page">
        <div className="empty-state">
          <strong className="empty-state-title">관리자만 볼 수 있는 페이지예요</strong>
          <p className="empty-state-desc">관리자로 등록된 Google 계정으로 로그인해 주세요.</p>
        </div>
      </section>
    );
  }

  const totals = metrics?.totals;
  const daily = metrics?.daily ?? [];

  return (
    <section className="page admin-page">
      <header className="page-header">
        <div>
          <p className="page-eyebrow">ADMIN</p>
          <h1 className="page-title">운영 모니터링</h1>
          <p className="page-sub">
            AI 사용량·비용, 채점 품질, 큐 상태를 한눈에 봅니다. 날짜는 KST 기준이에요.
          </p>
        </div>
        <div className="admin-toolbar">
          <div className="segmented" role="group" aria-label="기간">
            {PERIODS.map((p) => (
              <button
                key={p}
                type="button"
                className={`segmented-item ${days === p ? 'active' : ''}`}
                aria-pressed={days === p}
                onClick={() => setDays(p)}
              >
                {p}일
              </button>
            ))}
          </div>
          <button
            type="button"
            className="ghost-btn"
            onClick={() => {
              load();
              loadQueue();
            }}
            disabled={loading}
          >
            {loading ? '불러오는 중…' : '새로 고침'}
          </button>
        </div>
      </header>

      {error && (
        <p className="admin-error" role="alert">
          {error}
        </p>
      )}

      {totals && (
        <div className="admin-stats">
          <StatTile
            label="AI 비용"
            value={formatUsd(totals.cost_usd)}
            sub={`토큰 ${formatTokens(totals.tokens)} · 요청 ${numberFormat.format(totals.ai_requests)}`}
          />
          <StatTile
            label="채점"
            value={`${numberFormat.format(totals.gradings)}건`}
            sub={`실패율 ${formatPercent(totals.grading_failure_rate)} (${totals.grading_errors}건)`}
            tone={totals.grading_failure_rate > 0.05 ? 'warn' : undefined}
          />
          <StatTile
            label="채점 지연시간"
            value={`p50 ${formatSeconds(totals.grading_p50_ms)}`}
            sub={`p95 ${formatSeconds(totals.grading_p95_ms)}`}
          />
          <StatTile
            label="신규 가입"
            value={`${totals.signups_member + totals.signups_guest}명`}
            sub={`회원 ${totals.signups_member} · 게스트 ${totals.signups_guest} (누적 회원 ${totals.users_member})`}
          />
          <StatTile
            label="한도 초과"
            value={`${totals.quota_hits}회`}
            sub="일일 한도에 막힌 요청(429)"
            tone={totals.quota_hits > 0 ? 'warn' : undefined}
          />
        </div>
      )}

      {metrics && (
        <div className="admin-grid">
          <ChartCard title="일별 AI 비용" desc="모든 AI 기능 합계 (USD)">
            <BarChart data={daily} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis {...axisProps.x} />
              <YAxis {...axisProps.y} tickFormatter={(v) => `$${v}`} />
              <Tooltip
                cursor={{ fill: 'rgba(42, 74, 156, 0.06)' }}
                content={<ChartTooltip format={formatUsd} />}
              />
              <Bar
                dataKey="cost_usd"
                name="비용"
                fill={COLOR_DARK}
                radius={[4, 4, 0, 0]}
                maxBarSize={28}
              />
            </BarChart>
          </ChartCard>

          <ChartCard title="채점 지연시간" desc="성공한 채점의 워커 처리 시간 (초)">
            <LineChart data={daily} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis {...axisProps.x} />
              <YAxis {...axisProps.y} tickFormatter={(v) => `${(v / 1000).toFixed(0)}s`} />
              <Tooltip content={<ChartTooltip format={formatSeconds} />} />
              <Legend iconType="plainline" wrapperStyle={{ fontSize: 13 }} formatter={legendText} />
              <Line
                type="monotone"
                dataKey="grading_p95_ms"
                name="p95"
                stroke={COLOR_DARK}
                strokeWidth={2}
                dot={{ r: 4, strokeWidth: 2, fill: '#fff' }}
                connectNulls
              />
              <Line
                type="monotone"
                dataKey="grading_p50_ms"
                name="p50"
                stroke={COLOR_LIGHT}
                strokeWidth={2}
                dot={{ r: 4, strokeWidth: 2, fill: '#fff' }}
                connectNulls
              />
            </LineChart>
          </ChartCard>

          <ChartCard title="일별 채점 수" desc="끝난 채점 기준, 실패는 주황">
            <BarChart
              data={daily.map((d) => ({ ...d, grading_ok: d.gradings - d.grading_errors }))}
              margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
            >
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis {...axisProps.x} />
              <YAxis {...axisProps.y} allowDecimals={false} />
              <Tooltip
                cursor={{ fill: 'rgba(42, 74, 156, 0.06)' }}
                content={<ChartTooltip format={(v) => `${v}건`} />}
              />
              <Legend iconType="square" wrapperStyle={{ fontSize: 13 }} formatter={legendText} />
              <Bar
                dataKey="grading_ok"
                name="성공"
                stackId="g"
                fill={COLOR_DARK}
                maxBarSize={28}
                stroke="#fff"
                strokeWidth={1}
              />
              <Bar
                dataKey="grading_errors"
                name="실패"
                stackId="g"
                fill={COLOR_FAIL}
                radius={[4, 4, 0, 0]}
                maxBarSize={28}
                stroke="#fff"
                strokeWidth={1}
              />
            </BarChart>
          </ChartCard>

          <QueueCard queue={queue} error={queueError} />
        </div>
      )}

      {metrics && <DailyTable daily={daily} />}

      {metrics && (
        <section className="admin-card">
          <h2 className="admin-card-title">사용자별 사용량</h2>
          <p className="admin-card-desc">최근 {days}일 비용 순 상위 20명</p>
          <UsersTable users={users} />
        </section>
      )}
    </section>
  );
}
