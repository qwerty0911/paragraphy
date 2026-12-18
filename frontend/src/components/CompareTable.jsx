import { buildComparisonModel, CRITERIA_COLORS, TOTAL_COLOR } from '../utils/comparisonData';
import { formatDelta, scoreLevel } from '../utils/score';
import './CompareTable.css';

// 표 머리에는 짧게 "12.10 10:00" 형태로만 보여 준다.
function formatShortDate(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  const pad = (value) => String(value).padStart(2, '0');
  return `${pad(date.getMonth() + 1)}.${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function ScoreCell({ value, max, previous, isTotal = false, isLatest = false }) {
  const delta = previous == null ? null : value - previous;
  const ratio = max ? Math.min(1, Math.max(0, value / max)) : 0;
  return (
    <td className={`compare-score-cell ${isLatest ? 'is-latest' : ''}`}>
      <div className="compare-score">
        <span className="compare-score-value">
          <strong>{value}</strong>
          <span className="compare-score-max">/ {max}</span>
        </span>
        {delta !== null && delta !== 0 && (
          <span className={`compare-delta ${delta > 0 ? 'is-up' : 'is-down'}`}>
            {formatDelta(delta)}
          </span>
        )}
      </div>
      {!isTotal && (
        <span className="compare-bar" aria-hidden="true">
          <span
            className={`compare-bar-fill level-${scoreLevel(value, max)}`}
            style={{ width: `${ratio * 100}%` }}
          />
        </span>
      )}
    </td>
  );
}

export default function CompareTable({
  results,
  onSelectRound,
  selectedAnswerId = null,
  truncate = true,
}) {
  const { columns, rows, hiddenMiddleCount } = buildComparisonModel(results, {
    truncate,
    selectedId: selectedAnswerId,
  });
  const roundIndexes = new Map(results.map((result, index) => [result.id, index]));
  const latestId = results.at(-1)?.id;
  // 차이는 바로 앞에 보이는 회차와 비교한다 (생략 칸은 건너뛴다).
  const previousColumnIndex = columns.map((column, index) => {
    if (column.isGap) return null;
    for (let i = index - 1; i >= 0; i -= 1) {
      if (!columns[i].isGap) return i;
    }
    return null;
  });
  const gapCell = (key) => (
    <td className="compare-gap-column" key={key}>
      …
    </td>
  );

  return (
    <section className="compare-card" aria-labelledby="compare-card-title">
      <header className="compare-card-header">
        <h2 id="compare-card-title">항목별 점수</h2>
        <p>
          {onSelectRound
            ? '회차 이름을 누르면 그때 쓴 답안을 볼 수 있어요. 작은 숫자는 앞 회차 대비 변화예요.'
            : '작은 숫자는 앞 회차 대비 변화예요.'}
        </p>
        {hiddenMiddleCount > 0 && (
          <p className="compare-truncation-note">
            중간 {hiddenMiddleCount}개 회차는 … 칸으로 생략했어요.
          </p>
        )}
      </header>
      <div className="compare-table-wrap">
        <table className="compare-table">
          <thead>
            <tr>
              <th scope="col">평가 항목</th>
              {columns.map((item) => {
                if (item.isGap) {
                  return (
                    <th
                      className="compare-gap-column"
                      key={item.id}
                      scope="col"
                      title={`중간 ${item.hiddenMiddleCount}개 회차 생략`}
                      aria-label={`중간 ${item.hiddenMiddleCount}개 회차 생략`}
                    >
                      …
                    </th>
                  );
                }
                const name = item.name || `${(roundIndexes.get(item.id) ?? 0) + 1}차`;
                const isLatest = item.id === latestId;
                return (
                  <th key={item.id} scope="col" className={isLatest ? 'is-latest' : ''}>
                    <span className="compare-th-top">
                      {onSelectRound ? (
                        <button
                          type="button"
                          className={`compare-attempt-btn ${
                            item.answerId === selectedAnswerId ? 'is-selected' : ''
                          }`}
                          onClick={() => onSelectRound(item.answerId)}
                          title={`${name} 답안 보기`}
                        >
                          {name}
                        </button>
                      ) : (
                        <span className="compare-th-name">{name}</span>
                      )}
                    </span>
                    <span className="compare-th-date">
                      {formatShortDate(item.answerCreatedAt)}
                      {isLatest && <span className="compare-latest-pill">최신</span>}
                    </span>
                    {item.answerId === selectedAnswerId && (
                      <span className="compare-current-label">현재 선택</span>
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={row.label}>
                <th scope="row">
                  <span className="compare-criterion-label">
                    <i
                      aria-hidden="true"
                      style={{
                        backgroundColor: CRITERIA_COLORS[rowIndex % CRITERIA_COLORS.length],
                      }}
                    />
                    {row.label}
                  </span>
                </th>
                {row.values.map((score, index) => {
                  const key = `${row.label}-${columns[index].id}`;
                  if (columns[index].isGap) return gapCell(key);
                  const isLatest = columns[index].id === latestId;
                  if (!score) {
                    return (
                      <td
                        key={key}
                        className={`compare-score-cell is-empty ${isLatest ? 'is-latest' : ''}`}
                      >
                        —
                      </td>
                    );
                  }
                  const prevIndex = previousColumnIndex[index];
                  const previous = prevIndex == null ? null : row.values[prevIndex]?.value;
                  return (
                    <ScoreCell
                      key={key}
                      value={score.value}
                      max={score.maxScore}
                      previous={previous ?? null}
                      isLatest={isLatest}
                    />
                  );
                })}
              </tr>
            ))}
            <tr className="compare-total">
              <th scope="row">
                <span className="compare-criterion-label">
                  <i aria-hidden="true" style={{ backgroundColor: TOTAL_COLOR }} />
                  총점
                </span>
              </th>
              {columns.map((item, index) => {
                if (item.isGap) return gapCell(item.id);
                const prevIndex = previousColumnIndex[index];
                return (
                  <ScoreCell
                    key={item.id}
                    value={item.score}
                    max={item.totalMax}
                    previous={prevIndex == null ? null : columns[prevIndex].score}
                    isTotal
                    isLatest={item.id === latestId}
                  />
                );
              })}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}
