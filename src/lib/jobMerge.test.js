import assert from 'node:assert/strict'
import test from 'node:test'
import { isRebuilding, mergeJob } from './jobMerge.js'

const done = { job_id: 'a', state: 'done', result: { video: '/v.mp4' } }
const rebuilding = { job_id: 'a', state: 'running', edit: { state: 'running', scene: 2, error: null } }

test('장면 다시 만들기 중인 응답은 결과 화면을 유지한다 (이미 있던 결과를 남김)', () => {
  assert.equal(isRebuilding(rebuilding), true)
  assert.deepEqual(mergeJob(done, rebuilding), { ...rebuilding, state: 'done', result: done.result })
})

test('그 밖에는 새 응답 그대로', () => {
  assert.equal(mergeJob(null, rebuilding), rebuilding) // 새로고침: 결과를 모른다 → 진행 화면 (취소 버튼 없이)
  assert.equal(mergeJob({ job_id: 'b', state: 'done', result: {} }, rebuilding), rebuilding) // 다른 작업
  const running = { job_id: 'a', state: 'running' } // 처음 만드는 중 (edit 없음)
  assert.equal(isRebuilding(running), false)
  assert.equal(mergeJob(done, running), running)
  const finished = { job_id: 'a', state: 'done', result: { video: '/v2.mp4' }, edit: { state: 'done' } }
  assert.equal(mergeJob(done, finished), finished) // 다 만들면 새 결과
  const failedEdit = { job_id: 'a', state: 'done', result: done.result, edit: { state: 'failed', error: 'x' } }
  assert.equal(mergeJob(done, failedEdit), failedEdit)
})
