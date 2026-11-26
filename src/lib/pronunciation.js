// 발음 교정 화면의 계산 (화면 그리기와 떨어진 순수 함수): 음성 글자를 바뀐 낱말·확인 필요 낱말·일반 글로 나눈다.
// 서버 계약: GET /api/jobs/{id}/pronunciation 의 scenes[].speech_text, replacements[].speech([시작, 끝]), unsure[].word

// 확인 필요 낱말을 찾는 경계는 서버(media/pron_check.py 의 _TOKEN, _NUMBER)와 똑같이 둔다: 서버가 센 낱말은 화면에도 모두 노랗게 보여야 한다.
// 숫자·기호 표기(v2.0, 1:1, 3x)를 먼저 찾고, 영어 낱말은 그 표기 안에서 시작하면 건너뛴다 (v2.0 의 v2). GPT-4 의 GPT, Q1~Q4 의 Q1·Q4 는 낱말로 센다
const TOKEN = /(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?![A-Za-z0-9])/g
const NUMBER = /(?<![A-Za-z0-9.])(?:[vV][0-9]+(?:\.[0-9]+)+|[0-9]+(?:\.[0-9]+)?[xX×]|[0-9]+(?:[:/~][0-9]+)+)(?![A-Za-z0-9])(?![.:/~-][0-9])/g

// 글 안의 낱말·숫자 표기 [{start, end, text}] (서버가 세는 것과 같은 조각, 앞에서부터)
function speechTokens(text) {
  const numbers = [...text.matchAll(NUMBER)].map((m) => ({ start: m.index, end: m.index + m[0].length, text: m[0] }))
  const words = [...text.matchAll(TOKEN)]
    .filter((m) => !numbers.some((n) => n.start <= m.index && m.index < n.end))
    .map((m) => ({ start: m.index, end: m.index + m[0].length, text: m[0] }))
  return [...numbers, ...words].sort((a, b) => a.start - b.start)
}

// [{text, kind: 'plain' | 'replaced' | 'unsure', word?, say?}]. replaced 는 사전·용어집으로 바꾼 낱말(say 가 화면에 보이는 글), unsure 는 확인 필요 낱말
export function speechSegments(scene, unsureWords = []) {
  if (!scene || typeof scene.speech_text !== 'string') return []
  const text = scene.speech_text
  const marks = (scene.replacements || [])
    .map((r) => ({ start: r.speech[0], end: r.speech[1], kind: 'replaced', word: r.word, say: r.say }))
  const wanted = new Set(unsureWords.filter(Boolean))
  for (const { start, end, text: w } of wanted.size ? speechTokens(text) : []) {
    if (wanted.has(w) && !marks.some((r) => start < r.end && r.start < end)) marks.push({ start, end, kind: 'unsure', word: w })
  }
  marks.sort((a, b) => a.start - b.start)
  const out = []
  let pos = 0
  for (const m of marks) {
    if (m.start < pos) continue
    if (m.start > pos) out.push({ text: text.slice(pos, m.start), kind: 'plain' })
    out.push({ text: text.slice(m.start, m.end), kind: m.kind, word: m.word, ...(m.say ? { say: m.say } : {}) })
    pos = m.end
  }
  if (pos < text.length) out.push({ text: text.slice(pos), kind: 'plain' })
  return out
}

// 씬 번호 -> 그 씬에서 처음 나오는 확인 필요 낱말 수 (씬 목록의 "발음 확인" 표시)
// 같은 낱말은 처음 나온 장면에만 센다: 읽는 법을 한 번 고치면 모든 장면에 함께 바뀌므로 뒤 장면에 또 띄우지 않는다.
// 뒤 장면에 그 장면에서 처음 나오는 다른 낱말이 있으면 그 장면에도 뜬다
export function unsureByScene(unsure = []) {
  const counts = {}
  for (const u of unsure) {
    if (!u.scenes || u.scenes.length === 0) continue
    const first = Math.min(...u.scenes)
    counts[first] = (counts[first] || 0) + 1
  }
  return counts
}

// 읽는 법 입력 확인 (서버 규칙의 일부를 미리): 비어 있지 않고 60자 이하, 강조 표시 글자({ })는 쓸 수 없다. 문제가 없으면 null
export function readingError(value) {
  const v = (value || '').trim()
  if (!v) return '읽는 법을 적어 주세요'
  if (v.length > 60) return '읽는 법은 60자까지 쓸 수 있어요'
  if (/[{}]/.test(v)) return '{ } 는 쓸 수 없어요'
  return null
}

// 적용된 낱말이 들어 있는 장면 번호 (지금 저장된 대본 기준, 오름차순). pron: GET /pronunciation 응답
export function scenesWithWord(pron, word) {
  return ((pron && pron.scenes) || [])
    .filter((sc) => (sc.replacements || []).some((r) => r.word === word))
    .map((sc) => sc.n)
    .sort((a, b) => a - b)
}

// 적용된 낱말 목록의 장면 표시: "장면 1", "장면 1, 3", 많으면 "장면 1, 2, 3 외 4개". 없으면 ''
export function sceneTagText(ns) {
  if (!ns || !ns.length) return ''
  return ns.length > 3 ? `장면 ${ns.slice(0, 3).join(', ')} 외 ${ns.length - 3}개` : `장면 ${ns.join(', ')}`
}

// 바뀌는 씬 안내 한 줄
export const scenesText = (scenes) => (scenes && scenes.length
  ? `장면 ${scenes.join(', ')}의 목소리를 다시 만들어요`
  : '지금 대본에는 이 낱말이 없어요. 저장해 두면 다음부터 이렇게 읽어요')

// 여러 줄 입력 → 한 번에 보낼 entries. 빈 줄은 건너뛰고, 문제가 있는 줄은 errors[줄 id] 에 문구를 둔다 (한쪽만 적은 줄은 빈 문구: 화면에 안 보인다).
// 문제가 하나라도 있거나 적은 줄이 없으면 entries 는 null (적용하기를 막는다)
export const MAX_ROWS = 50 // 서버 api/pronunciation.MAX_ENTRIES
export function rowsToEntries(rows) {
  const entries = {}
  const errors = {}
  for (const r of rows) {
    const w = (r.word || '').trim()
    const s = (r.say || '').trim()
    if (!w && !s) continue
    if (!w || !s) errors[r.id] = '' // 한쪽만 적은 줄: 적용은 막되 문구는 띄우지 않는다 (노란 글을 누르면 낱말만 채워져 바로 빨간 글이 떴다)
    else if (readingError(s)) errors[r.id] = readingError(s)
    else if (entries[w] !== undefined) errors[r.id] = '같은 낱말이 위에 있어요'
    else entries[w] = s
  }
  const ok = Object.keys(entries).length > 0 && Object.keys(errors).length === 0
  return { entries: ok ? entries : null, errors, count: Object.keys(entries).length }
}

// 고른 낱말 줄을 취소한다 (아직 적용 전이라 서버와 상관없이 입력줄만 뺀다). 마지막 줄이면 빈 줄 하나를 남긴다 (fresh: 새 빈 줄)
export const dropRow = (rows, id, fresh) => {
  const rest = rows.filter((r) => r.id !== id)
  return rest.length ? rest : [fresh]
}

// "바뀐 낱말"의 ✕ = 이 영상에서 고친 것 취소. 저장할 것 { video: {낱말: 읽는 법 | null}, account: {낱말: null} | null }
// - 이 영상에 원래 있던 낱말(before: 업로드 때 복사해 온 용어 사전 등)이면 그 읽는 법으로 되돌리고, 원래 없던 낱말이면 지운다
// - 용어 사전은 이 영상에서 바꾼 것으로 보이는 경우(사전 값이 이 영상 값과 같을 때)에만 함께 되돌린다:
//   원래 없던 낱말이면 사전에서 지우고, 원래 있던 낱말이면 처음 읽는 법으로 돌린다 (줄의 "용어 사전에 추가"가 기본으로 체크돼 함께 바뀐 경우).
//   사전 값이 이 영상 값과 다르면(다른 영상·용어 사전 화면에서 정한 값) 건드리지 않는다 (2026-11-26)
export function undoEntries(word, { glossary = {}, account = {}, before = {} } = {}) {
  const orig = Object.hasOwn(before, word) ? before[word] : undefined
  const changedHere = account[word] !== undefined && account[word] === glossary[word] && account[word] !== orig
  return {
    video: { [word]: orig === undefined ? null : orig },
    account: changedHere ? { [word]: orig === undefined ? null : orig } : null,
  }
}

export const PICK_NOTE = '낱말을 다시 누르거나 줄 끝의 ✕를 누르면 선택이 취소돼요. [적용하기]를 누르기 전에는 아무것도 바뀌지 않아요.'

// ---- 고친 대본이 있어도 읽는 법을 저장해 두고(rebuild=false), 아직 안 만든 씬(낡은 씬)을 [이대로 만들기]와 함께 다시 만드는 계산
// 서버 계약: GET .../pronunciation/stale → {stale: [씬 번호], tts?: {new_chars, batches: [{scenes, new_chars}], edits_used, edits_max, exceeded}} (tts 는 진짜 음성만)
//            POST .../pronunciation/check (detail: true) → reasons: {낱말: not_found | same_reading | not_registered}

const REASON_TEXT = {
  not_found: (w) => `"${w}"은(는) 지금 저장된 대본에 없어요. 철자·띄어쓰기를 확인해 주세요 (고치는 중인 문장은 [이대로 만들기]로 만든 뒤에 적용돼요)`,
  same_reading: (w) => `"${w}"은(는) 이미 같은 읽는 법이에요`,
  not_registered: (w) => `"${w}"은(는) 등록돼 있지 않아 지울 게 없어요`,
}
// 낱말별 이유(reasons) → 안내 문장들 (모르는 코드는 건너뛴다)
export const reasonLines = (reasons) => Object.entries(reasons || {}).filter(([, c]) => REASON_TEXT[c]).map(([w, c]) => REASON_TEXT[c](w))

// 낡은 씬 계획: stale 응답 → {scenes, chars(진짜 음성만, 아니면 null), batches(씬 번호 묶음들), exceeded}
export function stalePlan(res) {
  const scenes = res && Array.isArray(res.stale) ? res.stale : []
  const tts = res && res.tts ? res.tts : null
  const batches = tts ? tts.batches.map((b) => b.scenes) : (scenes.length ? [scenes] : [])
  return { scenes, chars: tts ? tts.new_chars : null, batches, exceeded: tts ? tts.exceeded : [], used: tts ? tts.edits_used : null, max: tts ? tts.edits_max : null }
}

// 낡은 씬 묶음 설명 ("읽는 법이 바뀌는 씬 N개도 함께 다시 만들기(약 M자)"). 낡은 씬이 없으면 null. (대본 수정 화면의 체크박스는 11/17 없앰: 늘 함께 만든다)
export function staleLabel(plan) {
  if (!plan.scenes.length) return null
  const chars = plan.chars ? `(약 ${plan.chars.toLocaleString('ko-KR')}자)` : ''
  const split = plan.batches.length > 1 ? ` · ${plan.batches.length}번에 나눠 만들어요` : ''
  return `읽는 법이 바뀌는 장면 ${plan.scenes.length}개도 함께 다시 만들기${chars}${split}`
}

// 필요한 수정 횟수 = 고친 씬 수 + (낡은 씬을 함께 만들면) 묶음 수. 남은 횟수는 진짜 음성 영상일 때만 안다 (없으면 left=null, 막지 않는다)
export function editsNeeded(draftCount, plan, include) {
  const need = draftCount + (include ? plan.batches.length : 0)
  const left = plan.max === null ? null : plan.max - plan.used
  return { need, left, over: left !== null && need > left }
}

// 시작 전에 사용자가 확정할 문구: 나눠 만들 때(묶음이 둘 이상)만 필요 (아니면 null)
export const splitConfirmText = (draftCount, plan, include, newChars = 0) => {
  if (!include || plan.batches.length < 2) return null
  const { need } = editsNeeded(draftCount, plan, true)
  const chars = plan.chars === null ? '' : `, 새 목소리로 읽을 글자 약 ${(plan.chars + newChars).toLocaleString('ko-KR')}자`
  return `읽는 법이 바뀌는 장면을 ${plan.batches.length}번에 나눠 만들어요. 수정 ${need}회${chars}를 써요. 시작할까요?`
}

// 횟수가 모자랄 때의 안내 (모자라지 않으면 null)
export const editsShortText = (draftCount, plan, include) => {
  const { need, left, over } = editsNeeded(draftCount, plan, include)
  return over ? `수정이 ${need}번 필요한데 남은 횟수는 ${Math.max(0, left)}번이에요. ${include ? '고친 장면을 줄이거나 낡은 장면 다시 만들기를 빼 주세요' : '고친 장면을 줄여 주세요'}` : null
}
