// 실행: node --test src/lib/glossaryEdit.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { COLUMNS, GLOSSARY_LIMITS, deleteEntries, entryError, glossaryErrorText, saveEntries, sortEntries, wordError } from './glossaryEdit.js'

test('wordError: 영어·한글 구절·숫자 표기는 통과', () => {
  for (const w of ['ElevenLabs', 'GPT4', '넣으면', '엘지 씨엔에스', '2024', 'v2.0', '1:1', '3.5x']) assert.equal(wordError(w), null, w)
})

test('wordError: 비었거나 길거나 규칙에 안 맞으면 안내', () => {
  assert.ok(wordError(''))
  assert.ok(wordError('   '))
  assert.ok(wordError('a'.repeat(GLOSSARY_LIMITS.word + 1)))
  assert.ok(wordError('{abc}'))
  assert.ok(wordError('3D'))   // 숫자+영어 섞임: 서버가 거절
  assert.ok(wordError('가  나'))                          // 띄어쓰기 두 칸
  assert.ok(wordError('hello world'))                    // 영어 구절은 안 됨
})

test('entryError: 읽는 법 규칙(60자, { })', () => {
  assert.ok(entryError('AI', ''))
  assert.ok(entryError('AI', 'x'.repeat(61)))
  assert.ok(entryError('AI', '에이{아이}'))
  assert.equal(entryError('AI', '에이아이'), null)
})

test('entryError: 중복·상한·고치기', () => {
  const g = { AI: '에이아이' }
  assert.ok(entryError('AI', '아이', g))                   // 새로 추가인데 이미 있음
  assert.equal(entryError('AI', '아이', g, 'AI'), null)    // 고치기
  assert.ok(entryError('ML', '엠엘', g, 'AI') === null)    // 낱말 이름 바꾸기
  assert.ok(entryError('ML', '엠엘', { ML: 'x', AI: 'y' }, 'AI'))
  const full = Object.fromEntries(Array.from({ length: 500 }, (_, i) => [`W${i}`, 'x']))
  assert.ok(entryError('NEW', '뉴', full))
  assert.equal(entryError('W1', '새', full, 'W1'), null)   // 가득 차도 고치기는 됨
})

test('sortEntries: 낱말 순, 빈 값 안전', () => {
  assert.deepEqual(sortEntries({ b: '비', A: '에이', 가: '가' }).map((r) => r.word), ['A', 'b', '가'])
  assert.deepEqual(sortEntries(null), [])
  assert.deepEqual(sortEntries({}), [])
})

test('saveEntries·deleteEntries: 서버에 보낼 모양', () => {
  assert.deepEqual(saveEntries(' AI ', ' 에이아이 '), { AI: '에이아이' })
  assert.deepEqual(saveEntries('ML', '엠엘', 'AI'), { AI: null, ML: '엠엘' })
  assert.deepEqual(saveEntries('AI', '아이', 'AI'), { AI: '아이' })
  assert.deepEqual(deleteEntries('AI'), { AI: null })
})

test('glossaryErrorText: 쉬운 말, 모르는 코드는 대체 함수', () => {
  assert.match(glossaryErrorText('glossary_too_large'), /500개/)
  assert.match(glossaryErrorText('glossary_invalid'), /읽는 법/)
  assert.equal(glossaryErrorText('busy', (c) => `x:${c}`), 'x:busy')
  assert.match(glossaryErrorText('zzz'), /zzz/)
})

test('COLUMNS: 칸 정의에 key·label 이 있다 (칸을 늘려도 되는 구조)', () => {
  assert.ok(COLUMNS.every((c) => c.key && c.label))
  assert.deepEqual(COLUMNS.map((c) => c.key), ['word', 'say'])
})
