import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import Brand from './Brand';
import { OAUTH_PROVIDERS } from './OAuthButtons';

// 로그인 수단은 Google 계정과 게스트 두 가지다. 비밀번호는 받지 않는다.
export default function LoginModal({ onGuestLogin }) {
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
    <div className="login-overlay">
      <div className="login-card">
        <Brand link={false} />
        <div className="login-sub">
          Google 계정으로 시작하면 답안과 채점 기록이 계속 저장돼요.
          <br />
          가입 없이 먼저 써 보려면 게스트로 둘러보세요.
        </div>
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
            서버에 Google 로그인이 설정되지 않았어요. 게스트로 둘러볼 수 있어요.
          </div>
        )}
        <div className="login-divider">또는</div>
        <button className="ghost-btn full-width" onClick={guestLogin} disabled={busy}>
          게스트로 둘러보기
        </button>
        <div className="login-hint">게스트는 AI 채점·튜터 기능을 하루 몇 번만 쓸 수 있어요.</div>
        <div className="login-error">{error}</div>
        <div className="login-legal">
          로그인하면 <Link to="/privacy">개인정보처리방침</Link>이 적용돼요.
        </div>
      </div>
    </div>
  );
}
