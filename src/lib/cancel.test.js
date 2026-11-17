import assert from 'node:assert/strict'
import test from 'node:test'
import { BUSY_RETRY_TEXT, errorText, failureCode, knownErrorText, submitErrorText } from './format.js'

test('취소한 작업은 취소했어요로 보인다', () => {
  const job = { state: 'failed', stages: { script: { state: 'done' }, lecture: { state: 'failed', error: 'cancelled' } } }
  assert.equal(failureCode(job), 'cancelled')
  assert.equal(errorText('cancelled'), '취소했어요')
  assert.equal(knownErrorText('cancelled'), '취소했어요')
  assert.match(errorText('not_cancellable'), /취소할 수 없어요/)
})

test('만들기·승인이 busy 로 거절되면 끝나면 다시 누르라고 안내한다 (다른 작업의 내용은 없다)', () => {
  assert.equal(BUSY_RETRY_TEXT, '다른 작업이 만드는 중이에요. 끝나면 다시 눌러 주세요')
  assert.equal(submitErrorText('busy'), BUSY_RETRY_TEXT)
  assert.equal(submitErrorText('bad_extension'), errorText('bad_extension'))
  assert.doesNotMatch(BUSY_RETRY_TEXT, /[0-9a-f]{8}/)
})

test('제목 저장 실패 문구', () => {
  assert.match(errorText('bad_name'), /제목을 입력/)
  assert.match(errorText('not_renamable'), /제목을 바꿀 수 없어요/)
})

test('작업 지우기 실패 문구', () => {
  assert.match(errorText('not_deletable'), /지울 수 없어요/)
  assert.match(errorText('not_deletable'), /다시 눌러/)
})
