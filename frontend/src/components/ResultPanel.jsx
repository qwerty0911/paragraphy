import { useEffect, useState } from 'react';
import ProofList from './ProofList';
import ScoreCard from './ScoreCard';

export default function ResultPanel({
  result,
  previousResult = null,
  selectedCorrectionIndex,
  proofFocusId,
  onSelectCorrection,
}) {
  const [tab, setTab] = useState('grade');
  useEffect(() => {
    if (proofFocusId) setTab('proof');
  }, [proofFocusId]);
  return (
    <aside className="right-panel">
      <div className="tabs" role="tablist">
        {[
          ['grade', '채점 결과'],
          ['proof', result?.errors?.length ? `문법 첨삭 ${result.errors.length}` : '문법 첨삭'],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`tab ${tab === id ? 'active' : ''}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="tab-panels">
        <div className={`tab-panel ${tab === 'grade' ? 'active' : ''}`}>
          {!result ? (
            <div className="panel-empty">
              아직 채점 결과가 없어요. 답안을 쓰고 채점 요청을 눌러 주세요.
            </div>
          ) : (
            <ScoreCard result={result} previousResult={previousResult} />
          )}
        </div>
        <div className={`tab-panel ${tab === 'proof' ? 'active' : ''}`}>
          {!result ? (
            <div className="proof-box">
              <div className="proof-tag">정보</div>
              <div className="proof-text">채점 후 문법 및 첨삭 항목이 표시됩니다.</div>
            </div>
          ) : (
            <ProofList
              errors={result.errors}
              failed={result.grammarFailed}
              selectedIndex={selectedCorrectionIndex}
              onSelect={onSelectCorrection}
            />
          )}
        </div>
      </div>
    </aside>
  );
}
