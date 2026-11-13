import { test } from 'node:test'
import assert from 'node:assert/strict'
import { authErrorText, classifyAuthError, parseAuthRedirect } from './authUi.js'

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
