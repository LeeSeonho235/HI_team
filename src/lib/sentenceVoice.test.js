// 실행: npm test  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import { changedLines, sentenceTimeline } from './sceneScript.js'
import { appliedScript, applyKey, editStage, editSummary, originalSpan, speakerState, voiceKey } from './sentenceVoice.js'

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

test('originalSpan: 서버 문장 시각에서 같은 글의 몇 번째로, 없으면 저장된 대본 어림으로', () => {
  const lines = sentenceTimeline('같아요. {{e1}}다른 말. 같아요.', 9, [{ t: 3 }])
  const server = [{ text: '같아요.', start: 0, end: 1.5 }, { text: '다른 말.', start: 1.6, end: 3 }, { text: '같아요.', start: 3.2, end: 4 }]
  assert.deepEqual(originalSpan(lines, 0, [], server), { start: 0, end: 1.5 })
  assert.deepEqual(originalSpan(lines, 2, [], server), { start: 3.2, end: 4 }) // 같은 글의 두 번째
  const spaced = [{ text: '같아요.', start: 0, end: 1 }, { text: '다른  말.', start: 1, end: 2 }]
  assert.deepEqual(originalSpan(lines, 1, [], spaced), { start: 1, end: 2 }) // 마커 자리 공백 차이는 무시
  const base = sentenceTimeline('같아요. {{e1}}다른 말. 같아요.', 9, [{ t: 3 }])
  assert.deepEqual(originalSpan(lines, 1, base, []), { start: base[1].start, end: base[1].end }) // 서버 시각 없음
  assert.equal(originalSpan(lines, 1, [], []), null)
  assert.equal(originalSpan(lines, 5, base, server), null)
  assert.deepEqual(originalSpan(lines, 0, base, [{ text: '같아요.', start: 2, end: 2 }]), { start: base[0].start, end: base[0].end }) // 길이 0 은 버린다
})

test('editStage: 미리 듣기 → 들어봄 → 수정됨 (반영은 씬마다)', () => {
  const heard = new Set(['고친 말.'])
  const applied = new Set([applyKey(2, '고친  말.')])
  assert.equal(editStage(1, '새 말.', heard, applied), 'preview')
  assert.equal(editStage(1, '고친 말.', heard, applied), 'heard')
  assert.equal(editStage(2, '고친 말.', heard, applied), 'applied')
  assert.equal(applyKey(3, ' 가  나 '), '3|가 나')
})

test('appliedScript: 반영하지 않은 고친 문장은 저장된 문장으로, 새 문장은 빼고, 반영한 것만 남긴다', () => {
  const work = '하나라요. {{e1}}둘이라요. 셋이에요. 새 문장.'
  const ok = (texts) => (l) => texts.includes(l.text)
  assert.equal(appliedScript(work, saved, ok([])), saved)
  assert.equal(appliedScript(work, saved, ok(['하나라요.'])), '하나라요. {{e1}}둘이에요. 셋이에요.')
  assert.equal(appliedScript(work, saved, ok(['둘이라요.', '새 문장.'])), '하나예요. {{e1}}둘이라요. 셋이에요. 새 문장.')
  assert.equal(appliedScript(work, saved, () => true), work)
  assert.equal(appliedScript(undefined, saved, () => false), undefined)
  assert.equal(appliedScript('하나예요. {{e1}}둘이에요.', saved, () => false), '하나예요. {{e1}}둘이에요.') // 지운 문장은 그대로
})

test('editSummary: 반영 전 수정 수와 수정됨 수 (씬 카드 숫자의 합)', () => {
  const entries = [
    { n: 1, script: '하나라요. {{e1}}둘이에요. 셋이라요.', saved }, // 2개 고침
    { n: 2, script: undefined, saved: '그대로예요.' },
    { n: 3, script: '새 문장. 그대로예요.', saved: '그대로예요.' }, // 1개 더함
  ]
  const none = new Set()
  assert.deepEqual(editSummary(entries, none, none), { pending: 3, applied: 0 })
  const applied = new Set([applyKey(1, '하나라요.'), applyKey(3, '새 문장.')])
  assert.deepEqual(editSummary(entries, none, applied), { pending: 1, applied: 2 })
  assert.deepEqual(editSummary(entries, none, new Set([applyKey(2, '하나라요.')])), { pending: 3, applied: 0 }) // 다른 씬의 반영은 상관없다
  assert.deepEqual(editSummary([], none, none), { pending: 0, applied: 0 })
})

test('speakerState: 기본 → 만드는 중 → 재생 중 → 확인 완료, 고쳤는데 안 들었으면 unheard', () => {
  const heard = new Set(['고친 말.'])
  const base = { id: 'say:3', key: '새 말.', loading: null, playing: null, heard }
  assert.equal(speakerState({ ...base, edited: false }), 'idle')
  assert.equal(speakerState({ ...base, edited: true }), 'unheard')
  assert.equal(speakerState({ ...base, edited: true, loading: 'say:3' }), 'loading')
  assert.equal(speakerState({ ...base, edited: true, playing: 'say:3' }), 'playing')
  assert.equal(speakerState({ ...base, edited: true, key: '고친 말.' }), 'heard')
  assert.equal(speakerState({ ...base, edited: false, playing: 'say:3' }), 'playing') // 원래 음성 재생
})
