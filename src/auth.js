// 로그인 (Supabase 이메일 + 비밀번호). 서버가 AUTH_REQUIRED 로 켠 경우에만 쓴다: /api/config 에 auth 가 없으면 이 파일은 아무것도 하지 않는다.
// 가입(signUp)은 config.auth.signup 이 켜졌을 때만 화면이 보여 준다 (서버의 AUTH_OPEN_SIGNUP). 구글 로그인은 다음 단계.
// 브라우저에는 공개 키(anon)만 온다 (service role 키는 서버에도 없다). 서버에는 access token 만 X-Auth-Token 헤더로 보낸다.

let client = null
let session = null
const listeners = new Set()

const emit = () => listeners.forEach((fn) => fn(session))

// config.auth = { required, supabase_url, supabase_anon_key, signup? }. 켜졌으면 클라이언트를 만들고 저장된 로그인을 불러온다 (꺼졌으면 라이브러리도 불러오지 않는다)
export async function initAuth(authConfig) {
  if (!authConfig || !authConfig.required || client) return
  if (!authConfig.supabase_url || !authConfig.supabase_anon_key) throw new Error('auth_not_configured')
  const { createClient } = await import('@supabase/supabase-js')
  client = createClient(authConfig.supabase_url, authConfig.supabase_anon_key, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: false },
  })
  const { data } = await client.auth.getSession()
  session = data.session
  client.auth.onAuthStateChange((_event, next) => {
    session = next
    emit()
  })
}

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

// 실패하면 문구를 던진다 (맞는지 틀린지 이메일과 비밀번호 중 무엇이 틀렸는지는 알려 주지 않는다)
export async function signIn(email, password) {
  if (!client) throw new Error('auth_not_configured')
  const { error } = await client.auth.signInWithPassword({ email: email.trim(), password })
  if (error) throw new Error(error.status === 0 || /fetch|network/i.test(error.message || '') ? 'network_error' : 'bad_credentials')
}

export const MIN_PASSWORD = 8

// 가입: 인증 메일이 나간다. 이미 가입된 이메일도 같은 결과로 보인다 (Supabase 가 계정 존재를 숨긴다). 실패하면 문구를 던진다
export async function signUp(email, password) {
  if (!client) throw new Error('auth_not_configured')
  if (password.length < MIN_PASSWORD) throw new Error('weak_password')
  const { error } = await client.auth.signUp({ email: email.trim(), password, options: { emailRedirectTo: window.location.origin } })
  if (error) {
    if (error.status === 0 || /fetch|network/i.test(error.message || '')) throw new Error('network_error')
    throw new Error(/password/i.test(error.message || '') ? 'weak_password' : 'signup_failed')
  }
}

export async function signOut() {
  if (client) await client.auth.signOut()
}

// 서버가 401(login_required, invalid_token)을 돌려줬다: 로그인이 만료됐거나 무효다
export function notifyUnauthorized() {
  if (client && session) signOut().catch(() => {})
}
