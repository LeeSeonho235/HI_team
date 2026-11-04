import { useState } from 'react'
import { signIn, signOut } from '../auth'
import { errorText } from '../lib/format'

// 로그인 화면: 이메일 + 비밀번호. 가입 버튼은 없다 (계정은 관리자가 만든다).
// forbidden 이면 로그인은 됐지만 허용 목록에 없는 계정이라 안내와 로그아웃만 보여 준다.
export default function LoginPanel({ forbidden }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await signIn(email, password)
    } catch (err) {
      setError(err.message === 'network_error' ? errorText('network_error') : '이메일이나 비밀번호가 맞지 않아요')
    } finally {
      setBusy(false)
    }
  }

  if (forbidden) {
    return (
      <section className="panel login-panel" aria-labelledby="login-title">
        <h2 id="login-title" className="panel-title">사용할 수 없는 계정이에요</h2>
        <p className="muted">이 계정은 아직 사용 허가를 받지 못했어요. 관리자에게 알려 주세요.</p>
        <div className="actions">
          <button type="button" className="primary" onClick={() => signOut()}>다른 계정으로 로그인</button>
        </div>
      </section>
    )
  }
  return (
    <form className="panel login-panel" aria-labelledby="login-title" onSubmit={submit}>
      <h2 id="login-title" className="panel-title">로그인</h2>
      <p className="muted">관리자가 만들어 준 계정으로 로그인해 주세요.</p>
      <div className="field">
        <label htmlFor="login-email">이메일</label>
        <input id="login-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="login-password">비밀번호</label>
        <input id="login-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      </div>
      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !email || !password}>{busy ? '로그인 중…' : '로그인'}</button>
      </div>
    </form>
  )
}
