import { useEffect, useState } from 'react';
import ProofList from './ProofList';
import ScoreCard from './ScoreCard';

export default function ResultPanel({
  result,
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
      <div className="tabs">
        {[
          ['grade', '채점 결과'],
          ['proof', '문법 첨삭'],
        ].map(([id, label]) => (
          <button
            key={id}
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
              아직 채점 결과가 없습니다. 답안을 저장한 뒤 채점 요청을 눌러주세요.
            </div>
          ) : (
            <ScoreCard result={result} />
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
              selectedIndex={selectedCorrectionIndex}
              onSelect={onSelectCorrection}
            />
          )}
        </div>
      </div>
    </aside>
  );
}
