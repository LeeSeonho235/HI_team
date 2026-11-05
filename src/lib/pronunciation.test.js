import assert from 'node:assert/strict'
import test from 'node:test'
import { readingError, scenesText, speechSegments, unsureByScene } from './pronunciation.js'

test('음성 글자를 바뀐 낱말, 확인 필요 낱말, 일반 글로 나눈다', () => {
  const scene = {
    speech_text: '일레븐랩스로 KPI와 B2B를 봐요.',
    replacements: [{ word: 'ElevenLabs', say: '일레븐랩스', text: [0, 10], speech: [0, 5] }],
  }
  const segs = speechSegments(scene, ['KPI', 'B2B'])
  assert.deepEqual(segs.map((s) => [s.kind, s.text]), [
    ['replaced', '일레븐랩스'], ['plain', '로 '], ['unsure', 'KPI'], ['plain', '와 '], ['unsure', 'B2B'], ['plain', '를 봐요.'],
  ])
  assert.equal(segs[0].word, 'ElevenLabs')
  assert.equal(segs.map((s) => s.text).join(''), scene.speech_text) // 이어 붙이면 원래 글
})

test('낱말 경계: 더 긴 낱말 안의 같은 글자는 표시하지 않는다', () => {
  const segs = speechSegments({ speech_text: 'KPIS 와 KPI', replacements: [] }, ['KPI'])
  assert.deepEqual(segs.filter((s) => s.kind === 'unsure').map((s) => s.text), ['KPI'])
})

test('빈 입력과 씬별 개수', () => {
  assert.deepEqual(speechSegments(null), [])
  assert.deepEqual(unsureByScene([{ word: 'A', scenes: [1, 3] }, { word: 'B', scenes: [3] }]), { 1: 1, 3: 2 })
})

test('읽는 법 입력 확인과 안내 문구', () => {
  assert.equal(readingError('일레븐랩스'), null)
  assert.match(readingError('  '), /적어/)
  assert.match(readingError('{{e1}}'), /\{ \}/)
  assert.match(readingError('가'.repeat(61)), /60자/)
  assert.match(scenesText([3, 7]), /씬 3, 7/)
  assert.match(scenesText([]), /다음부터/)
})

test('숫자·기호 표기도 표시하고, 더 긴 표기의 일부는 표시하지 않는다', () => {
  const segs = speechSegments({ speech_text: 'v2.0 출시, 1:1 미팅, 1:10 비율', replacements: [] }, ['v2.0', '1:1'])
  assert.deepEqual(segs.filter((s) => s.kind === 'unsure').map((s) => s.text), ['v2.0', '1:1'])
})
