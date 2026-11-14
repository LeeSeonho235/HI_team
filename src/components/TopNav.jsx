import logo from '../assets/lgcns-logo.png'

// 상단 바: 로고 (누르면 업로드 화면으로 돌아간다). 로그인이 켜진 서버에서만 오른쪽에 [나만의 용어 사전] [마이페이지] [로그아웃] (계정 이메일은 보이지 않는다)
export default function TopNav({ onNew, user, onMine, onGlossary, onSignOut }) {
  return (
    <header className="top-nav">
      <div className="top-nav-inner">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); onNew() }}>
          <img className="brand-logo" src={logo} alt="LG CNS" />
        </a>
        {user && (
          <nav className="top-nav-user" aria-label="계정">
            {onGlossary && <button type="button" className="chip" onClick={onGlossary}>나만의 용어 사전</button>}
            <button type="button" className="chip" onClick={onMine}>마이페이지</button>
            <button type="button" className="chip" onClick={onSignOut}>로그아웃</button>
          </nav>
        )}
      </div>
    </header>
  )
}
