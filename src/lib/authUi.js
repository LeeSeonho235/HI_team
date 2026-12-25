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

// ---------------------------------------------------------------- 로그인 뒤 받은 영상으로 돌아오기 (docs/visibility/README.md)
// 구글 로그인과 가입 인증 메일은 사이트 첫 주소(origin)로 돌아와 #job 이 사라진다. 그래서 떠나기 전에 #job=<영상 번호>만 이 브라우저에 남기고,
// 방금 돌아온 경우(주소에 ?code=·?error=·#access_token= 이 있었다)에만 다시 붙인다. 로그인 서비스에 넘기는 돌아올 주소(redirectTo)는 바꾸지 않으므로
// 외부 주소로 보낼 길이 없고, 다시 붙이는 것도 같은 페이지의 해시뿐이다.
export const RETURN_KEY = 'auth:return'
export const RETURN_TTL_MS = 60 * 60 * 1000 // 가입 인증 메일을 열 때까지 기다리는 시간 (지나면 버린다)

// 이 사이트의 영상 주소 형식(#job=<32자리 소문자 16진수>)만 '#job=…' 로, 그 밖(외부 주소, //…, javascript:, 다른 화면)은 ''. 뒤의 &view=… 는 뗀다
export function returnJobHash(hash) {
  const m = /^#job=([0-9a-f]{32})(?:&view=(?:edit|final|outline))?$/.exec(typeof hash === 'string' ? hash : '')
  return m ? `#job=${m[1]}` : ''
}

// storage: localStorage 같은 것 (getItem, setItem, removeItem). null 이거나 못 쓰는 브라우저면 아무것도 하지 않는다. now: 밀리초 시계
export function loginReturn(storage, now = () => Date.now()) {
  const safe = (fn, fallback) => {
    if (!storage) return fallback
    try { return fn() } catch { return fallback }
  }
  const clear = () => safe(() => storage.removeItem(RETURN_KEY))
  return {
    // 구글 로그인·가입을 시작할 때: 지금 주소가 영상이면 남기고, 아니면 지운다 (예전에 남긴 다른 영상이 엉뚱하게 열리지 않게)
    remember(hash) {
      const h = returnJobHash(hash)
      if (!h) return clear()
      return safe(() => storage.setItem(RETURN_KEY, JSON.stringify({ h, t: now() })))
    },
    // 이메일 로그인에 성공했을 때(주소에 #job 이 그대로 있다), 로그아웃·계정이 바뀔 때
    clear,
    // 페이지를 열 때 한 번. 구글 로그인(성공·취소·실패)이나 가입 인증에서 방금 돌아왔으면(redirected) 남긴 값을 꺼내고 지운다.
    // 지금 주소에 이미 해시가 있으면 붙이지 않는다. 그냥 첫 화면을 열었으면 아무것도 하지 않는다 (남긴 값도 그대로, 1시간 뒤 버린다)
    take(redirected, currentHash) {
      if (!redirected) return ''
      const raw = safe(() => storage.getItem(RETURN_KEY), null)
      clear()
      if (currentHash || !raw) return ''
      let v
      try { v = JSON.parse(raw) } catch { return '' }
      if (!v || typeof v !== 'object' || typeof v.t !== 'number') return ''
      const age = now() - v.t
      return age >= 0 && age < RETURN_TTL_MS ? returnJobHash(v.h) : ''
    },
  }
}

// ---------------------------------------------------------------- 카카오톡 안의 브라우저
// 구글은 앱 안에 넣은 브라우저(웹뷰)의 로그인을 403 disallowed_useragent 로 막는다. 카카오톡은 브라우저 이름(User-Agent)에 KAKAOTALK 이 있다
export const isKakaoInApp = (userAgent) => /KAKAOTALK/i.test(typeof userAgent === 'string' ? userAgent : '')

// 카카오톡 밖(기본 브라우저)으로 여는 주소: kakaotalk://web/openExternal?url=<주소> (카카오 공식 문서가 아니라 개발자 커뮤니티에서 쓰는 방법).
// 이 사이트 주소(같은 origin, http·https)만 받고, 경로 + #job=<영상 번호>만 남긴다 (?code= 같은 검색은 뺀다).
// 주소 전체를 encodeURIComponent 로 감싸 # 가 %23 이 되게 한다 (그대로 두면 카카오톡이 # 뒤를 잘라 영상 번호가 사라진다)
export function kakaoExternalUrl(href, origin) {
  let u
  try { u = new URL(href) } catch { return '' }
  if (u.origin !== origin || !/^https?:$/.test(u.protocol)) return ''
  return `kakaotalk://web/openExternal?url=${encodeURIComponent(u.origin + u.pathname + returnJobHash(u.hash))}`
}
