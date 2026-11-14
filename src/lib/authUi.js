// 로그인 화면의 순수 함수 (React·브라우저 없음). 테스트: authUi.test.js (node --test)
// 오류 분류, 쉬운 한국어 문구, 구글 로그인에서 돌아온 주소(?code=…, ?error=…, #access_token=…) 읽기·정리

// Supabase 오류 → 코드. error: { message, status, code } 모양 (없는 칸은 비어 있어도 된다)
export function classifyAuthError(error, kind = 'login') {
  const msg = String((error && error.message) || '')
  const code = String((error && error.code) || '')
  const status = error && error.status
  if (status === 0 || /fetch|network|failed to load/i.test(msg)) return 'network_error'
  if (code === 'user_already_exists' || /already (been )?registered|already exists/i.test(msg)) return 'already_registered'
  if (code === 'email_not_confirmed' || /not confirmed/i.test(msg)) return 'email_not_confirmed'
  if (code === 'weak_password' || (kind === 'signup' && /password/i.test(msg))) return 'weak_password'
  if (code === 'validation_failed' || /invalid format|valid email|email address .*invalid/i.test(msg)) return 'email_invalid'
  if (code === 'signup_disabled' || /signups? (not allowed|disabled)/i.test(msg)) return 'signup_disabled'
  if (code === 'over_request_rate_limit' || code === 'over_email_send_rate_limit' || status === 429) return 'rate_limited'
  if (kind === 'login') return 'bad_credentials'
  if (kind === 'oauth') return 'oauth_failed'
  return 'signup_failed'
}

export function authErrorText(code, minPassword = 8) {
  switch (code) {
    case 'bad_credentials': return '이메일이나 비밀번호가 맞지 않아요. 다시 확인해 주세요'
    case 'email_invalid': return '이메일 주소 형식이 맞지 않아요. 예: name@example.com'
    case 'email_not_confirmed': return '아직 이메일 인증이 끝나지 않았어요. 메일의 인증 링크를 눌러 주세요'
    case 'already_registered': return '이미 가입된 이메일이에요. 로그인해 주세요'
    case 'weak_password': return `비밀번호가 너무 약해요. ${minPassword}자 이상으로 바꿔 주세요`
    case 'signup_disabled': return '지금은 새로 가입할 수 없어요. 관리자에게 알려 주세요'
    case 'rate_limited': return '시도가 너무 많아요. 잠시 뒤에 다시 해 주세요'
    case 'network_error': return '인터넷 연결을 확인하고 다시 시도해 주세요'
    case 'oauth_cancelled': return 'Google 로그인을 취소했어요'
    case 'oauth_failed': return 'Google 로그인에 실패했어요. 잠시 뒤 다시 시도해 주세요'
    case 'signup_failed': return '가입하지 못했어요. 잠시 뒤 다시 시도해 주세요'
    default: return '로그인하지 못했어요. 잠시 뒤 다시 시도해 주세요'
  }
}

// 구글 로그인에서 돌아온 주소를 읽는다. 앱 자신의 #주소(#glossary, #job=…)는 건드리지 않는다.
// 돌려주는 값: { code, error, changed, clean, hashTokens }
//  code: PKCE 교환용 코드, error: 'oauth_cancelled' | 'oauth_failed' | '', clean: 토큰·코드를 지운 경로+검색+해시
const QUERY_KEYS = ['code', 'error', 'error_code', 'error_description']

export function parseAuthRedirect(pathname, search = '', hash = '') {
  const q = new URLSearchParams(search)
  const hashBody = hash.startsWith('#') ? hash.slice(1) : hash
  const hashIsAuth = /(^|&)(access_token|error|error_description)=/.test(hashBody)
  const h = hashIsAuth ? new URLSearchParams(hashBody) : null
  const code = q.get('code') || ''
  const errorRaw = q.get('error') || (h && h.get('error')) || ''
  const errorCode = q.get('error_code') || (h && h.get('error_code')) || ''
  const hasQuery = QUERY_KEYS.some((k) => q.has(k))
  QUERY_KEYS.forEach((k) => q.delete(k))
  const rest = q.toString()
  const error = errorRaw ? (errorRaw === 'access_denied' || errorCode === 'access_denied' ? 'oauth_cancelled' : 'oauth_failed') : ''
  return {
    code,
    error,
    changed: hasQuery || hashIsAuth,
    clean: pathname + (rest ? `?${rest}` : '') + (hashIsAuth ? '' : hash),
    hashTokens: Boolean(h && h.get('access_token')),
  }
}
