import { useState } from 'react'
import { MIN_PASSWORD, signIn, signOut, signUp } from '../auth'
import { errorText } from '../lib/format'

// 로그인 화면: 이메일 + 비밀번호. signup(서버의 AUTH_OPEN_SIGNUP)이 켜졌을 때만 가입으로 바꾸는 링크가 보인다.
// forbidden 이면 로그인은 됐지만 허용 목록에 없는 계정이라 안내와 로그아웃만 보여 준다.
export default function LoginPanel({ forbidden, signup = false }) {
  const [mode, setMode] = useState('login') // 'login' | 'signup'
  const [confirm, setConfirm] = useState('')
  const [sent, setSent] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const signingUp = signup && mode === 'signup'

  function switchMode(next) {
    setMode(next)
    setPassword('')
    setConfirm('')
    setError('')
    setSent(false)
  }

  async function submit(e) {
    e.preventDefault()
    setError('')
    if (signingUp) {
      if (password.length < MIN_PASSWORD) return setError(`비밀번호는 ${MIN_PASSWORD}자 이상이어야 해요`)
      if (password !== confirm) return setError('비밀번호 확인이 맞지 않아요')
    }
    setBusy(true)
    try {
      if (signingUp) {
        await signUp(email, password)
        setSent(true)
      } else {
        await signIn(email, password)
      }
    } catch (err) {
      if (err.message === 'network_error') setError(errorText('network_error'))
      else if (err.message === 'weak_password') setError(`비밀번호가 너무 약해요. ${MIN_PASSWORD}자 이상으로 바꿔 주세요`)
      else setError(signingUp ? '가입하지 못했어요. 잠시 뒤 다시 시도해 주세요' : '이메일이나 비밀번호가 맞지 않아요')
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
  if (sent) {
    return (
      <section className="panel login-panel" aria-labelledby="login-title">
        <h2 id="login-title" className="panel-title">메일을 확인해 주세요</h2>
        <p className="muted">메일의 인증 링크를 눌러 주세요. 인증이 끝나면 이 화면에서 로그인할 수 있어요.</p>
        <div className="actions">
          <button type="button" className="primary" onClick={() => switchMode('login')}>로그인 화면으로</button>
        </div>
      </section>
    )
  }
  return (
    <form className="panel login-panel" aria-labelledby="login-title" onSubmit={submit}>
      <h2 id="login-title" className="panel-title">{signingUp ? '가입하기' : '로그인'}</h2>
      <p className="muted">{signingUp ? `이메일과 비밀번호(${MIN_PASSWORD}자 이상)로 가입해요. 가입 뒤 메일로 인증 링크가 가요.` : signup ? '계정으로 로그인해 주세요.' : '관리자가 만들어 준 계정으로 로그인해 주세요.'}</p>
      <div className="field">
        <label htmlFor="login-email">이메일</label>
        <input id="login-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="login-password">비밀번호</label>
        <input id="login-password" type="password" autoComplete={signingUp ? 'new-password' : 'current-password'} required minLength={signingUp ? MIN_PASSWORD : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
      </div>
      {signingUp && (
        <div className="field">
          <label htmlFor="login-confirm">비밀번호 확인</label>
          <input id="login-confirm" type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
      )}
      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !email || !password || (signingUp && !confirm)}>{busy ? (signingUp ? '가입 중…' : '로그인 중…') : signingUp ? '가입하기' : '로그인'}</button>
        {signup && (
          <button type="button" onClick={() => switchMode(signingUp ? 'login' : 'signup')}>{signingUp ? '이미 계정이 있어요' : '가입하기'}</button>
        )}
      </div>
    </form>
  )
}
