import { useEffect, useState } from 'react'
import { MIN_PASSWORD, clearAuthNotice, getAuthNotice, signIn, signInWithGoogle, signOut, signUp } from '../auth'
import { authErrorText, isKakaoInApp, kakaoExternalUrl, returnJobHash } from '../lib/authUi'
import CopyLink from './CopyLink'

const GoogleLogo = () => (
  <svg className="google-logo" width="20" height="20" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
)

// 로그인 화면: Google 로 계속하기(google, 서버 설정에 supabase 주소가 있을 때만) + 이메일·비밀번호. signup(서버의 AUTH_OPEN_SIGNUP)이 켜졌을 때만 가입으로 바꾸는 링크가 보인다.
// forbidden 이면 로그인은 됐지만 허용 목록에 없는 계정이라 안내와 로그아웃만 보여 준다.
// 받은 영상 주소(#job=…)로 들어왔으면 "로그인하면 받은 영상이 바로 열려요" (로그인 뒤 돌아오기: auth.js, docs/visibility/README.md).
// 카카오톡 안의 브라우저에서는 구글이 로그인을 막으므로(403 disallowed_useragent) 안내와 [다른 브라우저로 열기]·[주소 복사]를 보여 주고,
// [Google로 계속하기]는 구글로 가지 않고 다른 브라우저로 연다 (이메일 로그인은 그대로 된다)
// domains(서버의 ALLOWED_EMAIL_DOMAINS)가 있으면 가입 화면에 어느 회사 이메일로 가입하는지 한 줄로 알려 준다 (막는 것은 서버가 한다).
export default function LoginPanel({ forbidden, signup = false, google = false, domains = [] }) {
  const [mode, setMode] = useState('login') // 'login' | 'signup'
  const [confirm, setConfirm] = useState('')
  const [sent, setSent] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(() => (getAuthNotice() ? authErrorText(getAuthNotice()) : '')) // 구글 로그인에서 취소·실패로 돌아온 경우
  const [googleBusy, setGoogleBusy] = useState(false)

  // 구글 화면에서 뒤로가기로 돌아오면(페이지가 되살아나면) 버튼을 다시 누를 수 있게
  useEffect(() => {
    const onShow = (e) => { if (e.persisted) setGoogleBusy(false) }
    window.addEventListener('pageshow', onShow)
    return () => window.removeEventListener('pageshow', onShow)
  }, [])

  const signingUp = signup && mode === 'signup'
  const linkedJob = returnJobHash(window.location.hash) // 받은 영상 주소로 들어왔다 ('' 이 아니면)
  const inKakao = google && isKakaoInApp(navigator.userAgent)
  const here = window.location.origin + window.location.pathname + linkedJob // 다른 브라우저에서 열 주소 (로그인 코드 등 ?… 는 뺀다)
  const kakaoOut = inKakao ? kakaoExternalUrl(window.location.href, window.location.origin) : ''

  function switchMode(next) {
    setMode(next)
    setPassword('')
    setConfirm('')
    setError('')
    clearAuthNotice()
    setSent(false)
  }

  async function googleLogin() {
    if (inKakao) { // 카카오톡 안에서는 구글이 막는다: 다른 브라우저로 이 주소(받은 영상 포함)를 연다
      if (kakaoOut) window.location.href = kakaoOut
      return
    }
    setError('')
    clearAuthNotice()
    setGoogleBusy(true)
    try {
      await signInWithGoogle() // 성공하면 Google 로 넘어간다 (이 화면은 곧 사라진다)
    } catch (err) {
      setError(authErrorText(err.message === 'auth_not_configured' ? 'oauth_failed' : err.message))
      setGoogleBusy(false)
    }
  }

  async function submit(e) {
    e.preventDefault()
    setError('')
    clearAuthNotice()
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) return setError(authErrorText('email_invalid'))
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
      setError(authErrorText(err.message, MIN_PASSWORD))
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
        {linkedJob && <p className="muted login-link-note">이 브라우저에서 인증하면 받은 영상이 바로 열려요. 다른 기기나 앱에서 인증했다면 받은 링크를 다시 열어 주세요.</p>}
        <div className="actions">
          <button type="button" className="primary" onClick={() => switchMode('login')}>로그인 화면으로</button>
        </div>
      </section>
    )
  }
  const busyAny = busy || googleBusy
  return (
    <div className="login-card">
      <div className="login-brand">
        <p className="login-brand-name">교육 영상 스튜디오</p>
        <p className="login-brand-sub">문서나 PPT를 올리면 설명 영상이 만들어져요</p>
      </div>
      {linkedJob && <p className="login-link-hint" role="note">로그인하면 받은 영상이 바로 열려요</p>}
      {inKakao && (
        <div className="login-inapp" role="note" aria-labelledby="login-inapp-title">
          <p id="login-inapp-title" className="login-inapp-title">카카오톡 안에서는 Google 로그인이 막혀요</p>
          <p className="muted login-inapp-text">다른 브라우저(크롬, 사파리 등)로 열거나, 아래에서 이메일로 로그인해 주세요.</p>
          {kakaoOut && <a className="button-link login-inapp-open" href={kakaoOut}>다른 브라우저로 열기</a>}
          <p className="muted login-inapp-text">열리지 않으면 화면 구석의 ⋮ 또는 ··· 메뉴에서 &lsquo;다른 브라우저로 열기&rsquo;를 누르거나, 주소를 복사해 브라우저에 붙여 넣어 주세요.</p>
          <CopyLink url={here} label="주소 복사" doneText="주소를 복사했어요" />
        </div>
      )}
      {google && (
        <>
          <button type="button" className="google-button" onClick={googleLogin} disabled={busyAny}>
            <GoogleLogo />
            <span>{googleBusy ? 'Google로 이동 중…' : 'Google로 계속하기'}</span>
          </button>
          <div className="login-divider" role="separator"><span>또는</span></div>
        </>
      )}
      <form className="login-form" aria-labelledby="login-title" onSubmit={submit} noValidate>
        <h2 id="login-title" className="login-title">{signingUp ? '이메일로 가입하기' : '이메일로 로그인'}</h2>
        {signingUp && domains.length > 0 && <p className="muted login-help">{`회사 이메일(${domains.map((d) => `@${d}`).join(', ')})로 가입해 주세요.`}</p>}
        {signingUp && <p className="muted login-help">{`비밀번호는 ${MIN_PASSWORD}자 이상으로 정해 주세요. 가입 뒤 메일로 인증 링크가 가요.`}</p>}
        <div className="field">
          <label htmlFor="login-email">이메일</label>
          <input id="login-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="login-password">비밀번호</label>
          <input id="login-password" type="password" autoComplete={signingUp ? 'new-password' : 'current-password'} required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {signingUp && (
          <div className="field">
            <label htmlFor="login-confirm">비밀번호 확인</label>
            <input id="login-confirm" type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </div>
        )}
        {error && <p className="error-text login-error" role="alert">{error}</p>}
        <button type="submit" className="primary login-submit" disabled={busyAny || !email || !password || (signingUp && !confirm)}>{busy ? (signingUp ? '가입 중…' : '로그인 중…') : signingUp ? '가입하기' : '로그인'}</button>
        {signup && (
          <button type="button" className="login-switch" disabled={busyAny} onClick={() => switchMode(signingUp ? 'login' : 'signup')}>{signingUp ? '이미 계정이 있어요' : '계정이 없어요 · 가입하기'}</button>
        )}
      </form>
    </div>
  )
}
