import { useState } from 'react';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  buildComparisonModel,
  COMPARISON_LABEL_MIN_WIDTH,
  CRITERIA_COLORS,
  getComparisonColor,
  TOTAL_COLOR,
} from '../utils/comparisonData';
import './ComparisonChart.css';

function formatLabel(value) {
  return value === 'total' ? '총점' : value;
}

function ComparisonTooltip({ active, payload, label, hoveredDataKey, criteria }) {
  const entry = hoveredDataKey
    ? payload?.find((item) => item.dataKey === hoveredDataKey)
    : payload?.length === 1
      ? payload[0]
      : null;
  if (!active || !entry || label === '…') return null;

  return (
    <div className="comparison-chart-tooltip">
      <span className="comparison-chart-tooltip-item">
        <i
          aria-hidden="true"
          style={{ backgroundColor: getComparisonColor(entry.dataKey, criteria) }}
        />
        {formatLabel(entry.name)}: {entry.value}
      </span>
    </div>
  );
}

export default function ComparisonChart({
  results,
  truncate = true,
  labelWidth = COMPARISON_LABEL_MIN_WIDTH,
}) {
  const [hoveredDataKey, setHoveredDataKey] = useState(null);
  const { criteria, chartData, hiddenMiddleCount, maxTotalScore } = buildComparisonModel(results, {
    truncate,
  });

  return (
    <section className="comparison-chart-card" aria-labelledby="comparison-chart-title">
      <div className="comparison-chart-header">
        <div>
          <h2 id="comparison-chart-title">점수 추이</h2>
          <p>
            항목별 점수는 누적 막대, 총점은 꺾은선으로 표시합니다.
            {hiddenMiddleCount > 0 && ' … 표시된 지점은 중간 회차를 생략한 구간입니다.'}
          </p>
        </div>
      </div>
      <div className="comparison-chart">
        <div className="comparison-chart-canvas">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chartData} margin={{ top: 12, right: 0, bottom: 12, left: 0 }}>
              <CartesianGrid stroke="#dfe6ee" strokeDasharray="3 3" />
              <XAxis dataKey="attempt" tick={false} tickLine={false} height={12} />
              <YAxis width={labelWidth} domain={[0, maxTotalScore]} allowDecimals={false} />
              <Tooltip
                shared={false}
                content={<ComparisonTooltip hoveredDataKey={hoveredDataKey} criteria={criteria} />}
              />
              {hiddenMiddleCount > 0 && (
                <ReferenceLine
                  x="…"
                  stroke="#9ba7bd"
                  strokeDasharray="4 4"
                  label={{
                    value: `중간 ${hiddenMiddleCount}회차 생략`,
                    position: 'insideTop',
                    fill: '#6a7280',
                    fontSize: 11,
                  }}
                />
              )}
              {criteria.map((criterion, index) => (
                <Bar
                  key={criterion}
                  dataKey={criterion}
                  name={criterion}
                  stackId="criteria"
                  fill={CRITERIA_COLORS[index % CRITERIA_COLORS.length]}
                  isAnimationActive={false}
                  onMouseEnter={() => setHoveredDataKey(criterion)}
                  onMouseLeave={() => setHoveredDataKey(null)}
                />
              ))}
              <Line
                type="monotone"
                dataKey="total"
                name="총점"
                stroke={TOTAL_COLOR}
                strokeWidth={3}
                dot={{ r: 4 }}
                activeDot={{ r: 6 }}
                isAnimationActive={false}
                onMouseEnter={() => setHoveredDataKey('total')}
                onMouseLeave={() => setHoveredDataKey(null)}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </section>
  );
}
