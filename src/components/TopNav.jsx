import logo from '../assets/lgcns-logo.png'

// 상단 바: 로고 (누르면 업로드 화면으로 돌아간다). 로그인이 켜진 서버에서만 오른쪽에 계정 이메일, 마이페이지, 로그아웃
export default function TopNav({ onNew, user, onMine, onGlossary, onSignOut }) {
  return (
    <header className="top-nav">
      <div className="top-nav-inner">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); onNew() }}>
          <img className="brand-logo" src={logo} alt="LG CNS" />
        </a>
        {user && onGlossary && (
          <button type="button" className="chip top-nav-glossary" onClick={onGlossary}>나만의 용어 사전</button>
        )}
        {user && (
          <nav className="top-nav-user" aria-label="계정">
            <span className="muted top-nav-email">{user}</span>
            <button type="button" className="chip" onClick={onMine}>마이페이지</button>
            <button type="button" className="chip" onClick={onSignOut}>로그아웃</button>
          </nav>
        )}
      </div>
    </header>
  )
}
