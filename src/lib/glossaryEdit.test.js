// 실행: node --test src/lib/glossaryEdit.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { COLUMNS, GLOSSARY_LIMITS, PAGE_SIZE, buildEntries, clampPage, pageCount, pageOfWord, deleteEntries, filterEntries, entryError, hasUnsaved, glossaryErrorText, saveEntries, sortEntries, wordError } from './glossaryEdit.js'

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

const v = (word, display = '', say = '') => ({ word, display, say })
const E = (say, display = '') => ({ say, display })

test('entryError: 읽는 법은 꼭 있어야 하고 각각 규칙을 따른다', () => {
  assert.ok(entryError(v('AI')))
  assert.ok(entryError(v('AI', '', 'x'.repeat(61))))
  assert.ok(entryError(v('AI', '', '에이{아이}')))
  assert.ok(entryError(v('AI', 'x'.repeat(61))))
  assert.ok(entryError(v('AI', '{x}')))
  assert.ok(entryError(v('AI', ' 앞빈칸')))
  assert.equal(entryError(v('AI', '', '에이아이')), null) // 읽는 법만 (옛 방식)
  assert.ok(entryError(v('엘지씨엔에스', 'LG CNS'))) // 표시 글자만으로는 안 됨 (화면은 낱말·읽는 법 두 칸)
  assert.equal(entryError(v('AI', 'x'.repeat(60), '에이아이')), null)
})

test('entryError: 읽는 법과 표시 글자를 같이 쓰면 표시 글자도 낱말 규칙 (서버와 같다)', () => {
  assert.equal(entryError(v('AI', 'ChatAI', '챗에이아이')), null)
  assert.equal(entryError(v('삼성', '삼성전자', '삼성')), null)
  assert.ok(entryError(v('엘지씨엔에스', 'LG CNS', '엘지')))
})

test('entryError: 중복·상한·고치기', () => {
  const g = { AI: E('에이아이') }
  assert.ok(entryError(v('AI', '', '아이'), g)) // 새로 추가인데 이미 있음
  assert.equal(entryError(v('AI', '', '아이'), g, 'AI'), null) // 고치기
  assert.equal(entryError(v('ML', '', '엠엘'), g, 'AI'), null) // 낱말 이름 바꾸기
  assert.ok(entryError(v('ML', '', '엠엘'), { ML: E('x'), AI: E('y') }, 'AI'))
  const full = Object.fromEntries(Array.from({ length: 500 }, (_, i) => [`W${i}`, E('x')]))
  assert.ok(entryError(v('NEW', '', '뉴'), full))
  assert.equal(entryError(v('W1', '', '새'), full, 'W1'), null) // 가득 차도 고치기는 됨
})

test('buildEntries: 옛 응답(display 없음)도 읽는다, 표시 글자만 있는 낱말도 들어간다', () => {
  assert.deepEqual(buildEntries({ AI: '에이' }), { AI: { say: '에이', display: '' } })
  assert.deepEqual(buildEntries({ AI: '에이' }, { AI: 'ChatAI', 삼성: '삼성전자' }), { AI: { say: '에이', display: 'ChatAI' }, 삼성: { say: '', display: '삼성전자' } })
  assert.deepEqual(buildEntries(null, null), {})
})

test('sortEntries: 낱말 순, 빈 값 안전', () => {
  assert.deepEqual(sortEntries({ b: E('비'), A: E('에이'), 가: E('가') }).map((r) => r.word), ['A', 'b', '가'])
  assert.deepEqual(sortEntries({ A: E('에이', 'X') })[0], { word: 'A', say: '에이', display: 'X' })
  assert.deepEqual(sortEntries(null), [])
})

test('saveEntries·deleteEntries: 서버에 보낼 모양', () => {
  assert.deepEqual(saveEntries(v(' AI ', ' ChatAI ', ' 에이아이 ')), { AI: { say: '에이아이', display: 'ChatAI' } })
  assert.deepEqual(saveEntries(v('AI', '', '에이아이')), { AI: { say: '에이아이', display: null } })
  assert.deepEqual(saveEntries(v('ML', 'X'), 'AI'), { AI: null, ML: { say: null, display: 'X' } })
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

test('hasUnsaved: 추가 줄에 글이 있거나 고치는 줄이 바뀌었을 때만', () => {
  const entries = { AI: { say: '에이아이', display: '' } }
  const empty = { word: '', display: '', say: '' }
  assert.equal(hasUnsaved(empty, null, empty, entries), false)
  assert.equal(hasUnsaved({ ...empty, word: '  ' }, null, empty, entries), false)
  assert.equal(hasUnsaved({ ...empty, word: 'ML' }, null, empty, entries), true)
  assert.equal(hasUnsaved(empty, 'AI', { word: 'AI', display: '', say: '에이아이' }, entries), false) // 열기만 하고 안 고침
  assert.equal(hasUnsaved(empty, 'AI', { word: 'AI', display: '', say: '에이' }, entries), true)
  assert.equal(hasUnsaved(empty, 'GONE', empty, entries), false)
})

test('filterEntries: 낱말·읽는 법 어느 쪽이든, 대소문자 무시, 빈 검색어는 전체', () => {
  const rows = sortEntries({ CNS: E('씨엔에스'), API: E('에이피아이'), 삼성: E('삼성') })
  assert.deepEqual(filterEntries(rows, ' cn ').map((r) => r.word), ['CNS'])
  assert.deepEqual(filterEntries(rows, '에이').map((r) => r.word), ['API'])
  assert.equal(filterEntries(rows, '').length, 3)
  assert.equal(filterEntries(rows, '없음').length, 0)
})

test('쪽 나누기: 쪽 수, 범위 맞추기, 낱말이 있는 쪽', () => {
  assert.equal(PAGE_SIZE, 5)
  assert.equal(pageCount(0), 1)
  assert.equal(pageCount(5), 1)
  assert.equal(pageCount(6), 2)
  assert.equal(clampPage(3, 6), 1) // 지워서 쪽이 줄면 마지막 쪽으로
  assert.equal(clampPage(-1, 5), 0)
  assert.equal(clampPage(1, 0), 0)
  const rows = Array.from({ length: 12 }, (_, i) => ({ word: `w${i}` }))
  assert.equal(pageOfWord(rows, 'w0'), 0)
  assert.equal(pageOfWord(rows, 'w5'), 1)
  assert.equal(pageOfWord(rows, 'w11'), 2)
  assert.equal(pageOfWord(rows, 'nope'), null)
})
