import { test } from 'node:test'
import assert from 'node:assert/strict'
import { assistPlaceholder, assistSupport, checkPhotoFile, exampleSentences, sceneCanBeTable, sceneHasNumber, movedNoteApplies, movedNoteText, parseSceneNumber, sceneMoveTarget, PHOTO_MAX_BYTES, sceneOptionLabel, targetLine, targetProblem } from './assistTarget.js'

const P = (t, total = 8) => parseSceneNumber(t, total)

test('숫자와 한글 숫자로 쓴 장면 번호를 뽑는다', () => {
  for (const [text, n] of [['3번 장면을 단계별로 보여 주세요', 3], ['3번 장면', 3], ['3번을 더 쉽게', 3], ['3번째 장면을 짧게', 3], ['3번째', 3], ['3 번 장면', 3],
    ['세 번째 장면을 표로 바꿔 주세요', 3], ['세번째 장면', 3], ['첫 번째 장면을 쉽게', 1], ['두 번째 장면', 2], ['열두 번째 장면', 8 + 4], ['스무 번째 장면', 20], ['십이 번째', 12], ['이십삼번째', 23], ['5장면을 짧게', 5]]) {
    const total = 30
    assert.deepEqual(parseSceneNumber(text, total), { status: 'single', n }, text)
  }
})

test('번호가 없거나 번호가 아닌 글은 none', () => {
  for (const t of ['이 장면을 단계별로 보여 주세요', '더 쉽게 써 주세요', '이번 장면을 짧게', '3단계로 나눠 주세요', '숫자 100을 크게 강조해 주세요', '', '표로 바꿔 주세요 2번째 항목은 빼고']) assert.equal(P(t).status, 'none', t)
  assert.equal(parseSceneNumber(undefined, 5).status, 'none')
  assert.equal(P('3번 장면을 3단계로 나눠 주세요').n, 3) // 3단계는 번호가 아니다
})

test('범위 밖 번호는 out_of_range 이고 쉬운 안내가 나온다', () => {
  assert.deepEqual(P('9번 장면을 바꿔 주세요'), { status: 'out_of_range', n: 9 })
  assert.equal(P('0번 장면').status, 'out_of_range')
  assert.equal(P('열 번째 장면').status, 'out_of_range')
  assert.equal(targetProblem(P('9번 장면'), 8), '그런 장면은 없어요. 1~8번 중에서 골라 주세요')
  assert.equal(P('8번 장면').status, 'single')
  assert.equal(P('1번 장면').status, 'single')
})

test('여러 장면과 전체는 지원하지 않는 것으로 분류하고 한 장면씩 안내한다', () => {
  for (const t of ['2번과 3번을 바꿔 주세요', '2,3번 장면을 쉽게', '2, 3번 장면', '2번 장면과 3번 장면', '2번, 3번 장면', '2번 3번', '2~3번 장면', '2번 장면이랑 3번 장면을 짧게', '두 번째와 세 번째 장면']) {
    assert.equal(P(t).status, 'multiple', t)
    assert.equal(targetProblem(P(t), 8), '한 번에 한 장면씩 부탁해 주세요')
  }
  for (const t of ['모든 장면을 쉽게 바꿔 주세요', '전체 장면을 짧게', '장면 전체를 표로', '모든 장면에', '각 장면을 짧게']) {
    assert.equal(P(t).status, 'all', t)
    assert.equal(targetProblem(P(t), 8), '한 번에 한 장면씩 부탁해 주세요')
  }
  assert.equal(P('모두가 이해하기 쉽게 써 주세요').status, 'none') // "모두" 만으로는 전체 요청이 아니다
})

test('번호가 여럿이고 뜻이 확실하지 않으면 uncertain (드롭다운 값을 쓴다)', () => {
  const r = P('3번 장면을 5번 장면 같은 느낌으로 바꿔 주세요')
  assert.equal(r.status, 'uncertain')
  assert.deepEqual(r.numbers, [3, 5])
  assert.equal(targetProblem(r, 8), null)
  assert.equal(targetProblem(P('3번 장면'), 8), null)
  assert.equal(targetProblem(P('번호 없음'), 8), null)
  assert.equal(P('3번 장면과 같은 3번 스타일').status, 'single') // 같은 번호만 되풀이
})

test('대상 장면 드롭다운 문구와 예시 문장은 번호가 들어간다', () => {
  assert.equal(sceneOptionLabel({ n: 3, title: '핵심 개념' }), '3번 · 핵심 개념')
  const ex = exampleSentences(3, false)
  assert.ok(ex.every((e) => e.text.includes('3번 장면')))
  assert.ok(ex.some((e) => e.text === '3번 장면을 단계별로 보여 주세요'))
  assert.ok(ex.some((e) => e.text === '3번 장면을 더 쉽게 써 주세요'))
  assert.ok(ex.some((e) => e.text === '3번 장면을 표(비교)로 바꿔 주세요'))
  assert.equal(ex.find((e) => e.key === 'photo').enabled, false) // 사진이 없으면 사진 예시는 비활성
  assert.equal(exampleSentences(2, true).find((e) => e.key === 'photo').text, '2번 장면에 이 사진을 넣어 주세요')
  assert.equal(exampleSentences(2, true).find((e) => e.key === 'photo').enabled, true)
  for (const e of exampleSentences(4, true)) assert.equal(parseSceneNumber(e.text, 8).n, 4, e.text) // 예시를 누르면 대상 장면이 그대로다
  assert.equal(assistPlaceholder(), '바꾸고 싶은 내용을 자유롭게 적어 주세요')
})

test('장면 종류별로 도우미가 할 수 있는 일', () => {
  assert.equal(assistSupport({ template: 'explain_lines' }).kind, 'text')
  assert.deepEqual(assistSupport({ template: 'image_focus' }), { kind: 'photo', hasPhoto: true })
  assert.equal(assistSupport({ template: 'slide_image' }).kind, 'none')
  assert.equal(assistSupport(null).kind, 'none')
})

test('사진 파일 검사: png/jpg/webp 와 20MB', () => {
  const f = (name, type, size = 1000) => ({ name, type, size })
  assert.equal(checkPhotoFile(f('a.png', 'image/png')), null)
  assert.equal(checkPhotoFile(f('a.JPG', 'image/jpeg')), null)
  assert.equal(checkPhotoFile(f('a.jpeg', 'image/jpeg')), null)
  assert.equal(checkPhotoFile(f('a.webp', 'image/webp')), null)
  assert.equal(checkPhotoFile(f('a.gif', 'image/gif')), 'assist_image_type')
  assert.equal(checkPhotoFile(f('a.pdf', 'application/pdf')), 'assist_image_type')
  assert.equal(checkPhotoFile(f('a.png', 'image/jpeg')), 'assist_image_type')
  assert.equal(checkPhotoFile(f('noext', 'image/png')), 'assist_image_type')
  assert.equal(PHOTO_MAX_BYTES, 20 * 1024 * 1024)
  assert.equal(checkPhotoFile(f('a.png', 'image/png', PHOTO_MAX_BYTES)), null)
  assert.equal(checkPhotoFile(f('a.png', 'image/png', PHOTO_MAX_BYTES + 1)), 'assist_image_too_large')
  assert.equal(checkPhotoFile(f('a.png', 'image/png', 0)), 'assist_image_invalid')
  assert.equal(checkPhotoFile(null), 'assist_image_invalid')
})

test('미리보기 맨 위 문구는 제목 받침에 맞는 조사', () => {
  assert.equal(targetLine({ n: 3, title: '주소 분포를 확인하는 순서' }), "3번 장면 '주소 분포를 확인하는 순서'를 바꿔요")
  assert.equal(targetLine({ n: 1, title: '데이터 분석' }), "1번 장면 '데이터 분석'을 바꿔요")
  assert.equal(targetLine({ n: 2, title: 'countplot 사용' }), "2번 장면 'countplot 사용'을 바꿔요")
})

test('sceneMoveTarget: 열린 장면과 다른 한 장면을 말했을 때만 그 번호 (서버로 보내지 않고 옮긴다)', () => {
  assert.equal(sceneMoveTarget(P('3번 장면에 이미지 넣어줘'), 2, false), 3)
  assert.equal(sceneMoveTarget(P('세 번째 장면을 짧게'), 2, false), 3)
  assert.equal(sceneMoveTarget(P('3번 장면을 더 쉽게'), 3, false), null) // 같은 장면: 한 번에 보낸다
  assert.equal(sceneMoveTarget(P('이 장면을 단계별로 보여 주세요'), 2, false), null) // 번호 없음
})

test('sceneMoveTarget: 범위 밖·여러 장면·불확실·미리보기 중에는 옮기지 않는다', () => {
  assert.equal(sceneMoveTarget(P('9번 장면을 바꿔 주세요'), 2, false), null)
  assert.equal(sceneMoveTarget(P('2번과 3번을 바꿔 주세요'), 1, false), null)
  assert.equal(sceneMoveTarget(P('모든 장면을 쉽게'), 2, false), null)
  assert.equal(sceneMoveTarget(P('3번 장면을 5번 장면 같은 느낌으로 바꿔 주세요'), 2, false), null)
  assert.equal(sceneMoveTarget(P('3번 장면에 ~해줘'), 2, true), null) // 미리보기를 보는 중
  assert.equal(sceneMoveTarget(null, 2, false), null)
})

test('sceneMoveTarget: 글을 고쳐 다른 번호를 다시 말하면 다시 옮긴다', () => {
  assert.equal(sceneMoveTarget(P('3번 장면을 쉽게'), 2, false), 3)
  assert.equal(sceneMoveTarget(P('4번 장면을 쉽게'), 3, false), 4) // 3번으로 옮긴 뒤 4번을 말함
})

test('movedNoteApplies: 도우미가 바꿀 수 없는 장면이나 사진이 필요한 장면은 지금의 안내만', () => {
  assert.equal(movedNoteApplies({ kind: 'text', hasPhoto: false }, false), true)
  assert.equal(movedNoteApplies({ kind: 'none', hasPhoto: true }, false), false) // 영역 강조 장면(slide_image)
  assert.equal(movedNoteApplies({ kind: 'photo', hasPhoto: true }, false), false) // 사진 장면, 첨부 없음
  assert.equal(movedNoteApplies({ kind: 'photo', hasPhoto: true }, true), true) // 사진을 첨부해 둔 채로 옮겼다
  assert.equal(movedNoteApplies(null, false), false)
  assert.equal(movedNoteText(3), '3번 장면으로 옮겼어요. [부탁하기]를 한 번 더 눌러 주세요')
})

test('숫자가 없는 장면에서는 [숫자를 크게 강조] 예시를 뺀다', () => {
  assert.equal(sceneHasNumber({ title: '목적', items: ['모든 직원'], script: '{{e1}}모든 직원이 지켜요.' }), false) // {{e1}} 의 1은 숫자가 아니다
  assert.equal(sceneHasNumber({ title: '비밀번호', items: ['90일마다 바꾼다'], script: '{{e1}}주기적으로 바꿔요.' }), true)
  assert.equal(sceneHasNumber({ title: '잠금', items: ['잠금'], script: '5번 틀리면 잠겨요.' }), true)
  assert.equal(sceneHasNumber(null), false)
  assert.ok(!exampleSentences(2, false, false).some((e) => e.key === 'number'))
  assert.ok(exampleSentences(2, false, true).some((e) => e.key === 'number'))
  assert.ok(exampleSentences(2, false).some((e) => e.key === 'number')) // 넘기지 않으면 예전처럼
})

test('표로 바꿀 만하지 않은 장면(항목 1개 이하, 이미 표, 강의 첫·마지막 장면)에서는 표 예시를 뺀다', () => {
  const sc = (n, items, extra = {}) => ({ n, lecture: 1, template: 'explain_lines', items, ...extra })
  const list = [sc(1, ['가', '나']), sc(2, ['가', '나']), sc(3, ['가']), sc(4, ['가', '나'], { template: 'explain_table' }), sc(5, ['가', '나'])]
  assert.deepEqual(list.map((s) => sceneCanBeTable(s, list)), [false, true, false, false, false])
  const next = { n: 6, lecture: 2, template: 'explain_lines', items: ['가', '나'] }
  assert.equal(sceneCanBeTable(next, [...list, next]), true) // 강의에 장면이 하나뿐이면 첫·마지막으로 보지 않는다
  assert.equal(sceneCanBeTable(null, list), false)
  assert.ok(!exampleSentences(2, false, true, false).some((e) => e.key === 'table'))
  assert.ok(exampleSentences(2, false, true, true).some((e) => e.key === 'table'))
  assert.ok(exampleSentences(2, false).some((e) => e.key === 'table')) // 넘기지 않으면 예전처럼
})
