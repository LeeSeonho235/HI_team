import { test } from 'node:test'
import assert from 'node:assert/strict'
import { accountKey, clearJobStorage, closeAction, formBackAction, historyState, isOtherAccountEntry, jobStorageKeys, mustAskLeave, shouldResetForAccount } from './accountSwitch.js'

test('accountKey: 로그인한 계정 id, 없으면 null', () => {
  assert.equal(accountKey({ user: { id: 'u1' } }), 'u1')
  assert.equal(accountKey(null), null)
  assert.equal(accountKey({}), null)
})

test('shouldResetForAccount: 로그아웃·계정 전환만 정리', () => {
  assert.equal(shouldResetForAccount('u1', null), true) // 로그아웃·만료
  assert.equal(shouldResetForAccount('u1', 'u2'), true) // 다른 계정
  assert.equal(shouldResetForAccount('u1', 'u1'), false) // 토큰 새로 받기
  assert.equal(shouldResetForAccount(null, 'u1'), false) // 로그아웃 상태에서 로그인: 열려던 #job 은 그대로
  assert.equal(shouldResetForAccount(undefined, 'u1'), false) // 처음 불러오기
  assert.equal(shouldResetForAccount(undefined, null), false)
})

test('historyState / isOtherAccountEntry', () => {
  assert.deepEqual(historyState('u1', true), { pushed: true, acct: 'u1' })
  assert.deepEqual(historyState(null), { acct: null })
  assert.equal(isOtherAccountEntry({ pushed: true, acct: 'u1' }, 'u2'), true)
  assert.equal(isOtherAccountEntry({ pushed: true, acct: 'u1' }, null), true) // 로그아웃 뒤 뒤로가기
  assert.equal(isOtherAccountEntry({ acct: null }, 'u1'), true) // 로그아웃 상태 기록 → 로그인 뒤
  assert.equal(isOtherAccountEntry({ acct: 'u1' }, 'u1'), false)
  assert.equal(isOtherAccountEntry({ pushed: true }, 'u1'), false) // 표시 없는 예전 기록
  assert.equal(isOtherAccountEntry(null, 'u1'), false) // 첫 기록
})

test('jobStorageKeys / clearJobStorage: 작업별 기록만 지운다', () => {
  const id = 'a'.repeat(32)
  assert.deepEqual(jobStorageKeys([`title:${id}`, `docForm:${id}`, 'video:rate', 'pron-panel-open', 'sb-x-auth-token', null]), [`title:${id}`, `docForm:${id}`])
  const data = new Map([[`title:${id}`, 't'], [`docForm:${id}`, '{}'], ['video:rate', '1.5'], ['pron-panel-open', '1']])
  const storage = {
    get length() { return data.size },
    key: (i) => [...data.keys()][i] ?? null,
    removeItem: (k) => data.delete(k),
  }
  clearJobStorage(storage)
  assert.deepEqual([...data.keys()], ['video:rate', 'pron-panel-open'])
  assert.doesNotThrow(() => clearJobStorage(null))
})

// 방문 기록 흉내: pushState / replaceState / back 만 있는 배열. 목차 수정·[돌아가기]가 기록을 어떻게 쌓고 되돌리는지 본다
function fakeHistory(first) {
  const stack = [first]
  let at = 0
  return {
    get state() { return stack[at].state },
    get url() { return stack[at].url },
    get length() { return stack.length },
    push(state, url) { stack.splice(at + 1); stack.push({ state, url }); at += 1 },
    replace(state, url) { stack[at] = { state, url } },
    back() { if (at > 0) at -= 1 },
  }
}
const JOB = '#job=' + 'a'.repeat(32)

test('historyState: from 은 쌓은 기록에만, 없으면 예전 모양 그대로', () => {
  assert.deepEqual(historyState('u1', true, ''), { pushed: true, acct: 'u1', from: '' })
  assert.deepEqual(historyState('u1', true, '#mypage'), { pushed: true, acct: 'u1', from: '#mypage' })
  assert.deepEqual(historyState('u1', false, ''), { acct: 'u1' })
})

test('목차 수정: 기록을 한 칸 쌓고 [취소]·뒤로가기는 한 칸 되돌린다', () => {
  const h = fakeHistory({ state: { acct: null }, url: '' })
  h.push(historyState(null, true, ''), JOB) // 목차 확인 (만들기 → 진행 → 목차 확인)
  h.push(historyState(null, true), `${JOB}&view=outline`) // 연필: 목차 수정
  assert.equal(closeAction(h.state), 'back')
  h.back() // [취소] = 브라우저 뒤로가기
  assert.equal(h.url, JOB) // 첫 화면이 아니라 목차 확인
})

test('목차 수정: 주소로 바로 들어온 기록(쌓은 표시 없음)은 되돌리지 않고 바꿔 쓴다', () => {
  assert.equal(closeAction({ acct: null }), 'replace')
  assert.equal(closeAction(null), 'replace')
})

test('목차 확인 [돌아가기]: 첫 화면에서 온 기록이면 되돌려 순환이 없다', () => {
  const h = fakeHistory({ state: { acct: null }, url: '' })
  h.push(historyState(null, true, ''), JOB)
  assert.equal(formBackAction(h.state), 'back')
  h.back()
  assert.equal(h.url, '')
  h.back() // 뒤로가기를 더 눌러도 목차 확인으로 돌아오지 않는다 (더 갈 곳이 없다)
  assert.equal(h.url, '')
  assert.equal(h.length, 2)
})

test('목차 확인 [돌아가기]: 마이페이지에서 열었으면 마이페이지로 되돌린다 (순환 없음)', () => {
  const h = fakeHistory({ state: { acct: null }, url: '' })
  h.push(historyState(null, true), '#mypage')
  h.push(historyState(null, true, '#mypage'), JOB)
  assert.equal(formBackAction(h.state), 'back')
  h.back()
  assert.equal(h.url, '#mypage')
})

test('목차 확인 [돌아가기]: 갤러리(첫 화면 주소 위)에서 열었으면 갤러리로 되돌린다', () => {
  const h = fakeHistory({ state: { acct: null }, url: '' })
  h.push(historyState(null, true, ''), JOB) // 갤러리 카드 → 작업: from 은 첫 화면 ''
  assert.equal(formBackAction(h.state), 'back')
  h.back()
  assert.equal(h.url, '')
})

test('목차 확인 [돌아가기]: 주소로 바로 들어왔거나 직전 화면을 모르면 바꿔 쓴다', () => {
  assert.equal(formBackAction({ pushed: true, acct: null }), 'replace') // from 표시 없는 예전 기록
  assert.equal(formBackAction({ pushed: true, acct: null, from: JOB }), 'replace')
  assert.equal(formBackAction({ acct: null }), 'replace')
  assert.equal(formBackAction(null), 'replace')
})

test('mustAskLeave: 고친 게 있고 다른 화면으로 갈 때만 묻는다', () => {
  assert.equal(mustAskLeave(true, false, null, 'outline'), true) // 목차 수정 → 목차 확인
  assert.equal(mustAskLeave(true, false, 'final', 'edit'), true)
  assert.equal(mustAskLeave(false, false, null, 'outline'), false) // 고친 게 없다
  assert.equal(mustAskLeave(true, true, null, 'outline'), false) // 버리고 나가기로 했다
  assert.equal(mustAskLeave(true, false, 'outline', 'outline'), false) // 같은 화면
  assert.equal(mustAskLeave(true, false, undefined, null), false)
})
