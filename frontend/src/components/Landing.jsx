import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import Brand from './Brand';
import { OAUTH_PROVIDERS } from './OAuthButtons';
import { scoreLevel } from '../utils/score';

// 미리보기 카드에 보여줄 예시 채점 결과 (실제 데이터 아님)
const PREVIEW_SCORES = [
  { label: '제시문 분류의 정확성', value: 4 },
  { label: '논지 제시', value: 4 },
  { label: '표현력', value: 3 },
  { label: '형식 및 분량', value: 2 },
];

const STEPS = [
  ['문제 고르기', '대학 기출과 국립국어원 주제 중에서 고르거나, 직접 문제를 입력해요.'],
  ['답안 쓰기', '글자 수를 보면서 작성하고, 임시 저장한 답안을 언제든 이어 써요.'],
  ['채점·첨삭 받기', '항목별 점수와 근거, 문장 첨삭을 받고 튜터에게 바로 질문해요.'],
];

const FEATURES = [
  ['채점', '대학별 채점 기준 그대로', '항목마다 점수, 감점 근거, 개선 방향을 따로 보여줘요.'],
  ['첨삭', '답안 위에 바로 표시', '고칠 문장을 답안에 표시하고 수정안을 나란히 보여줘요.'],
  ['튜터', '결과에 대해 질문하기', '“왜 이 점수예요?” 같은 질문에 내 답안을 근거로 답해요.'],
  ['성장', '차수 비교와 주간 리포트', '다시 쓸 때마다 점수 변화를 비교하고 약한 역량을 짚어줘요.'],
];

export default function Landing({ onGuestStart, onStart }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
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

  const startAsGuest = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await onGuestStart();
    } catch (err) {
      setError(err?.message || '게스트로 시작하지 못했어요. 잠시 후 다시 시도해주세요.');
      setBusy(false);
    }
  };

  return (
    <div className="landing">
      <header className="landing-header">
        <div className="landing-container landing-header-row">
          <Brand link={false} />
          <nav className="landing-nav" aria-label="랜딩 메뉴">
            <a href="#how">사용 방법</a>
            <a href="#features">기능</a>
            <button type="button" className="ghost-btn" onClick={onStart}>
              로그인
            </button>
          </nav>
        </div>
      </header>

      <section className="landing-container landing-hero">
        <div className="landing-hero-copy">
          <span className="landing-chip">AI 논술 채점 · 첨삭 에이전트</span>
          <h1 className="landing-title">
            대학 채점 기준으로,
            <br />내 논술 점수를 바로 확인하세요
          </h1>
          <p className="landing-sub">
            대학별 모의논술과 국립국어원 논증 주제로 답안을 쓰면, 항목별 점수와 감점 이유, 고쳐 쓸
            문장까지 알려드려요.
          </p>
          <div className="landing-actions">
            <button
              type="button"
              className="primary-btn large"
              onClick={startAsGuest}
              disabled={busy}
            >
              {busy ? '시작하는 중...' : '게스트로 바로 체험하기'}
            </button>
            {providers.map((name) => {
              const { label, Icon } = OAUTH_PROVIDERS[name];
              return (
                <a
                  key={name}
                  className="ghost-btn large oauth-inline"
                  href={api.getOAuthLoginUrl(name)}
                >
                  <Icon />
                  {label}로 시작하기
                </a>
              );
            })}
          </div>
          <p className="landing-note" role={error ? 'alert' : undefined}>
            {error ||
              '게스트는 가입 없이 바로 쓸 수 있고, AI 채점은 하루 이용 횟수가 정해져 있어요.'}
          </p>
        </div>

        <div className="landing-preview" aria-label="채점 결과 예시 화면">
          <div className="landing-preview-head">
            <div>
              <div className="landing-preview-eyebrow">예시 화면 · 2025 경희대학교 논술</div>
              <div className="landing-preview-title">채점 결과</div>
            </div>
            <div className="score-total">
              <strong>13</strong>
              <span>/ 20</span>
            </div>
          </div>
          <ul className="landing-preview-list">
            {PREVIEW_SCORES.map((item) => (
              <li key={item.label}>
                <div className="criteria-row">
                  <span>{item.label}</span>
                  <strong>{item.value} / 5</strong>
                </div>
                <div className={`bar level-${scoreLevel(item.value)}`}>
                  <span style={{ width: `${item.value * 20}%` }} />
                </div>
              </li>
            ))}
          </ul>
          <div className="landing-preview-proof">
            로봇세는 노동 대체로 줄어드는 세수를 <mark>보존하기 위함이다</mark>.
            <div>
              <strong>첨삭 제안</strong> → “보전하기 위해서이다”
            </div>
          </div>
        </div>
      </section>

      <section id="how" className="landing-band">
        <div className="landing-container">
          <h2 className="landing-h2">세 단계면 충분해요</h2>
          <ol className="landing-steps">
            {STEPS.map(([title, body], index) => (
              <li key={title} className="landing-card">
                <span className="landing-step-num" aria-hidden="true">
                  {index + 1}
                </span>
                <strong>{title}</strong>
                <p>{body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="features" className="landing-container landing-section">
        <h2 className="landing-h2">점수만 주지 않고, 고치는 법까지</h2>
        <div className="landing-features">
          {FEATURES.map(([tag, title, body]) => (
            <article key={title} className="landing-card">
              <span className="landing-feature-tag">{tag}</span>
              <strong>{title}</strong>
              <p>{body}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="landing-tech">
        <div className="landing-container landing-tech-row">
          <div>
            <div className="landing-tech-eyebrow">어떻게 만들었나요</div>
            <div className="landing-tech-title">
              LangGraph 채점 에이전트 · 채점 기준 RAG · 튜터 가드레일 · FastAPI
            </div>
            <p>대학이 공개한 채점 기준을 바탕으로 항목별로 채점하고, 근거 문장을 함께 돌려줘요.</p>
          </div>
          <a className="landing-tech-link" href="https://github.com/qwerty0911/paragraphy">
            GitHub에서 구조 보기
          </a>
        </div>
      </section>

      <footer className="landing-container landing-footer">
        <span>
          © Paragraphy · 이어드림스쿨 프로젝트 · <Link to="/privacy">개인정보처리방침</Link>
        </span>
        <span>채점 결과는 참고용이며 실제 입시 결과와 다를 수 있어요.</span>
      </footer>
    </div>
  );
}
