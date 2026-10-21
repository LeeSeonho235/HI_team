// 실행: npm test  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  computeStages, errorText, failureCode, formatBytes, formatCounts, formatDuration, formatElapsed,
  jobHash, lectureElapsedMs, parseJobHash, validateFile,
} from './format.js'

const ID = 'a'.repeat(32)

test('formatBytes / formatDuration / formatElapsed', () => {
  assert.equal(formatBytes(512), '512B')
  assert.equal(formatBytes(2048), '2.0KB')
  assert.equal(formatBytes(5 * 1024 * 1024), '5.0MB')
  assert.equal(formatBytes(-1), '')
  assert.equal(formatDuration(193.567), '3분 14초')
  assert.equal(formatDuration(45), '45초')
  assert.equal(formatDuration(null), '-')
  assert.equal(formatElapsed(65_000), '1:05')
  assert.equal(formatElapsed(-5), '0:00')
})

test('validateFile uses config limits', () => {
  const config = { max_upload_mb: 30 }
  assert.equal(validateFile(null, config), null)
  assert.equal(validateFile({ name: 'a.PPTX', size: 100 }, config), null)
  assert.match(validateFile({ name: 'a.pdf', size: 100 }, config), /pptx/)
  assert.match(validateFile({ name: 'a.pptx', size: 31 * 1024 * 1024 }, config), /30MB/)
  assert.equal(validateFile({ name: 'a.pptx', size: 30 * 1024 * 1024 }, config), null)
})

test('computeStages always gives four stages in order', () => {
  const empty = computeStages(null)
  assert.deepEqual(empty.map((s) => s.key), ['import', 'scenes', 'script', 'lecture'])
  assert.ok(empty.every((s) => s.state === 'pending' && s.stateLabel === '대기'))
  const job = {
    stages: { import: { state: 'done' }, scenes: { state: 'done' }, script: { state: 'running' }, lecture: { state: 'pending' } },
  }
  assert.deepEqual(computeStages(job).map((s) => s.stateLabel), ['완료', '완료', '진행 중', '대기'])
})

test('scene progress shows only for the running lecture stage', () => {
  const running = { stages: { lecture: { state: 'running' } }, progress: { stage: 'lecture', scene: 3, scene_count: 7 } }
  assert.equal(computeStages(running)[3].sceneText, '3/7')
  const other = { stages: { script: { state: 'running' } }, progress: { stage: 'script', scene: 1, scene_count: 7 } }
  assert.equal(computeStages(other)[3].sceneText, undefined)
  assert.equal(computeStages({ stages: { lecture: { state: 'done' } }, progress: running.progress })[3].sceneText, undefined)
})

test('lectureElapsedMs and failureCode', () => {
  const start = '2026-10-21T00:00:00+00:00'
  const now = Date.parse('2026-10-21T00:01:05+00:00')
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: null } } }, now), null)
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: start } } }, now), 65_000)
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: start, finished_at: '2026-10-21T00:00:10+00:00' } } }, now), 10_000)
  const failed = { stages: { script: { state: 'done' }, lecture: { state: 'failed', error: 'render_failed' } } }
  assert.equal(failureCode(failed), 'render_failed')
  assert.equal(failureCode({ stages: {} }), null)
})

test('errorText, formatCounts, job hash', () => {
  assert.match(errorText('busy'), /다른 작업이 실행 중/)
  assert.equal(errorText('weird_code'), '오류: weird_code')
  assert.equal(formatCounts({ steps: 2, cards: 1 }), 'steps 2, cards 1')
  assert.equal(formatCounts({}), '-')
  assert.equal(parseJobHash(`#job=${ID}`), ID)
  assert.equal(parseJobHash('#job=../etc'), null)
  assert.equal(parseJobHash(''), null)
  assert.equal(jobHash(ID), `#job=${ID}`)
  assert.equal(jobHash(null), '')
})
