// 로그인 (Supabase 이메일 + 비밀번호, Google). 서버가 AUTH_REQUIRED 로 켠 경우에만 쓴다: /api/config 에 auth 가 없으면 이 파일은 아무것도 하지 않는다.
// 가입(signUp)은 config.auth.signup 이 켜졌을 때만 화면이 보여 준다 (서버의 AUTH_OPEN_SIGNUP).
// Google 은 PKCE: signInWithOAuth 로 Google 에 갔다가 현재 사이트 주소(origin)로 ?code=… 를 달고 돌아오면, initAuth 가 그 코드를 세션으로 바꾸고 주소에서 지운다.
// detectSessionInUrl 은 꺼 둔다 (라이브러리가 앱의 #해시 화면 이동과 섞어 건드리지 않게 이 파일이 직접 처리한다).
// 브라우저에는 공개 키(anon)만 온다 (service role 키는 서버에도 없다). 서버에는 access token 만 X-Auth-Token 헤더로 보낸다.
// 받은 영상 주소(#job=…)로 들어와 구글 로그인·가입을 하면 돌아올 때 #job 이 사라지므로, 떠나기 전에 영상 번호만 이 브라우저에 남기고
// 방금 돌아온 경우에만 App 이 다시 붙인다 (lib/authUi.js loginReturn, docs/visibility/README.md). 이메일 로그인은 주소가 그대로라 남긴 값을 지운다.

import { classifyAuthError, loginReturn, parseAuthRedirect } from './lib/authUi'

let client = null
let session = null
let initPromise = null
let notice = '' // 구글 로그인에서 돌아왔는데 실패·취소했을 때 로그인 화면에 보여 줄 오류 코드 (authUi.authErrorText)
const OAUTH_FLAG = 'auth:oauth-pending'
const flagStorage = () => { try { return window.sessionStorage } catch { return null } }
// 가입 인증 메일은 새 탭에서 열리므로 탭마다 따로인 sessionStorage 가 아니라 localStorage (1시간 뒤 버린다)
const returns = loginReturn((() => { try { return window.localStorage } catch { return null } })())
let redirected = false // 이 페이지가 구글 로그인(성공·취소·실패)이나 가입 인증 메일에서 방금 돌아온 주소로 열렸다
const listeners = new Set()

const emit = () => listeners.forEach((fn) => fn(session))

// config.auth = { required, supabase_url, supabase_anon_key, signup? }. 켜졌으면 클라이언트를 만들고 저장된 로그인을 불러온다 (꺼졌으면 라이브러리도 불러오지 않는다)
export function initAuth(authConfig) {
  if (!authConfig || !authConfig.required) return Promise.resolve()
  if (!initPromise) initPromise = doInit(authConfig).catch((e) => { initPromise = null; throw e })
  return initPromise
}

async function doInit(authConfig) {
  if (!authConfig.supabase_url || !authConfig.supabase_anon_key) throw new Error('auth_not_configured')
  const { createClient } = await import('@supabase/supabase-js')
  client = createClient(authConfig.supabase_url, authConfig.supabase_anon_key, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: false, flowType: 'pkce' },
  })
  await finishRedirect()
  const { data } = await client.auth.getSession()
  session = data.session
  client.auth.onAuthStateChange((_event, next) => {
    session = next
    emit()
  })
}

// 돌아온 주소 처리: ?code= 를 세션으로 바꾸고, 코드·토큰·오류를 주소에서 지운다 (앱의 #해시는 그대로). 실패해도 앱은 로그인 화면으로 간다
async function finishRedirect() {
  const loc = window.location
  const r = parseAuthRedirect(loc.pathname, loc.search, loc.hash)
  if (!r.changed) return
  redirected = true
  window.history.replaceState(window.history.state, '', r.clean)
  const store = flagStorage()
  const pending = Boolean(store && store.getItem(OAUTH_FLAG))
  if (store) store.removeItem(OAUTH_FLAG)
  if (r.error) { if (pending) notice = r.error; return }
  if (!r.code) return
  try {
    const { error } = await client.auth.exchangeCodeForSession(r.code)
    if (error && pending) notice = classifyAuthError(error, 'oauth')
  } catch (e) {
    if (pending) notice = classifyAuthError(e, 'oauth')
  }
}

// App 이 initAuth 뒤에 한 번 부른다: 방금 돌아왔고 지금 주소에 해시가 없으면 남긴 '#job=…' (아니면 ''). 꺼낸 값은 지운다
export function takeReturnHash() {
  const h = returns.take(redirected, window.location.hash)
  redirected = false
  return h
}
// 로그아웃·다른 계정으로 바뀌어 화면을 정리할 때 (이전 계정이 연 영상으로 돌아가지 않게)
export const clearReturnHash = () => returns.clear()

export const getAuthNotice = () => notice
export const clearAuthNotice = () => { notice = '' }

export const getSession = () => session
export const sessionEmail = (s = session) => (s && s.user && s.user.email) || ''
export const subscribe = (fn) => {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

// 요청마다 부른다: 만료 직전이면 라이브러리가 새로 받아 준다. 로그인이 꺼져 있으면 null
export async function getAccessToken() {
  if (!client) return null
  const { data } = await client.auth.getSession()
  return (data.session && data.session.access_token) || null
}

// 실패하면 오류 코드(authUi.classifyAuthError)를 message 로 던진다. 틀린 이메일·비밀번호는 어느 쪽이 틀렸는지 알려 주지 않는다
export async function signIn(email, password) {
  if (!client) throw new Error('auth_not_configured')
  let result
  try {
    result = await client.auth.signInWithPassword({ email: email.trim(), password })
  } catch (e) {
    throw new Error(classifyAuthError(e, 'login'))
  }
  if (result.error) throw new Error(classifyAuthError(result.error, 'login'))
  returns.clear() // 이메일 로그인은 주소의 #job 이 그대로 남아 그 영상이 열린다
}

// Google 로그인: 성공하면 브라우저가 Google 로 넘어가고, 로그인 뒤 이 사이트 주소(origin)로 돌아온다 (돌아온 뒤는 initAuth 가 처리)
export async function signInWithGoogle() {
  if (!client) throw new Error('auth_not_configured')
  const store = flagStorage()
  if (store) store.setItem(OAUTH_FLAG, '1')
  returns.remember(window.location.hash) // 영상 주소면 남기고, 아니면 예전에 남긴 값을 지운다
  let result
  try {
    result = await client.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: window.location.origin } })
  } catch (e) {
    if (store) store.removeItem(OAUTH_FLAG)
    throw new Error(classifyAuthError(e, 'oauth'))
  }
  if (result.error) {
    if (store) store.removeItem(OAUTH_FLAG)
    throw new Error(classifyAuthError(result.error, 'oauth'))
  }
}

export const MIN_PASSWORD = 8

// 가입: 인증 메일이 나간다. 이미 가입된 이메일은 Supabase 가 오류 대신 identities 가 빈 사용자를 돌려주므로 그걸로 알아본다. 실패하면 오류 코드를 던진다
export async function signUp(email, password) {
  if (!client) throw new Error('auth_not_configured')
  if (password.length < MIN_PASSWORD) throw new Error('weak_password')
  returns.remember(window.location.hash) // 인증 메일을 이 브라우저에서 열면 그 영상으로 돌아온다
  let result
  try {
    result = await client.auth.signUp({ email: email.trim(), password, options: { emailRedirectTo: window.location.origin } })
  } catch (e) {
    throw new Error(classifyAuthError(e, 'signup'))
  }
  if (result.error) throw new Error(classifyAuthError(result.error, 'signup'))
  const user = result.data && result.data.user
  if (user && Array.isArray(user.identities) && user.identities.length === 0) throw new Error('already_registered')
}

export async function signOut() {
  returns.clear()
  if (client) await client.auth.signOut()
}

// 서버가 401(login_required, invalid_token)을 돌려줬다: 로그인이 만료됐거나 무효다
export function notifyUnauthorized() {
  if (client && session) signOut().catch(() => {})
}
