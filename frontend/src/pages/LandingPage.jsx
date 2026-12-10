import { useNavigate } from 'react-router-dom';
import Landing from '../components/Landing';

export default function LandingPage({ user, onGuestLogin }) {
  const navigate = useNavigate();
  // 이미 로그인했다면 바로 문제 선택으로, 아니면 게스트로 로그인한 뒤 이동한다.
  const startAsGuest = async () => {
    if (!user) await onGuestLogin();
    navigate('/problems');
  };
  return <Landing onGuestStart={startAsGuest} onStart={() => navigate('/problems')} />;
}
