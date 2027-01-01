import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../api/client';
import useDialog from '../hooks/useDialog';
import { TUTOR_MESSAGE_MAX_LENGTH } from '../utils/limits';
import '../styles/TutorChatStatus.css';

const waitingMessage = {
  role: 'assistant',
  text: '채점이 완료되면 결과를 바탕으로 더 구체적인 도움을 드릴 수 있어요.',
};

const gradedGreeting = {
  role: 'assistant',
  text: '채점이 완료되었습니다! 궁금한 점을 튜터에게 물어보세요.',
};

// 대화창 틀. 열릴 때만 마운트해서 포커스 이동과 Esc 닫기를 useDialog에 맡긴다.
function TutorDialog({ onClose, children }) {
  const dialogRef = useDialog(onClose);
  return (
    <div className="tutor-chat-modal">
      <div className="tutor-chat-backdrop" onClick={onClose} />
      <section
        ref={dialogRef}
        className="tutor-chat-card"
        role="dialog"
        aria-modal="true"
        aria-label="튜터와 대화"
        tabIndex={-1}
      >
        {children}
      </section>
    </div>
  );
}

export default function TutorChatModal({ session, result: resultOverride }) {
  const location = useLocation();
  const result = resultOverride ?? session?.results.at(-1);
  const isFreshResult = location.state?.fromGrading === true;
  const [isOpen, setIsOpen] = useState(false);
  const [showPrompt, setShowPrompt] = useState(isFreshResult);
  const [messages, setMessages] = useState([waitingMessage]);
  const [question, setQuestion] = useState('');
  // idle | connecting | open | closed
  const [status, setStatus] = useState('idle');
  const [waiting, setWaiting] = useState(false);
  // "다시 연결"을 누를 때마다 늘려서 소켓을 새로 연다.
  const [connectAttempt, setConnectAttempt] = useState(0);
  const wsRef = useRef(null);
  const messagesEndRef = useRef(null);

  useEffect(() => {
    setMessages([result ? gradedGreeting : waitingMessage]);
    setShowPrompt(Boolean(result) && isFreshResult);
  }, [session?.id, result?.id, isFreshResult]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: 'end' });
  }, [messages]);

  // 모달이 열려 있고 채점 결과가 있을 때만 연결한다.
  useEffect(() => {
    if (!isOpen || !result?.id) {
      setStatus('idle');
      return;
    }

    // React StrictMode(개발 모드)는 effect를 mount→cleanup→mount로 두 번 실행한다.
    // 첫 번째 소켓이 연결 완료 전에 닫히면서 그 이후 이벤트(onopen 등)가 뒤늦게
    // 도착해 상태를 덮어쓰는 레이스가 생길 수 있어, "이 effect 인스턴스가 아직
    // 유효한가"를 나타내는 로컬 플래그로 막는다 — 클로저로 캡처된 `active`가
    // cleanup 시 false가 되면, 그 소켓의 이후 이벤트는 전부 무시된다.
    let active = true;
    setStatus('connecting');
    setWaiting(false);
    const ws = new WebSocket(api.chatSocketUrl(result.id));
    wsRef.current = ws;

    ws.onopen = () => active && setStatus('open');
    const onDisconnect = () => {
      if (!active) return;
      setWaiting(false);
      setStatus('closed');
    };
    ws.onclose = onDisconnect;
    ws.onerror = onDisconnect;
    ws.onmessage = (event) => {
      if (!active) return;
      const data = JSON.parse(event.data);

      if (data.type === 'ready') {
        const history = (data.history || []).map((m, index) => ({
          id: `history-${index}`,
          role: m.role,
          text: m.content,
        }));
        setMessages(history.length ? history : [gradedGreeting]);
        return;
      }

      if (data.type === 'chunk') {
        // 마지막 메시지가 "생성 중인" assistant 말풍선이면 텍스트를 이어붙이고,
        // 아니면(이번 턴의 첫 조각) 새 말풍선을 만든다 — 타이핑 효과.
        setWaiting(false);
        setMessages((prev) => {
          const last = prev[prev.length - 1];
          if (last?.role === 'assistant' && last.streaming) {
            return [...prev.slice(0, -1), { ...last, text: last.text + data.content }];
          }
          return [...prev, { role: 'assistant', text: data.content, streaming: true }];
        });
        return;
      }

      if (data.type === 'done') {
        setWaiting(false);
        setMessages((prev) => {
          const last = prev[prev.length - 1];
          if (last?.role === 'assistant' && last.streaming) {
            return [...prev.slice(0, -1), { ...last, streaming: false }];
          }
          return prev;
        });
        return;
      }

      if (data.type === 'blocked') {
        setWaiting(false);
        setMessages((prev) => [
          ...prev,
          { role: 'blocked', text: data.reason || '이 질문은 정책상 답변할 수 없어요.' },
        ]);
        return;
      }

      if (data.type === 'error') {
        setWaiting(false);
        setMessages((prev) => [
          ...prev,
          { role: 'system', text: data.detail || '튜터가 답변하는 중에 오류가 생겼어요.' },
        ]);
      }
    };

    return () => {
      active = false;
      ws.close();
    };
  }, [isOpen, result?.id, connectAttempt]);

  const send = () => {
    const text = question.trim();
    if (!text || !result || status !== 'open' || waiting) return;
    if (wsRef.current?.readyState !== WebSocket.OPEN) return; // 방어적 가드 (레이스로 남은 소켓 참조 방지)
    setQuestion('');
    setMessages((prev) => [...prev, { role: 'user', text }]);
    wsRef.current.send(text);
    setWaiting(true);
  };

  const boxClass = (role) => {
    if (role === 'assistant') return 'chat-assistant';
    if (role === 'blocked') return 'chat-blocked';
    if (role === 'system') return 'chat-system';
    return 'chat-user';
  };
  const badgeClass = (role) => {
    if (role === 'assistant') return 'assistant';
    if (role === 'blocked') return 'blocked';
    if (role === 'system') return 'system';
    return '';
  };
  const badgeLabel = (role) => {
    if (role === 'assistant') return 'AI';
    if (role === 'blocked') return '⚠';
    if (role === 'system') return '!';
    return '나';
  };

  const sendDisabled = !result || status !== 'open' || waiting;
  const inputStatus = !result
    ? { tone: 'info', text: '채점 결과가 있어야 튜터에게 질문할 수 있어요.' }
    : status === 'closed'
      ? { tone: 'error', text: '튜터와 연결이 끊겼어요. 쓰던 질문은 그대로 있어요.' }
      : status === 'open'
        ? null
        : { tone: 'info', text: '튜터에게 연결하는 중이에요.' };
  const placeholder = result
    ? '예: 근거 점수가 왜 3점인가요?'
    : '답안을 채점한 뒤 질문할 수 있어요';

  return (
    <>
      <button
        type="button"
        className="tutor-chat-fab"
        onClick={() => {
          setShowPrompt(false);
          setIsOpen(true);
        }}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 5h16v11H11l-5 4v-4H4z" />
        </svg>
        튜터에게 질문
      </button>
      {showPrompt && !isOpen && (
        <aside className="tutor-chat-prompt" role="status">
          <button
            type="button"
            className="tutor-chat-prompt-close"
            onClick={() => setShowPrompt(false)}
            aria-label="튜터 안내 닫기"
          >
            ×
          </button>
          <strong>채점 결과가 나왔어요</strong>
          <p>점수나 첨삭에서 궁금한 점을 튜터에게 바로 물어볼 수 있어요.</p>
          <Link to="/weekly-reports" onClick={() => setShowPrompt(false)}>
            주간 리포트에서 맞춤 연습 문제도 확인해보세요 →
          </Link>
        </aside>
      )}
      {isOpen && (
        <TutorDialog onClose={() => setIsOpen(false)}>
          <header className="tutor-chat-header">
            <div>
              <strong>튜터와 대화</strong>
              <span>
                {result
                  ? '채점 결과를 바탕으로 답변합니다.'
                  : '채점 후 상세 피드백을 받을 수 있습니다.'}
              </span>
            </div>
            <button className="ghost-btn" onClick={() => setIsOpen(false)}>
              닫기 ✕
            </button>
          </header>
          <div className="chat-messages">
            {messages.map((message, index) => (
              <div
                className={`chat-box ${boxClass(message.role)}`}
                key={message.id ?? `${message.role}-${index}`}
              >
                <div className={`chat-badge ${badgeClass(message.role)}`}>
                  {badgeLabel(message.role)}
                </div>
                <div className="chat-msg">
                  {message.text}
                  {message.streaming && <span className="chat-caret" />}
                </div>
              </div>
            ))}
            {waiting && (
              <div className="chat-box chat-assistant">
                <div className="chat-badge assistant">AI</div>
                <div className="chat-msg chat-typing-msg">
                  튜터가 답변을 생각하고 있어요
                  <span className="typing-dots">
                    <span>.</span>
                    <span>.</span>
                    <span>.</span>
                  </span>
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
          {inputStatus && (
            <div
              className={`chat-input-status chat-input-status-${inputStatus.tone}`}
              role="status"
            >
              <span>{inputStatus.text}</span>
              {status === 'closed' && (
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => setConnectAttempt((count) => count + 1)}
                >
                  다시 연결
                </button>
              )}
            </div>
          )}
          <div className="chat-input-wrap">
            <input
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) =>
                event.key === 'Enter' && !event.nativeEvent.isComposing && send()
              }
              maxLength={TUTOR_MESSAGE_MAX_LENGTH}
              placeholder={placeholder}
              aria-label="튜터에게 질문"
              data-autofocus
              disabled={!result}
            />
            <button
              className="primary-btn small-btn"
              disabled={sendDisabled || !question.trim()}
              onClick={send}
            >
              전송
            </button>
          </div>
        </TutorDialog>
      )}
    </>
  );
}
