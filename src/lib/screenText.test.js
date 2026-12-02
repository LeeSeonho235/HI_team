import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { test } from 'node:test'
import { applyScreen, changedScreen, checkScreen, screenMessage, screenOf, slotText, withSlot } from './screenText.js'

const FIXTURES = new URL('../../renderer/fixtures/', import.meta.url)
const fixture = (name) => JSON.parse(readFileSync(new URL(`${name}.json`, FIXTURES), 'utf8'))

test('렌더러 fixture: 넘치게 만든 예시(_over_)만 거절, 나머지는 통과 (서버 test_media_screen_text 와 같은 기준)', () => {
  const names = readdirSync(FIXTURES).filter((f) => f.startsWith('ex_') && f.endsWith('.json')).map((f) => f.slice(0, -5))
  assert.ok(names.length > 40)
  for (const name of names) {
    const p = fixture(name)
    const r = checkScreen(p.template, screenOf(p))
    assert.equal(r.ok, !name.includes('_over_'), `${name}: ${JSON.stringify(r.bad)}`)
  }
})

test('screenOf·slotText·withSlot: 칸 이름으로 글을 읽고 바꾼다 (줄바꿈은 빈칸)', () => {
  const p = fixture('ex_table_text_long_3')
  const s = screenOf(p)
  assert.equal(slotText(s, 'title'), p.title)
  assert.equal(slotText(s, 'bullets.1'), p.bullets[1])
  assert.equal(slotText(s, 'columns.0'), p.columns[0])
  assert.equal(slotText(s, 'texts.1.2'), p.texts[1][2])
  const t = withSlot(s, 'texts.1.2', '새\n글')
  assert.equal(slotText(t, 'texts.1.2'), '새 글')
  assert.equal(slotText(s, 'texts.1.2'), p.texts[1][2]) // 원본은 그대로
  assert.deepEqual(screenOf({ template: 'explain_contrast', title: 't', bullets: ['a', 'b'] }).labels, ['잘못된 예', '올바른 예'])
})

test('changedScreen: 바뀐 칸만, 앞뒤 공백 정리, 같으면 null', () => {
  const base = screenOf(fixture('ex_fanout_api_3'))
  assert.equal(changedScreen(base, base), null)
  assert.equal(changedScreen(base, withSlot(base, 'title', ` ${base.title} `)), null)
  const now = withSlot(withSlot(base, 'hub', '새 중심'), 'bullets.0', '새 항목 ')
  assert.deepEqual(changedScreen(base, now), { bullets: ['새 항목', ...base.bullets.slice(1)], hub: '새 중심' })
  assert.equal(applyScreen({ template: 'x', title: 'a' }, null).title, 'a')
  assert.equal(applyScreen({ template: 'x', title: 'a' }, { title: 'b' }).title, 'b')
})

test('설명형 줄 수: 넘치면 그 칸과 줄 수, 비면 빈 글, 긴 낱말', () => {
  const p = fixture('ex_fanout_api_3')
  const over = checkScreen(p.template, withSlot(screenOf(p), 'bullets.0', '아주 길게 늘어난 항목 글이 한 줄을 넘어갑니다 정말로'))
  assert.equal(over.ok, false)
  assert.deepEqual(over.bad.map((b) => [b.key, b.kind, b.max]), [['bullets.0', 'over', 1]])
  assert.match(screenMessage(over), /^글이 칸을 넘쳐요: "아주 길게 늘어난 항목…" 2줄 \(1줄까지\)\. 줄여야 적용할 수 있어요$/)
  const empty = checkScreen(p.template, withSlot(screenOf(p), 'hub', '  '))
  assert.deepEqual(empty.bad.map((b) => [b.key, b.kind]), [['hub', 'empty']])
  assert.match(screenMessage(empty), /비어 있는 글/)
  const flow = fixture('ex_flow_api_3')
  const word = checkScreen(flow.template, withSlot(screenOf(flow), 'bullets.0', '데이터베이스서버연결관리'))
  assert.ok(word.bad.some((b) => b.key === 'bullets.0' && ['word', 'over'].includes(b.kind)))
})

test('합계 줄 수와 강조 낱말', () => {
  const p = fixture('ex_lines_limit_6')
  const s = screenOf(p)
  const longer = withSlot(s, 'bullets.2', `${slotText(s, 'bullets.2')} 더 붙인 글이 이어져 한 줄을 더 차지합니다`)
  const r = checkScreen(p.template, longer)
  assert.equal(r.ok, false)
  assert.ok(r.bad.some((b) => b.kind === 'total' || b.kind === 'over'))
})

test('기본 템플릿은 칸별 글자 수, 제목은 40자', () => {
  const rules = { title_chars: 40, item_chars: [15, 15, 15] }
  const ok = checkScreen('cards', { title: '세 가지 특징', bullets: ['쉬운 사용법', '빠른 속도', '낮은 비용'] }, rules)
  assert.equal(ok.ok, true)
  const r = checkScreen('cards', { title: '가'.repeat(41), bullets: ['쉬운 사용법', '열여섯 글자가 되는 아주 긴 항목', '낮은 비용'] }, rules)
  assert.deepEqual(r.bad.map((b) => [b.key, b.kind, b.n, b.max]), [['title', 'chars', 41, 40], ['bullets.1', 'chars', 18, 15]])
  assert.match(screenMessage(r), /"열여섯 글자가 되는 아…" 18자 \(15자까지\)/)
  assert.equal(screenMessage(ok), '')
})

test('표: 열 이름·칸 글·대조 칸 라벨', () => {
  const t = fixture('ex_table_api_3')
  const r = checkScreen(t.template, withSlot(screenOf(t), 'columns.0', '아주 긴 열 이름이라서 넘침'))
  assert.deepEqual(r.bad.map((b) => b.key), ['columns.0'])
  const c = fixture('ex_contrast_api_2')
  const lab = checkScreen(c.template, withSlot(screenOf(c), 'labels.1', '이 라벨은 한 줄에 들어가지 않을 만큼 아주 아주 길게 씁니다'))
  assert.deepEqual(lab.bad.map((b) => b.key), ['labels.1'])
})

test('mergeScreens: 다시 만들 목록에 바뀐 화면 글을 더한다', async () => {
  const { mergeScreens } = await import('./screenText.js')
  assert.deepEqual(mergeScreens([{ n: 2, placement: {} }], { 2: { title: '새 제목' }, 3: { hub: '가' }, 4: null }), [
    { n: 2, placement: {}, screen: { title: '새 제목' } },
    { n: 3, screen: { hub: '가' } },
  ])
})
