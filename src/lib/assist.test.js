import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ASSIST_MAX_CHARS, ASSIST_NOTICE, assistErrorText, canAssist, sameProposal, ASSIST_SAME, ASSIST_SAME_TABLE, asksTable, sameText, cellMark, syncEdit, syncKey, syncErrorText, ASSIST_SYNC_FAILED, noticeLines, previewRows, promptState, rerenderText, validProposal } from './assist.js'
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
  assert.equal(rerenderText({ scenes: 1, neighbors: 0, estimate_sec: 30 }), '') // 이 장면만이면 안내하지 않는다
  assert.equal(rerenderText(undefined), '')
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

// ---- 2단계: 사진 한 장, 대상 장면 (확장만 한다)
test('사진 안내와 목소리 안내가 미리보기 줄로 나온다', async () => {
  const { ASSIST_BASIC, ASSIST_CANT, ASSIST_PHOTO_RIGHTS } = await import('./assist.js')
  const lines = noticeLines({ image: { action: 'add' }, voice_kept: true, notes: ['photo_tone_differs', 'photo_not_in_pptx'] }).map((l) => l.text)
  assert.ok(lines.includes('목소리는 그대로 써요'))
  assert.ok(lines.some((t) => t.includes('색·분위기')))
  assert.ok(lines.some((t) => t.includes('PPT')))
  assert.deepEqual(noticeLines({ voice_kept: true, notes: [] }), []) // 사진이 없는 요청에는 목소리 안내를 붙이지 않는다
  assert.equal(ASSIST_BASIC, '바꿀 수 있는 것: 화면의 글, 대본, 사진')
  assert.equal(ASSIST_CANT, '바꿀 수 없는 것: 장면 추가·삭제, 색·크기·위치 조절, 영상·음악 넣기,\n여러 장면 한 번에 바꾸기')
  assert.ok(!/목차/.test(ASSIST_BASIC + ASSIST_CANT)) // "장면"으로 통일
  assert.equal(ASSIST_PHOTO_RIGHTS, '사용 권한이 있는 이미지만 올려 주세요')
  for (const t of [ASSIST_BASIC, ASSIST_CANT, ASSIST_PHOTO_RIGHTS, ...lines]) assert.ok(!BANNED.test(t))
})

test('사진 관련 오류 문구는 쉬운 말이고 모델·회사 이름이 없다', () => {
  for (const code of ['assist_image_type', 'assist_image_too_large', 'assist_image_pixels', 'assist_image_invalid', 'assist_no_photo', 'assist_photo_count']) {
    const msg = knownErrorText(code)
    assert.ok(msg && !BANNED.test(msg), code)
  }
  assert.match(knownErrorText('assist_image_too_large'), /20MB/)
})

test('도우미 화면 파일들에 모델·회사 이름이 없다', () => {
  for (const f of ['../components/AssistPanel.jsx', './assistTarget.js', './assist.js']) {
    const src = readFileSync(new URL(f, import.meta.url), 'utf8')
    assert.ok(!BANNED.test(src), f)
  }
})

test('미리보기 대본의 {{e1}} 은 ①②로 보이고 changed 는 원문으로 잰다', () => {
  const b = { template: 'explain_lines', title: 'A', bullets: [], script: '도입 {{e1}} 하나 {{e2}} 둘' }
  const a = { template: 'explain_lines', title: 'A', bullets: [], script: '도입 {{e1}} 하나 {{e2}} 둘' }
  const same = previewRows(b, a, sceneKindName).find((r) => r.key === 'script')
  assert.equal(same.beforeText, '도입 ① 하나 ② 둘')
  assert.equal(same.before, '도입 {{e1}} 하나 {{e2}} 둘') // 원문은 그대로
  assert.equal(same.changed, false)
  const moved = previewRows(b, { ...a, script: '도입 {{e2}} 둘 {{e1}} 하나' }, sceneKindName).find((r) => r.key === 'script')
  assert.equal(moved.afterText, '도입 ② 둘 ① 하나') // 순서가 어긋나도 ②① 로 보이고 바뀐 줄로 센다
  assert.equal(moved.changed, true)
})

test('바꾸지 못하는 {{…}} 는 그대로 남는다 (①~⑩ 밖, 모양이 다른 것)', () => {
  const b = { template: 'explain_lines', title: 'A', bullets: [], script: '글' }
  const a = { template: 'explain_lines', title: 'A', bullets: [], script: '가 {{e11}} 나 {{x}} 다 {{e1}}' }
  const row = previewRows(b, a, sceneKindName).find((r) => r.key === 'script')
  assert.equal(row.afterText, '가 {{e11}} 나 {{x}} 다 ①')
  assert.equal(previewRows(b, { ...a, script: undefined }, sceneKindName)[3].afterText, '')
})

test('대본이 아닌 줄은 표시값이 원문과 같다', () => {
  const rows = previewRows({ template: 'explain_lines', title: '{{e1}}', bullets: ['x'], script: '' }, { template: 'explain_lines', title: '{{e1}}', bullets: ['x'], script: '' }, sceneKindName)
  assert.equal(rows[1].afterText, '{{e1}}')
})

test('changedRows: 미리보기는 바뀐 줄만, 하나도 안 바뀌면 모든 줄', async () => {
  const { changedRows, previewRows } = await import('./assist.js')
  const kind = (t) => t
  const before = { template: 'title_bullets', title: '비밀번호 규칙', bullets: ['12자 이상'], script: '긴 대본' }
  const rows = previewRows(before, { ...before, script: '짧은 대본' }, kind)
  assert.deepEqual(changedRows(rows).map((r) => r.key), ['script']) // 화면 종류·제목·화면 글은 숨긴다
  const table = previewRows(before, { ...before, template: 'explain_table', bullets: ['a', 'b'] }, kind)
  assert.deepEqual(changedRows(table).map((r) => r.key), ['template', 'bullets'])
  const same = previewRows(before, before, kind)
  assert.equal(changedRows(same).length, same.length)
})

test('sentenceDiff: 같은 문장은 그대로, 빠지거나 새로 쓴 문장만 바뀐 것으로', async () => {
  const { sentenceDiff } = await import('./assist.js')
  const d = sentenceDiff('첫 문장이에요. 둘째 문장은 길어요. 셋째 문장이에요.', '첫 문장이에요. 둘째는 짧아요. 셋째 문장이에요.')
  assert.deepEqual(d.before.map((p) => p.changed), [false, true, false])
  assert.deepEqual(d.after.map((p) => p.changed), [false, true, false])
  const marks = sentenceDiff('① 강조한 문장이에요. 그대로예요.', '강조한 문장이에요. 그대로예요. 새 문장이에요!')
  assert.deepEqual(marks.after.map((p) => p.changed), [false, false, true]) // ①② 표시·공백은 무시하고 비교
  assert.deepEqual(sentenceDiff('', '새 글이에요.').after.map((p) => p.changed), [true])
})

test('미리보기에서 고치기: 표 칸 읽기, 바뀐 칸만 edit 으로, 강조 표시는 그대로여야', async () => {
  const { applyEdit, marksKept, tableOf } = await import('./assist.js')
  const after = { template: 'explain_table', title: 't', bullets: ['행1', '행2'], script: '{{e1}}첫 문장. {{e2}}둘째 문장.',
    fields: { columns: ['기준', '내용'], texts: [['가', '나'], ['다', '라']] } }
  assert.deepEqual(tableOf(after), { columns: ['기준', '내용'], rows: [{ name: '행1', cells: ['가', '나'] }, { name: '행2', cells: ['다', '라'] }], editable: true })
  assert.equal(tableOf({ ...after, template: 'title_bullets' }), null)
  assert.equal(tableOf({ ...after, fields: { columns: ['a'], cells: [['✓'], ['✗']] } }).editable, false) // 표시 칸 표는 칸을 고치지 않는다
  assert.equal(applyEdit(after, {}), null)
  assert.equal(applyEdit(after, { script: '①첫 문장. ②둘째 문장.' }), null) // ①② 는 마커로 바꿔 비교: 그대로면 보내지 않는다
  assert.deepEqual(applyEdit(after, { script: '①고친 문장. ②둘째 문장.', texts: [['가', '바꿈 '], ['다', '라']], bullets: ['행1', '행2'] }),
    { script: '{{e1}}고친 문장. {{e2}}둘째 문장.', texts: [['가', '바꿈'], ['다', '라']] })
  assert.equal(applyEdit(after, { title: 't ' }), null) // 제목도 그대로면 보내지 않는다 (앞뒤 공백은 뗀다)
  assert.deepEqual(applyEdit({ ...after, template: 'explain_lines' }, { title: ' 고친 제목', bullets: ['고친 글', '행2'] }), { title: '고친 제목', bullets: ['고친 글', '행2'] })
  assert.equal(marksKept(after.script, '①고친 문장. ②둘째.'), true)
  assert.equal(marksKept(after.script, '고친 문장. ②둘째.'), false)
  assert.equal(marksKept(after.script, '②고친 문장. ①둘째.'), true) // 순서 바꾸기는 된다 (서버가 화면 종류별로 정한다)
  assert.equal(marksKept(after.script, '①고친 문장. ①둘째.'), false) // 번호가 바뀌면 안 된다
  assert.equal(marksKept(after.script, '①②고친 문장. ③둘째.'), false) // 새로 넣으면 안 된다
})

test('표시 칸 표의 칸 값은 영상과 같은 기호로 보인다 (check -> ✓, x -> ✗, none -> -), 다른 글은 그대로', () => {
  assert.equal(cellMark('check'), '✓')
  assert.equal(cellMark('x'), '✗')
  assert.equal(cellMark('none'), '-')
  assert.equal(cellMark('가능'), '가능')
  assert.equal(cellMark('toString'), 'toString')
})

test('[대본도 맞추기]는 표 칸을 고쳤을 때만, 맞춘 표와 같으면 다시 뜨지 않는다', () => {
  const after = { script: '{{e1}}가 {{e2}}나', bullets: ['가', '나'], fields: { columns: ['열1', '열2'], texts: [['a', 'b'], ['c', 'd']] } }
  assert.equal(syncEdit(after, {}), null)
  assert.equal(syncEdit(after, { script: '①가 ②나 더' }), null) // 대본만 고쳤다
  const edit = syncEdit(after, { columns: ['열1', '바꾼 열'], script: '①가 ②나 더' })
  assert.deepEqual(edit.columns, ['열1', '바꾼 열'])
  assert.equal(edit.script, '{{e1}}가 {{e2}}나 더') // 고친 대본도 함께 간다
  assert.equal(syncKey(edit), syncKey({ columns: ['열1', '바꾼 열'] })) // 대본은 열쇠에 안 들어간다
  assert.notEqual(syncKey(edit), syncKey({ columns: ['열1', '다른 열'] }))
  assert.equal(syncErrorText('assist_invalid'), ASSIST_SYNC_FAILED)
})

test('도우미 제안이 지금과 똑같으면 미리보기 대신 안내 한 줄 (사진 제안은 제외)', () => {
  const v = { template: 'explain_lines', title: '제목', bullets: ['가'], fields: {}, script: '{{e1}}가예요.' }
  assert.equal(sameProposal({ before: v, after: { ...v } }), true)
  assert.equal(sameProposal({ before: v, after: { ...v, script: '{{e1}}가입니다.' } }), false)
  assert.equal(sameProposal({ before: v, after: { ...v, fields: { badge: '주의' } } }), false)
  assert.equal(sameProposal({ before: v, after: { ...v }, image: { action: 'add' } }), false)
  assert.ok(!ASSIST_SAME.includes('글자 크기'))
})

test('표로 바꿔 달라는 요청이 그대로 돌아오면 비교할 내용이 없다는 안내 (요청 글로 판단)', () => {
  for (const t of ['1번 장면을 표(비교)로 바꿔 주세요', '표로 만들어 줘', '표 만들어 주세요', '두 안을 비교해 줘']) assert.equal(sameText(t), ASSIST_SAME_TABLE, t)
  for (const t of ['숫자를 크게 강조해 주세요', '목표를 더 쉽게', '발표하듯이 써 줘', '표시를 줄여 줘', '표현을 바꿔 줘', '']) assert.equal(sameText(t), ASSIST_SAME, t)
  assert.equal(asksTable(null), false)
})

test('noticeLines: 강조 순서 경고 (steps·checklist·definition·설명형에서 순서를 바꾼 제안은 저장되고 경고만)', async () => {
  const { noticeLines } = await import('./assist.js')
  const lines = noticeLines({ warnings: [{ kind: 'marker_order', detail: {} }] })
  assert.equal(lines.length, 1)
  assert.equal(lines[0].level, 'warn')
  assert.match(lines[0].text, /순서가 화면 순서와 달라요. 저장은 되지만/)
})

test('도우미 미리보기 강조 빼기: draftMarks 와 applyEdit 의 no_cue', async () => {
  const { draftMarks, applyEdit } = await import('./assist.js')
  const after = { script: '{{e1}}가. {{e2}}나.', title: 't', bullets: ['가', '나'], fields: {}, cue_remove: 'free' }
  assert.deepEqual(draftMarks(after, '①가. 나.'), { removed: ['e2'] })
  assert.deepEqual(draftMarks({ ...after, cue_remove: 'blocked' }, '①가. 나.'), { error: '이 화면은 강조를 뺄 수 없어요' })
  assert.deepEqual(draftMarks(after, '②나. ①가.'), {}) // 순서만
  assert.deepEqual(applyEdit(after, { script: '①가. 나.' }, ['e2']), { script: '{{e1}}가. 나.', no_cue: ['e2'] })
  // 제안이 이미 뺀 강조를 미리보기에서 다시 넣으면 no_cue 가 비워진다
  const removed = { ...after, script: '{{e1}}가. 나.', no_cue: ['e2'] }
  assert.deepEqual(draftMarks(removed, '①가. ②나.'), {})
  assert.deepEqual(applyEdit(removed, { script: '①가. ②나.' }), { script: '{{e1}}가. {{e2}}나.', no_cue: [] })
  assert.equal(applyEdit(removed, { script: '①가. 나.' }), null) // 그대로면 보내지 않는다
})

test('noticeLines: 강조 빼기 경고와 막힌 화면 안내', async () => {
  const { noticeLines } = await import('./assist.js')
  const lines = noticeLines({ warnings: [{ kind: 'cue_removed', count: 1 }], notes: ['cue_remove_blocked'] })
  assert.deepEqual(lines.map((l) => l.level), ['warn', 'info'])
  assert.match(lines[1].text, /강조를 뺄 수 없어서/)
})
