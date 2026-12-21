import test from 'node:test'
import assert from 'node:assert/strict'
import { COVER_Y, EN_BAND, bandBox, cueAt, wrap } from './englishSubtitle.js'

test('시각의 자막 줄', () => {
  const cues = [{ start: 0, end: 2, text: 'a' }, { start: 2, end: 5, text: 'b' }, { start: 7, end: 9, text: 'c' }]
  assert.equal(cueAt(cues, 1).text, 'a')
  assert.equal(cueAt(cues, 2).text, 'b')
  assert.equal(cueAt(cues, 6), null)
  assert.equal(cueAt(cues, 8.9).text, 'c')
  assert.equal(cueAt([], 1), null)
})

test('낱말 단위로 두 줄까지', () => {
  const measure = (s) => s.length * 10
  assert.deepEqual(wrap('one two three', measure, 1000), ['one two three'])
  assert.deepEqual(wrap('aaaa bbbb cccc', measure, 90), ['aaaa bbbb', 'cccc'])
  assert.equal(wrap('a b c d e f g h', measure, 30).length, 2) // 세 줄이 되면 마지막 줄에 모은다
})

test('두 줄 띠도 덮는 곳 안에 든다', () => {
  const box = bandBox(2, 1500, 1)
  assert.ok(box.y >= COVER_Y)
  assert.equal(box.h, EN_BAND.line * 2 + EN_BAND.padY * 2)
  assert.equal(bandBox(1, 100, 0.5).x, ((1920 - 156) / 2) * 0.5)
})
