import { useRef, useState } from 'react'
import logo from '../assets/lgcns-logo.png'

// 상단 바: 로고 (누르면 업로드 화면으로 돌아간다). 로그인이 켜진 서버에서만 오른쪽에 [나만의 용어 사전] [사용량](관리자만) [마이페이지] [로그아웃] (계정 이메일은 보이지 않는다)
// ready: 로그인 확인이 끝났다 (오른쪽 버튼을 그릴지 정해짐). 로고와 버튼은 그때까지 감춰 두었다가, 화면을 연 때부터 1.2초가 되는 순간
// (이미 지났으면 바로) 함께 서서히 나타난다. 버튼이 로그인 확인 뒤에야 그려져 로고만 먼저 뜨던 것을 맞춘다 (styles.css nav-in)
const NAV_IN_AT_MS = 1200
export default function TopNav({ onNew, user, onMine, onGlossary, onUsage, onSignOut, ready = true }) {
  const mountedAt = useRef(typeof performance !== 'undefined' ? performance.now() : 0)
  const [delay, setDelay] = useState(null) // 나타나기까지 남은 ms (로그인 확인이 끝난 순간 한 번 정한다)
  if (ready && delay === null) {
    const now = typeof performance !== 'undefined' ? performance.now() : mountedAt.current
    setDelay(Math.max(0, NAV_IN_AT_MS - (now - mountedAt.current)))
  }
  return (
    <header className="top-nav" data-nav={delay === null ? 'wait' : 'in'} style={delay === null ? undefined : { '--nav-delay': `${delay}ms` }}>
      <div className="top-nav-inner">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); onNew() }}>
          <img className="brand-logo" src={logo} alt="LG CNS" />
        </a>
        {user && (
          <nav className="top-nav-user" aria-label="계정">
            {onGlossary && <button type="button" className="chip" onClick={onGlossary}>나만의 용어 사전</button>}
            {onUsage && <button type="button" className="chip" onClick={onUsage}>사용량</button>}
            <button type="button" className="chip" onClick={onMine}>마이페이지</button>
            <button type="button" className="chip" onClick={onSignOut}>로그아웃</button>
          </nav>
        )}
      </div>
    </header>
  )
}
