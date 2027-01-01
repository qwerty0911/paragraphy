import { createContext, useCallback, useContext, useState } from 'react';
import useDialog from '../hooks/useDialog';

const ConfirmContext = createContext(null);

// const confirm = useConfirm();
// if (!(await confirm({ title, description, confirmLabel }))) return;
export function useConfirm() {
  return useContext(ConfirmContext);
}

function ConfirmDialog({ title, description, confirmLabel, onAnswer }) {
  const dialogRef = useDialog(() => onAnswer(false));
  return (
    <div className="confirm-overlay">
      <div className="rubric-modal-backdrop" onClick={() => onAnswer(false)} />
      <div
        ref={dialogRef}
        className="confirm-card"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-description"
        tabIndex={-1}
      >
        <h2 id="confirm-title">{title}</h2>
        <p id="confirm-description">{description}</p>
        <div className="confirm-actions">
          <button
            type="button"
            className="ghost-btn"
            data-autofocus
            onClick={() => onAnswer(false)}
          >
            취소
          </button>
          <button type="button" className="danger-btn" onClick={() => onAnswer(true)}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export function ConfirmProvider({ children }) {
  const [request, setRequest] = useState(null);
  const confirm = useCallback(
    (options) => new Promise((resolve) => setRequest({ ...options, resolve })),
    [],
  );
  const answer = (value) => {
    request.resolve(value);
    setRequest(null);
  };
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {request && (
        <ConfirmDialog
          title={request.title}
          description={request.description}
          confirmLabel={request.confirmLabel}
          onAnswer={answer}
        />
      )}
    </ConfirmContext.Provider>
  );
}
