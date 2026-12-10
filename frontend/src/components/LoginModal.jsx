import { useEffect, useState } from 'react';
import { api } from '../api/client';
import Brand from './Brand';
import { OAUTH_PROVIDERS } from './OAuthButtons';

const MODES = {
  login: { title: '로그인', submit: '로그인', sub: '아이디와 비밀번호를 입력해 로그인하세요.' },
  signup: {
    title: '회원가입',
    submit: '가입하고 시작하기',
    sub: '아이디와 8자 이상의 비밀번호로 계정을 만드세요.',
  },
};

export default function LoginModal({ onLogin, onSignup, onGuestLogin }) {
  const [mode, setMode] = useState('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState([]);

  useEffect(() => {
    let active = true;
    api.getOAuthProviders().then((list) => {
      if (active) setProviders(list.filter((name) => OAUTH_PROVIDERS[name]));
    });
    return () => {
      active = false;
    };
  }, []);

  const run = async (action) => {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(err.message || '요청에 실패했습니다. 백엔드 연결을 확인하세요.');
    } finally {
      setBusy(false);
    }
  };

  const submit = () => {
    if (busy) return;
    if (!username.trim() || !password) return setError('아이디와 비밀번호를 입력해주세요.');
    if (mode === 'signup' && password.length < 8)
      return setError('비밀번호는 8자 이상이어야 합니다.');
    const handler = mode === 'login' ? onLogin : onSignup;
    run(() => handler({ username: username.trim(), password }));
  };

  const switchMode = (next) => {
    setMode(next);
    setError('');
  };

  const text = MODES[mode];
  return (
    <div className="login-overlay">
      <div className="login-card">
        <Brand link={false} />
        <div className="login-tabs" role="tablist">
          {Object.entries(MODES).map(([key, value]) => (
            <button
              key={key}
              role="tab"
              aria-selected={mode === key}
              className={`login-tab${mode === key ? ' active' : ''}`}
              onClick={() => switchMode(key)}
            >
              {value.title}
            </button>
          ))}
        </div>
        <div className="login-sub">{text.sub}</div>
        <label className="field-label" htmlFor="loginUsername">
          아이디
        </label>
        <input
          id="loginUsername"
          className="select-input"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
          placeholder="예: yujin"
          autoComplete="username"
          autoFocus
        />
        <label className="field-label" htmlFor="loginPassword">
          비밀번호
        </label>
        <input
          id="loginPassword"
          className="select-input"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
          placeholder={mode === 'signup' ? '8자 이상' : '비밀번호 입력'}
          autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
        />
        <button className="primary-btn full-width" onClick={submit} disabled={busy}>
          {text.submit}
        </button>
        <div className="login-divider">또는</div>
        {providers.map((name) => {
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
        <button
          className="ghost-btn full-width"
          onClick={() => !busy && run(onGuestLogin)}
          disabled={busy}
        >
          게스트로 둘러보기
        </button>
        <div className="login-hint">게스트는 AI 채점·튜터 기능을 하루 몇 번만 쓸 수 있어요.</div>
        <div className="login-error">{error}</div>
      </div>
    </div>
  );
}
