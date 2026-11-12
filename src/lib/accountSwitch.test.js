import { test } from 'node:test'
import assert from 'node:assert/strict'
import { accountKey, clearJobStorage, historyState, isOtherAccountEntry, jobStorageKeys, shouldResetForAccount } from './accountSwitch.js'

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
