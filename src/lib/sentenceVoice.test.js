// 실행: npm test  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import { changedLines } from './sceneScript.js'
import { speakerState, voiceKey } from './sentenceVoice.js'

const saved = '하나예요. {{e1}}둘이에요. 셋이에요.'

test('changedLines: 고친·새 문장(script 쪽)과 고치기 전·지운 문장 수(saved 쪽)', () => {
  assert.deepEqual(changedLines(saved, saved), { added: [], removed: 0 })
  assert.deepEqual(changedLines(undefined, saved), { added: [], removed: 0 })
  const r = changedLines('하나라요. {{e1}}둘이에요. 셋이에요. 넷이에요.', saved)
  assert.deepEqual(r.added.map((l) => l.text), ['하나라요.', '넷이에요.'])
  assert.equal(r.removed, 1)
  assert.equal(changedLines('하나예요. {{e1}}둘이에요.', saved).removed, 1) // 지우기만
})

test('voiceKey: 공백만 정리', () => {
  assert.equal(voiceKey('  하나   라요.\n'), '하나 라요.')
  assert.equal(voiceKey(undefined), '')
})

test('speakerState: 기본 → 만드는 중 → 재생 중 ⇄ 일시정지 (다른 줄은 기본)', () => {
  const base = { id: 'say:새 말.', loading: null, playing: null, paused: null }
  assert.equal(speakerState(base), 'idle')
  assert.equal(speakerState({ ...base, loading: 'say:새 말.' }), 'loading')
  assert.equal(speakerState({ ...base, playing: 'say:새 말.' }), 'playing')
  assert.equal(speakerState({ ...base, paused: 'say:새 말.' }), 'paused')
  assert.equal(speakerState({ ...base, playing: 'say:다른 말.' }), 'idle')
})
