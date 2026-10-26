import logo from '../assets/lgcns-logo.png'

// 상단 바: 로고 (누르면 업로드 화면으로 돌아간다)
export default function TopNav({ onNew }) {
  return (
    <header className="top-nav">
      <div className="top-nav-inner">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); onNew() }}>
          <img className="brand-logo" src={logo} alt="LG CNS" />
        </a>
      </div>
    </header>
  )
}
