import { useEffect, useRef } from 'react';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// 겹쳐 열린 창(목록 위의 삭제 확인 등)에서는 맨 위 창만 키보드에 반응한다.
const openDialogs = [];

// 모달 공통 동작: 열리면 창 안으로 포커스를 옮기고, Tab은 창 안에서만 돌고,
// Esc로 닫고(onClose가 있을 때), 닫히면 원래 있던 곳으로 포커스를 돌려준다.
export default function useDialog(onClose) {
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;
    const previousFocus = document.activeElement;
    openDialogs.push(dialog);
    (dialog.querySelector('[data-autofocus]') ?? dialog).focus();

    const onKeyDown = (event) => {
      if (openDialogs.at(-1) !== dialog) return;
      // 한글 조합 중의 Esc는 조합 취소이므로 창을 닫지 않는다.
      if (event.key === 'Escape' && !event.isComposing) {
        onCloseRef.current?.();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = [...dialog.querySelectorAll(FOCUSABLE)].filter((item) => item.offsetParent);
      if (!items.length) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items.at(-1);
      const active = document.activeElement;
      const outside = !dialog.contains(active) || active === dialog;
      if (event.shiftKey && (active === first || outside)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || outside)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      openDialogs.splice(openDialogs.indexOf(dialog), 1);
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, []);

  return dialogRef;
}
