import { useEffect, useState } from 'react';
import useDialog from '../hooks/useDialog';
import RubricItems from './RubricItems';

function copyRubricItems(rubric) {
  return Array.isArray(rubric) ? rubric.map((item) => ({ ...item })) : [];
}

export default function RubricModal({ rubric, onClose, readOnly }) {
  const dialogRef = useDialog(onClose);
  const [items, setItems] = useState(() => copyRubricItems(rubric));

  useEffect(() => {
    setItems(copyRubricItems(rubric));
  }, [rubric]);

  return (
    <div className="rubric-modal">
      <div className="rubric-modal-backdrop" onClick={onClose} />
      <div
        ref={dialogRef}
        className="rubric-modal-card"
        role="dialog"
        aria-modal="true"
        aria-label="채점 기준"
        tabIndex={-1}
      >
        <div className="rubric-modal-header">
          <div className="label-title">채점 기준</div>
          <button className="ghost-btn" onClick={onClose}>
            닫기 ✕
          </button>
        </div>
        <div className="rubric-modal-body">
          <RubricItems items={items} readOnly={readOnly} onChange={setItems} />
        </div>
      </div>
    </div>
  );
}
