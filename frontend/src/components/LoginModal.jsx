import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import Brand from './Brand';
import { OAUTH_PROVIDERS } from './OAuthButtons';

// 로그인 수단은 Google 계정과 게스트 두 가지다. 비밀번호는 받지 않는다.
// isGuestUpgrade: 게스트로 쓰던 중 사이드바의 "로그인"으로 연 경우. 닫을 수 있고 게스트 버튼은 숨긴다.
// Google 로그인이 끝나면 새 토큰이 게스트 토큰을 덮어쓴다(게스트 기록은 옮겨지지 않는다).
export default function LoginModal({ onGuestLogin, isGuestUpgrade = false, onClose }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState(null);

  useEffect(() => {
    let active = true;
    api.getOAuthProviders().then((list) => {
      if (active) setProviders(list.filter((name) => OAUTH_PROVIDERS[name]));
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!onClose) return undefined;
    const onKey = (event) => event.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const guestLogin = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await onGuestLogin();
    } catch (err) {
      setError(err.message || '요청에 실패했습니다. 백엔드 연결을 확인하세요.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="login-overlay"
      onClick={onClose ? (event) => event.target === event.currentTarget && onClose() : undefined}
    >
      <div
        className="login-card"
        role="dialog"
        aria-modal="true"
        aria-label={isGuestUpgrade ? 'Google 계정으로 로그인' : '로그인'}
      >
        {onClose && (
          <button type="button" className="login-close" aria-label="닫기" onClick={onClose}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        )}
        <Brand link={false} />
        {isGuestUpgrade ? (
          <div className="login-sub">
            Google 계정으로 로그인하면 답안과 채점 기록이 계속 저장돼요.
            <br />
            지금 게스트로 쓴 기록은 로그인한 계정으로 옮겨지지 않아요.
          </div>
        ) : (
          <div className="login-sub">
            Google 계정으로 시작하면 답안과 채점 기록이 계속 저장돼요.
            <br />
            가입 없이 먼저 써 보려면 게스트로 둘러보세요.
          </div>
        )}
        {providers?.map((name) => {
          const { label, Icon } = OAUTH_PROVIDERS[name];
          return (
            <a
              key={name}
              className={`oauth-btn oauth-btn-${name}${busy ? ' disabled' : ''}`}
              href={api.getOAuthLoginUrl(name)}
              onClick={() => setBusy(true)}
            >
              <Icon />
              <span>{label}로 계속하기</span>
            </a>
          );
        })}
        {providers?.length === 0 && (
          <div className="login-hint">
            {isGuestUpgrade
              ? '서버에 Google 로그인이 설정되지 않았어요.'
              : '서버에 Google 로그인이 설정되지 않았어요. 게스트로 둘러볼 수 있어요.'}
          </div>
        )}
        {!isGuestUpgrade && (
          <>
            <div className="login-divider">또는</div>
            <button className="ghost-btn full-width" onClick={guestLogin} disabled={busy}>
              게스트로 둘러보기
            </button>
            <div className="login-hint">
              게스트는 AI 채점·튜터 기능을 하루 몇 번만 쓸 수 있어요.
            </div>
          </>
        )}
        <div className="login-error">{error}</div>
        <div className="login-legal">
          로그인하면 <Link to="/privacy">개인정보처리방침</Link>이 적용돼요.
        </div>
      </div>
    </div>
  );
}
