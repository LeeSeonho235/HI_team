import logo from '../assets/lgcns-logo.png'

// 상단 바: 로고, 오른쪽에 "새 강의 만들기" (업로드 화면으로 돌아간다)
export default function TopNav({ onNew }) {
  return (
    <header className="top-nav">
      <div className="top-nav-inner">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); onNew() }}>
          <img className="brand-logo" src={logo} alt="LG CNS" />
        </a>
        <button type="button" className="primary" onClick={onNew}>
          <span aria-hidden="true">+</span>
          <span className="nav-cta-label"> 새 강의 만들기</span>
        </button>
      </div>
    </header>
  )
}
