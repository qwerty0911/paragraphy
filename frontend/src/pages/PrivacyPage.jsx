import { Link } from 'react-router-dom';
import Brand from '../components/Brand';

// TODO(bk): 게시 전에 운영자 이름과 문의 이메일을 채운다.
const OPERATOR = '김범기';
const CONTACT_EMAIL = 'qwerty960911@gmail.com';
const EFFECTIVE_DATE = '2026년 12월 11일';

const PROCESSORS = [
  ['OpenAI', '답안 채점, 튜터 답변, 주간 리포트·문제 생성 (답안과 문제 텍스트 전달)', '미국'],
  ['바른(bareun.ai)', '맞춤법·띄어쓰기 검사 (답안 텍스트 전달)', '대한민국'],
  ['Supabase', '데이터베이스 호스팅 (모든 저장 정보)', '해외 클라우드'],
  ['Cloudflare', '서비스 접속 경로(터널)와 HTTPS 전송', '해외 클라우드'],
  ['Google', 'Google 계정 로그인 인증', '미국'],
];

export default function PrivacyPage() {
  return (
    <div className="legal-page">
      <header className="landing-header">
        <div className="landing-container landing-header-row">
          <Link to="/" className="legal-home-link" aria-label="Paragraphy 처음 화면으로">
            <Brand link={false} />
          </Link>
        </div>
      </header>

      <main className="landing-container legal-body">
        <h1>개인정보처리방침</h1>
        <p className="legal-meta">시행일: {EFFECTIVE_DATE}</p>
        <p>
          Paragraphy(이하 “서비스”)는 논술 답안 AI 채점·첨삭 서비스를 제공하기 위해 아래와 같이
          최소한의 개인정보만 처리합니다. 서비스는 개인이 운영하는 포트폴리오 프로젝트이며, 유료
          결제나 광고는 없습니다.
        </p>

        <section>
          <h2>1. 수집하는 정보</h2>
          <h3>Google 계정으로 로그인할 때</h3>
          <ul>
            <li>Google 계정 고유 식별자(sub)</li>
            <li>이메일 주소 (Google에서 인증된 경우에만)</li>
            <li>
              서비스 안에서 쓰는 사용자 이름 (이메일 앞부분이나 Google 프로필 이름으로 자동 생성)
            </li>
          </ul>
          <p>프로필 사진, 연락처, 그 밖의 Google 계정 정보는 받거나 저장하지 않습니다.</p>
          <h3>게스트로 이용할 때</h3>
          <ul>
            <li>무작위로 만든 게스트 아이디. 이름이나 이메일은 받지 않습니다.</li>
          </ul>
          <h3>서비스를 쓰는 동안 생기는 정보</h3>
          <ul>
            <li>직접 만든 문제, 작성한 답안, 채점·첨삭 결과</li>
            <li>AI 튜터와 나눈 대화, 주간 학습 리포트</li>
            <li>주간 리포트를 이메일로 보낼 때 입력한 받는 사람 이메일 주소</li>
            <li>게스트 AI 이용 횟수 제한을 위한 이용 기록</li>
            <li>
              보안과 장애 대응을 위한 접속 기록(IP 주소, 요청 시각)이 서버 로그에 잠시 남을 수
              있습니다.
            </li>
          </ul>
          <p>
            로그인 토큰은 브라우저의 세션 저장소에만 보관되어 탭을 닫으면 지워집니다. 로그인
            과정에서 위조 요청을 막기 위한 임시 쿠키를 쓰며, 로그인이 끝나면 삭제됩니다. 광고·추적용
            쿠키는 쓰지 않습니다.
          </p>
        </section>

        <section>
          <h2>2. 이용 목적</h2>
          <ul>
            <li>로그인과 본인 확인, 계정별 기록 저장</li>
            <li>답안 채점, 첨삭, 튜터 답변, 주간 리포트 제공</li>
            <li>요청한 경우 주간 리포트 이메일 발송</li>
            <li>게스트 이용 한도 관리, 부정 이용 방지, 오류 대응</li>
          </ul>
          <p>
            Google 로그인으로 받은 정보는 로그인과 계정 식별에만 쓰며, 광고에 쓰거나 다른 사람에게
            판매하지 않습니다.
          </p>
        </section>

        <section>
          <h2>3. 처리 위탁과 국외 이전</h2>
          <p>서비스 운영을 위해 아래 업체에 정보 처리를 맡깁니다.</p>
          <div className="legal-table-wrap">
            <table className="legal-table">
              <thead>
                <tr>
                  <th scope="col">업체</th>
                  <th scope="col">맡기는 일</th>
                  <th scope="col">처리 위치</th>
                </tr>
              </thead>
              <tbody>
                {PROCESSORS.map(([name, task, region]) => (
                  <tr key={name}>
                    <td>{name}</td>
                    <td>{task}</td>
                    <td>{region}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            AI 채점을 위해 답안 텍스트가 OpenAI로 전송됩니다. 답안에 이름, 연락처 같은 개인정보를
            적지 않도록 주의해 주세요. 위 경우 외에는 이용자 정보를 제3자에게 제공하지 않습니다.
          </p>
        </section>

        <section>
          <h2>4. 보관 기간과 삭제</h2>
          <ul>
            <li>정보는 계정 삭제를 요청할 때까지 보관하고, 요청을 받으면 지체 없이 삭제합니다.</li>
            <li>
              답안, 채점 기록, 직접 만든 문제는 서비스 화면(기록 · 문제 목록)에서 언제든 직접 삭제할
              수 있습니다.
            </li>
            <li>
              계정 전체 삭제는 아래 문의처로 로그인한 Google 이메일과 함께 요청해 주세요. 계정과
              연결된 모든 답안·채점·튜터 대화·리포트 기록을 함께 삭제합니다.
            </li>
            <li>
              Google 계정 연결은{' '}
              <a href="https://myaccount.google.com/connections" target="_blank" rel="noreferrer">
                Google 계정의 서드파티 연결 관리
              </a>
              에서 언제든 해제할 수 있습니다.
            </li>
          </ul>
        </section>

        <section>
          <h2>5. 이용자의 권리</h2>
          <p>
            이용자는 언제든 자신의 개인정보 열람, 정정, 삭제, 처리 정지를 요청할 수 있으며, 문의처로
            연락하면 지체 없이 처리합니다. 서비스는 만 14세 미만 아동의 정보를 알면서 수집하지
            않습니다.
          </p>
        </section>

        <section>
          <h2>6. 안전성 확보 조치</h2>
          <ul>
            <li>모든 통신은 HTTPS로 암호화합니다.</li>
            <li>비밀번호를 받거나 저장하지 않습니다 (Google 로그인 · 게스트만 지원).</li>
            <li>데이터베이스 접근은 서버에서만 가능하도록 제한합니다.</li>
          </ul>
        </section>

        <section>
          <h2>7. 개인정보 보호책임자 및 문의처</h2>
          <ul>
            <li>운영자: {OPERATOR}</li>
            <li>이메일: {CONTACT_EMAIL}</li>
          </ul>
        </section>

        <section>
          <h2>8. 방침의 변경</h2>
          <p>
            이 방침이 바뀌면 시행일과 함께 이 페이지에 알립니다. 중요한 변경은 서비스 화면에서도
            안내합니다.
          </p>
        </section>

        <p className="legal-back">
          <Link to="/">← 처음 화면으로</Link>
        </p>
      </main>
    </div>
  );
}
