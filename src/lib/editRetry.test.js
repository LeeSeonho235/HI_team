import test from 'node:test'
import assert from 'node:assert/strict'
import { retryOnBusy, BUSY_RETRY_MAX } from './editRetry.js'

const busy = () => Object.assign(new Error('x'), { code: 'edit_busy' })
const noWait = { sleep: async () => {} }

test('첫 시도가 되면 그대로 돌려준다', async () => {
  let n = 0
  assert.equal(await retryOnBusy(async () => { n++; return 'ok' }, noWait), 'ok')
  assert.equal(n, 1)
})

test('edit_busy 가 두어 번 나다 풀리면 통과한다', async () => {
  let n = 0
  const waits = []
  const r = await retryOnBusy(async () => { if (++n < 3) throw busy(); return 'ok' }, { sleep: async (ms) => { waits.push(ms) } })
  assert.equal(r, 'ok')
  assert.equal(n, 3)
  assert.ok(waits.length === 2 && waits.every((ms) => ms >= 500 && ms <= 1000), '0.5~1초 간격')
})

test('계속 edit_busy 면 처음 1번 + 5번 다시 시도한 뒤 오류를 그대로 던진다', async () => {
  let n = 0
  await assert.rejects(retryOnBusy(async () => { n++; throw busy() }, noWait), (e) => e.code === 'edit_busy')
  assert.equal(n, 1 + BUSY_RETRY_MAX)
})

test('edit_busy 가 아닌 오류는 다시 시도하지 않는다', async () => {
  let n = 0
  await assert.rejects(retryOnBusy(async () => { n++; throw Object.assign(new Error('x'), { code: 'script_invalid' }) }, noWait), (e) => e.code === 'script_invalid')
  assert.equal(n, 1)
})

test('화면이 닫히면 기다린 뒤 더 시도하지 않는다', async () => {
  let n = 0
  await assert.rejects(retryOnBusy(async () => { n++; throw busy() }, { ...noWait, shouldStop: () => true }), (e) => e.code === 'edit_busy')
  assert.equal(n, 1)
})
