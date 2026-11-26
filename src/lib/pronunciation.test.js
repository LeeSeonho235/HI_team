import assert from 'node:assert/strict'
import test from 'node:test'
import {
  PICK_NOTE, dropRow, editsNeeded, editsShortText, readingError, sceneTagText, scenesWithWord, reasonLines, rowsToEntries, scenesText, speechSegments, splitConfirmText, stalePlan, staleLabel, undoEntries, unsureByScene,
} from './pronunciation.js'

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
  // 같은 낱말은 처음 나온 장면에만: A(1·3장면)는 1장면에만, B(3장면에서 처음)는 3장면에
  assert.deepEqual(unsureByScene([{ word: 'A', scenes: [1, 3] }, { word: 'B', scenes: [3] }]), { 1: 1, 3: 1 })
  // ai 가 1·2장면, openrouter 가 2장면: 2장면은 openrouter 때문에 뜬다. ai 만 있는 3장면은 안 뜬다
  assert.deepEqual(unsureByScene([{ word: 'ai', scenes: [1, 2, 3] }, { word: 'openrouter', scenes: [2] }]), { 1: 1, 2: 1 })
  assert.deepEqual(unsureByScene([{ word: 'ai', scenes: [3, 1] }]), { 1: 1 })
  assert.deepEqual(unsureByScene([{ word: 'x', scenes: [] }, { word: 'y' }]), {})
})

test('읽는 법 입력 확인과 안내 문구', () => {
  assert.equal(readingError('일레븐랩스'), null)
  assert.match(readingError('  '), /적어/)
  assert.match(readingError('{{e1}}'), /\{ \}/)
  assert.match(readingError('가'.repeat(61)), /60자/)
  assert.match(scenesText([3, 7]), /장면 3, 7/)
  assert.match(scenesText([]), /다음부터/)
})

test('숫자·기호 표기도 표시하고, 더 긴 표기의 일부는 표시하지 않는다', () => {
  const segs = speechSegments({ speech_text: 'v2.0 출시, 1:1 미팅, 1:10 비율', replacements: [] }, ['v2.0', '1:1'])
  assert.deepEqual(segs.filter((s) => s.kind === 'unsure').map((s) => s.text), ['v2.0', '1:1'])
})

test('서버처럼 영어 낱말 옆에 -숫자, ~숫자가 붙어도 낱말은 표시한다 (GPT-4, Q1~Q4, 2024-Q1)', () => {
  const segs = speechSegments({ speech_text: 'GPT-4 모델, Q1~Q4 매출, 2024-Q1 결과, COVID-19', replacements: [] }, ['GPT', 'Q1', 'Q4', 'COVID'])
  assert.deepEqual(segs.filter((s) => s.kind === 'unsure').map((s) => s.text), ['GPT', 'Q1', 'Q4', 'Q1', 'COVID'])
})

test('여러 줄을 한 번에: 빈 줄은 건너뛰고, 문제가 있는 줄이 있으면 적용하지 않는다', () => {
  const ok = rowsToEntries([
    { id: 1, word: 'ElevenLabs', say: '일레븐랩스' }, { id: 2, word: ' KPI ', say: ' 케이피아이 ' }, { id: 3, word: '', say: '' },
  ])
  assert.deepEqual(ok.entries, { ElevenLabs: '일레븐랩스', KPI: '케이피아이' })
  assert.equal(ok.count, 2)
  const bad = rowsToEntries([
    { id: 1, word: 'KPI', say: '케이피아이' }, { id: 2, word: 'SaaS', say: '' }, { id: 3, word: '', say: '사스' },
    { id: 4, word: 'KPI', say: '다른' }, { id: 5, word: 'A', say: '{{e1}}' },
  ])
  assert.equal(bad.entries, null)
  assert.deepEqual(Object.keys(bad.errors).map(Number), [2, 3, 4, 5])
  assert.equal(bad.errors[2], '') // 한쪽만 적은 줄: 적용은 막고 문구는 없다
  assert.equal(bad.errors[3], '')
  assert.match(bad.errors[4], /같은 낱말/)
  assert.equal(rowsToEntries([{ id: 1, word: '', say: '' }]).entries, null)
})

const REAL = { stale: [1, 3, 4], tts: { new_chars: 900, batches: [{ scenes: [1, 3], new_chars: 550 }, { scenes: [4], new_chars: 350 }], edits_used: 2, edits_max: 5, exceeded: [] } }

test('낱말별 이유 문구: 모르는 코드는 건너뛴다', () => {
  const lines = reasonLines({ OSI: 'not_found', 가나: 'same_reading', 다라: 'not_registered', x: 'unknown' })
  assert.equal(lines.length, 3)
  assert.match(lines[0], /OSI.*저장된 대본에 없어요/)
  assert.match(lines[1], /이미 같은 읽는 법/)
  assert.match(lines[2], /지울 게 없어요/)
  assert.deepEqual(reasonLines(undefined), [])
})

test('낡은 씬 계획과 체크박스 문구 (진짜 음성은 글자와 나눔, mock 은 씬 수만)', () => {
  const plan = stalePlan(REAL)
  assert.deepEqual([plan.scenes, plan.chars, plan.batches], [[1, 3, 4], 900, [[1, 3], [4]]])
  assert.equal(staleLabel(plan), '읽는 법이 바뀌는 장면 3개도 함께 다시 만들기(약 900자) · 2번에 나눠 만들어요')
  const mock = stalePlan({ stale: [2, 5] })
  assert.deepEqual([mock.chars, mock.batches], [null, [[2, 5]]])
  assert.equal(staleLabel(mock), '읽는 법이 바뀌는 장면 2개도 함께 다시 만들기')
  assert.equal(staleLabel(stalePlan({ stale: [] })), null)
  assert.equal(staleLabel(stalePlan(null)), null)
})

test('필요한 수정 횟수 = 고친 씬 수 + 낡은 씬 묶음 수, 남은 횟수와 비교한다', () => {
  const plan = stalePlan(REAL) // 남은 횟수 3
  assert.deepEqual(editsNeeded(1, plan, true), { need: 3, left: 3, over: false })
  assert.deepEqual(editsNeeded(2, plan, true), { need: 4, left: 3, over: true })
  assert.deepEqual(editsNeeded(2, plan, false), { need: 2, left: 3, over: false }) // 체크를 빼면 묶음은 세지 않는다
  assert.match(editsShortText(2, plan, true), /4번 필요한데 남은 횟수는 3번/)
  assert.equal(editsShortText(1, plan, true), null)
  assert.deepEqual(editsNeeded(2, stalePlan({ stale: [2] }), true), { need: 3, left: null, over: false }) // mock: 횟수 한도 없음
})

test('나눠 만들 때만 확정 문구를 보여 준다', () => {
  const plan = stalePlan(REAL)
  assert.match(splitConfirmText(1, plan, true, 120), /2번에 나눠.*수정 3회.*1,020자/)
  assert.equal(splitConfirmText(1, plan, false), null)
  assert.equal(splitConfirmText(1, stalePlan({ stale: [2] }), true), null)
})

test('적용된 낱말의 장면: 그 낱말을 바꿔 읽는 장면 번호, 많으면 앞 세 개 + 외 N개', () => {
  const pron = { scenes: [
    { n: 3, replacements: [{ word: '키워드' }] }, { n: 1, replacements: [{ word: '키워드' }, { word: 'AI' }] }, { n: 2, replacements: [] },
  ] }
  assert.deepEqual(scenesWithWord(pron, '키워드'), [1, 3])
  assert.deepEqual(scenesWithWord(pron, 'AI'), [1])
  assert.deepEqual(scenesWithWord(pron, '없음'), [])
  assert.equal(sceneTagText([1]), '장면 1')
  assert.equal(sceneTagText([1, 3]), '장면 1, 3')
  assert.equal(sceneTagText([1, 2, 3, 4, 5, 6, 7]), '장면 1, 2, 3 외 4개')
  assert.equal(sceneTagText([]), '')
})

test('횟수가 모자랄 때: 낡은 장면을 뺀 경우는 고친 장면만 줄이라고 안내한다', () => {
  const plan = stalePlan({ stale: [3], tts: { new_chars: 100, batches: [{ scenes: [3] }], exceeded: [], edits_used: 9, edits_max: 10 } })
  assert.match(editsShortText(2, plan, true), /낡은 장면 다시 만들기를 빼/)
  assert.match(editsShortText(2, plan, false), /2번 필요한데 남은 횟수는 1번이에요\. 고친 장면을 줄여 주세요$/)
  assert.equal(editsShortText(1, plan, false), null)
})

// ---- 낱말 선택 취소·삭제 (PronunciationPanel)
test('고른 낱말 줄을 취소하면 그 줄만 빠지고, 마지막 줄이면 빈 줄 하나가 남는다', () => {
  const a = { id: 1, word: 'GPT', say: '지피티', all: false }
  const b = { id: 2, word: 'API', say: '', all: false }
  const fresh = { id: 9, word: '', say: '', all: false }
  assert.deepEqual(dropRow([a, b], 1, fresh), [b])
  assert.deepEqual(dropRow([a], 1, fresh), [fresh])
  assert.deepEqual(dropRow([a, b], 99, fresh), [a, b]) // 없는 줄은 그대로
  // 취소한 줄은 적용 대상(entries)에서도 빠진다
  assert.deepEqual(rowsToEntries(dropRow([a, b], 1, fresh)).entries, null)
})

test('선택 취소 안내 문구', () => {
  assert.match(PICK_NOTE, /적용하기/)
})

test('바뀐 낱말 ✕: 원래 있던 낱말은 처음 읽는 법으로, 용어 사전은 이 영상에서 넣은 것만 지운다', () => {
  // 원래 사전에 있던 낱말(API→에이피아이)을 이 영상에서만 아피로 바꿨다: 사전은 그대로, 영상은 에이피아이로
  assert.deepEqual(undoEntries('API', { glossary: { API: '아피' }, account: { API: '에이피아이' }, before: { API: '에이피아이' } }),
    { video: { API: '에이피아이' }, account: null })
  // 원래 있던 낱말을 "용어 사전에 추가"(기본 체크)와 함께 바꿨다: 사전도 처음 읽는 법으로 되돌린다
  assert.deepEqual(undoEntries('API', { glossary: { API: '에이피' }, account: { API: '에이피' }, before: { API: '에이피아이' } }),
    { video: { API: '에이피아이' }, account: { API: '에이피아이' } })
  // 이 영상에서 새로 넣고 "용어 사전에 추가"도 한 낱말: 둘 다 지운다
  assert.deepEqual(undoEntries('ElevenLabs', { glossary: { ElevenLabs: '일레븐랩스' }, account: { ElevenLabs: '일레븐랩스' }, before: {} }),
    { video: { ElevenLabs: null }, account: { ElevenLabs: null } })
  // 이 영상에만 넣은 낱말인데 사전에는 다른 읽는 법이 있다(다른 영상에서 넣음): 사전은 그대로
  assert.deepEqual(undoEntries('ElevenLabs', { glossary: { ElevenLabs: '일레븐' }, account: { ElevenLabs: '일레븐랩스' } }),
    { video: { ElevenLabs: null }, account: null })
  // 예전 서버(before 없음)·사전에 없는 낱말
  assert.deepEqual(undoEntries('KPI', { glossary: { KPI: '케이피아이' } }), { video: { KPI: null }, account: null })
})
