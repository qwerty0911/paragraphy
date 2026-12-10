import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import Brand from '../components/Brand';

const ERROR_MESSAGES = {
  access_denied: '로그인을 취소했어요.',
  invalid_state: '로그인 요청이 만료되었거나 올바르지 않아요. 다시 시도해 주세요.',
  provider_error: '소셜 로그인 제공자와 통신하지 못했어요. 잠시 후 다시 시도해 주세요.',
  provider_disabled: '지금은 사용할 수 없는 로그인 방식이에요.',
  rate_limited: '요청이 너무 많아요. 잠시 후 다시 시도해 주세요.',
};

// 백엔드 OAuth 콜백이 돌려보내는 페이지. 일회용 코드를 로그인 토큰으로 바꾼다.
export default function OAuthCallbackPage({ onLogin }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState('');
  // 교환 코드는 한 번만 쓸 수 있으므로 StrictMode의 이중 실행을 막는다.
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const code = params.get('code');
    if (!code) {
      setError(ERROR_MESSAGES[params.get('error')] ?? '소셜 로그인에 실패했어요.');
      return;
    }
    api
      .exchangeOAuthCode(code)
      .then((auth) => {
        onLogin(auth);
        navigate('/problems', { replace: true });
      })
      .catch((err) => setError(err.message || '소셜 로그인에 실패했어요.'));
  }, [params, navigate, onLogin]);

  return (
    <div className="login-overlay">
      <div className="login-card">
        <Brand link={false} />
        {error ? (
          <>
            <div className="login-error">{error}</div>
            <button
              className="primary-btn full-width"
              onClick={() => navigate('/problems', { replace: true })}
            >
              로그인 화면으로 돌아가기
            </button>
          </>
        ) : (
          <div className="login-sub">로그인하는 중이에요…</div>
        )}
      </div>
    </div>
  );
}
