import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ASSIST_MAX_CHARS, ASSIST_NOTICE, assistErrorText, canAssist, noticeLines, previewRows, promptState, rerenderText, validProposal } from './assist.js'
import { errorText, knownErrorText, sceneKindName } from './format.js'

const BANNED = /claude|anthropic|openrouter|gpt|openai|gemini|클로드|앤트로픽/i
const CODES = ['assist_not_configured', 'assist_unavailable', 'assist_prompt_invalid', 'assist_invalid', 'assist_limit_exceeded', 'assist_unsupported', 'proposal_not_found', 'proposal_stale']

test('요청 글은 1~200자일 때만 보낼 수 있다', () => {
  assert.equal(ASSIST_MAX_CHARS, 200)
  assert.equal(promptState('').ok, false)
  assert.equal(promptState('   ').empty, true)
  assert.equal(promptState('가'.repeat(200)).ok, true)
  assert.equal(promptState(`  ${'가'.repeat(200)}  `).ok, true) // 앞뒤 공백은 세지 않는다
  assert.equal(promptState('가'.repeat(201)).over, true)
  assert.equal(promptState(undefined).len, 0)
})

test('그림이 들어간 화면은 도우미를 쓸 수 없다', () => {
  assert.equal(canAssist({ template: 'explain_lines' }), true)
  assert.equal(canAssist({ template: 'image_focus' }), false)
  assert.equal(canAssist({ template: 'slide_image' }), false)
  assert.equal(canAssist(null), false)
})

test('이웃 장면이 다시 만들어지면 미리보기에 한 줄로 알린다', () => {
  assert.equal(rerenderText({ scenes: 3, neighbors: 2, estimate_sec: 90 }), '이웃 장면 2개도 다시 만들어져요 (장면 사이 효과가 달라져요) · 약 1분 30초')
  assert.equal(rerenderText({ scenes: 1, neighbors: 0, estimate_sec: 30 }), '이 장면만 다시 만들어져요 · 약 30초')
  assert.match(rerenderText(undefined), /약 30초/)
})

test('전/후 비교는 바뀐 줄만 표시한다', () => {
  const b = { template: 'explain_lines', title: 'A', bullets: ['x', 'y'], script: 's1' }
  const a = { template: 'explain_flow', title: 'A', bullets: ['x', 'z'], script: 's1' }
  const rows = previewRows(b, a, sceneKindName)
  assert.deepEqual(rows.map((r) => [r.key, r.changed]), [['template', true], ['title', false], ['bullets', true], ['script', false]])
  assert.equal(rows[0].before, '설명 화면')
  assert.equal(rows[2].after, 'x / z')
})

test('경고와 안내는 사용자 문구로, 모르는 것은 숨긴다', () => {
  const lines = noticeLines({
    warnings: [{ kind: 'sentence_too_long', sentence: 2, chars: 55, max: 50 }, { kind: 'pace_something', soft: true }, { code: 'field_dropped', field: 'hub' }],
    notes: ['display_terms_applied', 'unknown_note'], tts: { exceeded: ['edit_chars_exceeded'] },
  })
  assert.equal(lines.length, 3)
  assert.ok(lines.some((l) => l.text.includes('55자')) && lines.some((l) => l.text.includes('용어 사전')))
  assert.deepEqual(noticeLines(null), [])
})

test('제안 응답의 모양을 확인한다', () => {
  assert.equal(validProposal({ proposal_id: 'a', before: {}, after: {}, rerender: {} }), true)
  assert.equal(validProposal({ proposal_id: 'a' }), false)
  assert.equal(validProposal(null), false)
})

test('도우미 오류 문구는 쉬운 한국어이고 모델·회사 이름이 없다', () => {
  for (const code of CODES) {
    const text = knownErrorText(code)
    assert.ok(text, `${code} 문구가 없다`)
    assert.equal(assistErrorText(code), text)
    assert.match(text, /[가-힣]/)
    assert.ok(!text.includes(code))
    assert.ok(!BANNED.test(text), `${code} 문구에 이름이 있다`)
  }
  assert.ok(!BANNED.test(errorText('assist_unavailable')))
})

test('도우미 화면 글자·안내문·툴팁에 모델·회사 이름을 쓰지 않는다', () => {
  assert.ok(!BANNED.test(ASSIST_NOTICE))
  assert.equal(ASSIST_NOTICE, '이 도우미는 준비된 화면 템플릿 안에서 이 장면의 화면 글과 대본만 바꿔줘요. 이미지·화면 모양 변경은 안 돼요.')
  const panel = readFileSync(new URL('../components/AssistPanel.jsx', import.meta.url), 'utf8')
  const lib = readFileSync(new URL('./assist.js', import.meta.url), 'utf8')
  assert.ok(!BANNED.test(panel), 'AssistPanel 에 이름이 있다')
  assert.ok(!BANNED.test(lib), 'assist.js 에 이름이 있다')
  assert.ok(!/clipPath|logo|\.svg/i.test(panel)) // 로고 이미지·파일을 쓰지 않고 SVG 를 직접 그린다
})
