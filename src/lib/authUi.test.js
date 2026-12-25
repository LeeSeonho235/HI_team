import { test } from 'node:test'
import assert from 'node:assert/strict'
import { RETURN_KEY, RETURN_TTL_MS, authErrorText, classifyAuthError, isKakaoInApp, kakaoExternalUrl, loginReturn, parseAuthRedirect, returnJobHash } from './authUi.js'

test('오류를 종류별로 나눈다', () => {
  assert.equal(classifyAuthError({ status: 0, message: 'x' }), 'network_error')
  assert.equal(classifyAuthError({ message: 'TypeError: Failed to fetch' }), 'network_error')
  assert.equal(classifyAuthError({ status: 400, message: 'Invalid login credentials' }), 'bad_credentials')
  assert.equal(classifyAuthError({ code: 'email_not_confirmed', message: 'Email not confirmed' }), 'email_not_confirmed')
  assert.equal(classifyAuthError({ message: 'Unable to validate email address: invalid format' }, 'signup'), 'email_invalid')
  assert.equal(classifyAuthError({ code: 'user_already_exists', message: 'User already registered' }, 'signup'), 'already_registered')
  assert.equal(classifyAuthError({ code: 'weak_password', message: 'Password should be at least 8' }, 'signup'), 'weak_password')
  assert.equal(classifyAuthError({ message: 'Password is too short' }, 'signup'), 'weak_password')
  assert.equal(classifyAuthError({ message: 'Signups not allowed for this instance' }, 'signup'), 'signup_disabled')
  assert.equal(classifyAuthError({ status: 429, message: 'rate' }), 'rate_limited')
  assert.equal(classifyAuthError({ message: '???' }, 'signup'), 'signup_failed')
  assert.equal(classifyAuthError({ message: '???' }, 'oauth'), 'oauth_failed')
  assert.equal(classifyAuthError(null), 'bad_credentials')
})

test('모든 오류 코드는 한국어 문장이고 코드 이름이 그대로 보이지 않는다', () => {
  const codes = ['bad_credentials', 'email_invalid', 'email_not_confirmed', 'already_registered', 'weak_password', 'signup_disabled', 'rate_limited', 'network_error', 'oauth_cancelled', 'oauth_failed', 'signup_failed', 'whatever']
  for (const c of codes) {
    const t = authErrorText(c)
    assert.match(t, /[가-힣]/, c)
    assert.ok(!t.includes(c), c)
  }
  assert.match(authErrorText('weak_password', 10), /10자/)
})

test('구글 로그인 뒤 ?code= 를 읽고 주소에서 지운다', () => {
  const r = parseAuthRedirect('/', '?code=abc123', '')
  assert.equal(r.code, 'abc123')
  assert.equal(r.changed, true)
  assert.equal(r.clean, '/')
  assert.equal(r.error, '')
})

test('다른 검색어와 앱 해시는 남긴다', () => {
  assert.equal(parseAuthRedirect('/app', '?lang=ko&code=zz', '#glossary').clean, '/app?lang=ko#glossary')
  const job = parseAuthRedirect('/', '', '#job=abc&view=edit')
  assert.equal(job.changed, false)
  assert.equal(job.clean, '/#job=abc&view=edit')
  assert.equal(parseAuthRedirect('/', '', '#glossary').changed, false)
})

test('취소·실패 오류를 읽는다', () => {
  assert.equal(parseAuthRedirect('/', '?error=access_denied&error_description=User+denied', '').error, 'oauth_cancelled')
  assert.equal(parseAuthRedirect('/', '?error=server_error&error_code=unexpected_failure', '').error, 'oauth_failed')
  const r = parseAuthRedirect('/', '', '#error=access_denied&error_code=otp_expired')
  assert.equal(r.error, 'oauth_cancelled')
  assert.equal(r.clean, '/')
})

test('예전 방식의 #access_token 해시도 주소에서 지운다 (토큰은 쓰지 않는다)', () => {
  const r = parseAuthRedirect('/', '', '#access_token=SECRET&refresh_token=R&type=signup')
  assert.equal(r.changed, true)
  assert.equal(r.clean, '/')
  assert.ok(!r.clean.includes('SECRET'))
  assert.equal(r.hashTokens, true)
})


// ---------------------------------------------------------------- 로그인 뒤 받은 영상으로 돌아오기
const JOB = 'a'.repeat(32)
const fakeStorage = () => {
  const m = new Map()
  return { m, getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }
}
// 사이트 첫 주소로 돌아온 주소 → 방금 돌아왔는지 (auth.js finishRedirect 와 같은 판단: parseAuthRedirect(...).changed)
const back = (search, hash = '') => parseAuthRedirect('/', search, hash).changed

test('돌아갈 곳은 이 사이트의 영상 번호 형식만 받는다', () => {
  assert.equal(returnJobHash(`#job=${JOB}`), `#job=${JOB}`)
  assert.equal(returnJobHash(`#job=${JOB}&view=edit`), `#job=${JOB}`) // 대본 수정 같은 화면은 떼고 영상만
  for (const bad of ['', '#mypage', '#glossary', `#job=${JOB.toUpperCase()}`, `#job=${JOB}x`, `#job=${JOB}&next=https://evil.example`,
    'https://evil.example/#job=' + JOB, '//evil.example', 'javascript:alert(1)', `#job=${JOB}&view=../../x`, `#job=${'a'.repeat(31)}`, null, 42]) {
    assert.equal(returnJobHash(bad), '', String(bad))
  }
})

test('구글 로그인에 성공하고 돌아오면 남긴 영상을 다시 붙이고 지운다', () => {
  const st = fakeStorage()
  const r = loginReturn(st, () => 1000)
  r.remember(`#job=${JOB}`) // 받은 영상 주소에서 [Google로 계속하기]
  assert.equal(r.take(back('?code=abc'), ''), `#job=${JOB}`)
  assert.equal(st.m.has(RETURN_KEY), false) // 한 번 쓰면 지운다
  assert.equal(r.take(back('?code=abc'), ''), '')
})

test('구글 로그인을 취소·실패하고 돌아와도 다시 붙인다 (이어서 이메일로 로그인하면 그 영상이 열린다)', () => {
  for (const search of ['?error=access_denied&error_code=access_denied', '?error=server_error&error_description=x']) {
    const r = loginReturn(fakeStorage(), () => 1000)
    r.remember(`#job=${JOB}`)
    assert.equal(r.take(back(search), ''), `#job=${JOB}`, search)
  }
  const r = loginReturn(fakeStorage(), () => 1000) // 오류가 #error=… 로 온 경우도 돌아온 것
  r.remember(`#job=${JOB}`)
  assert.equal(r.take(back('', '#error=access_denied'), ''), `#job=${JOB}`)
})

test('가입 인증 메일에서 돌아오면(같은 브라우저의 새 탭) 다시 붙인다', () => {
  const st = fakeStorage() // localStorage 는 탭끼리 같다
  loginReturn(st, () => 1000).remember(`#job=${JOB}`) // 받은 영상 주소에서 가입
  assert.equal(loginReturn(st, () => 1000 + 10 * 60 * 1000).take(back('?code=xyz'), ''), `#job=${JOB}`)
})

test('그냥 첫 화면을 열면 이동하지 않고 남긴 값도 그대로 둔다', () => {
  const st = fakeStorage()
  const r = loginReturn(st, () => 1000)
  r.remember(`#job=${JOB}`)
  assert.equal(back(''), false)
  assert.equal(r.take(back(''), ''), '')
  assert.equal(st.m.has(RETURN_KEY), true)
})

test('이메일 로그인에 성공하면 남긴 값을 지운다 (나중에 구글로 돌아와도 그 영상으로 가지 않는다)', () => {
  const st = fakeStorage()
  const r = loginReturn(st, () => 1000)
  r.remember(`#job=${JOB}`) // 구글을 눌렀다가 취소하고
  r.clear() // auth.js signIn 성공 (주소의 #job 이 그대로라 그 영상이 열린다)
  assert.equal(st.m.has(RETURN_KEY), false)
  assert.equal(r.take(back('?code=abc'), ''), '')
})

test('지금 주소에 해시가 있거나, 1시간이 지났거나, 남긴 값이 망가졌으면 붙이지 않는다', () => {
  const st = fakeStorage()
  let now = 1000
  const r = loginReturn(st, () => now)
  r.remember(`#job=${JOB}`)
  assert.equal(r.take(true, '#mypage'), '')
  assert.equal(st.m.has(RETURN_KEY), false) // 돌아온 김에 지운다
  r.remember(`#job=${JOB}`)
  now += RETURN_TTL_MS
  assert.equal(r.take(true, ''), '')
  for (const raw of ['{', 'null', '"#job=' + JOB + '"', JSON.stringify({ h: 'https://evil.example', t: 1000 }), JSON.stringify({ h: `#job=${JOB}`, t: 'x' }),
    JSON.stringify({ h: `#job=${JOB}`, t: now + 5000 })]) { // 앞으로의 시각(시계를 되돌림)도 버린다
    st.setItem(RETURN_KEY, raw)
    assert.equal(r.take(true, ''), '', raw)
  }
})

test('영상이 아닌 화면에서 로그인을 시작하면 예전에 남긴 값을 지운다', () => {
  const st = fakeStorage()
  const r = loginReturn(st, () => 1000)
  r.remember(`#job=${JOB}`)
  r.remember('') // 다음 사람이 첫 화면에서 구글 로그인
  assert.equal(r.take(true, ''), '')
  r.remember('https://evil.example/#job=' + JOB)
  assert.equal(st.m.has(RETURN_KEY), false)
})

test('저장소를 못 쓰는 브라우저에서도 오류를 내지 않는다', () => {
  const broken = { getItem() { throw new Error('x') }, setItem() { throw new Error('x') }, removeItem() { throw new Error('x') } }
  for (const st of [null, broken]) {
    const r = loginReturn(st)
    r.remember(`#job=${JOB}`)
    r.clear()
    assert.equal(r.take(true, ''), '')
  }
})

// ---------------------------------------------------------------- 카카오톡 안의 브라우저
test('카카오톡 안의 브라우저를 알아본다', () => {
  assert.equal(isKakaoInApp('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 KAKAOTALK 10.4.5'), true)
  assert.equal(isKakaoInApp('Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36;KAKAOTALK 2410450'), true)
  assert.equal(isKakaoInApp('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36'), false)
  assert.equal(isKakaoInApp(undefined), false)
})

test('카카오톡 밖으로 여는 주소는 전체를 encodeURIComponent 로 감싸 #job 이 잘리지 않는다', () => {
  const origin = 'https://edu.example.com'
  const out = kakaoExternalUrl(`${origin}/?code=SECRET#job=${JOB}`, origin)
  assert.ok(out.startsWith('kakaotalk://web/openExternal?url='))
  const param = out.slice('kakaotalk://web/openExternal?url='.length)
  assert.equal(param, encodeURIComponent(`${origin}/#job=${JOB}`))
  assert.ok(param.includes('%23job%3D') && !param.includes('#'))  // # 가 %23 이라 카카오톡이 뒤를 자르지 않는다
  assert.equal(new URL(out.replace('kakaotalk://', 'http://')).searchParams.get('url'), `${origin}/#job=${JOB}`) // 받는 쪽이 풀면 원래 주소
  assert.ok(!out.includes('SECRET')) // 로그인 코드 같은 ?… 는 빼고
  assert.equal(kakaoExternalUrl(`${origin}/#job=${JOB}&view=edit`, origin), `kakaotalk://web/openExternal?url=${encodeURIComponent(`${origin}/#job=${JOB}`)}`)
  assert.equal(kakaoExternalUrl(`${origin}/#mypage`, origin), `kakaotalk://web/openExternal?url=${encodeURIComponent(`${origin}/`)}`)
  assert.equal(kakaoExternalUrl(`https://evil.example/#job=${JOB}`, origin), '') // 다른 사이트는 열지 않는다
  assert.equal(kakaoExternalUrl('javascript:alert(1)', origin), '')
  assert.equal(kakaoExternalUrl('not a url', origin), '')
})
