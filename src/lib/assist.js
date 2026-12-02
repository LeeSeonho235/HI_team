// AI 도우미 (대본 수정 화면의 ✦ 버튼): 화면에 보이는 문구와 순수 계산. 모델·회사 이름은 어떤 문구에도 쓰지 않는다 ("도우미"로만 부른다).
import { errorText } from './format.js'
import { checkMessage, circledToMarkers, formatDuration, markChange, markersToCircled, nextNoCue } from './sceneScript.js'

export const ASSIST_MAX_CHARS = 200
export const ASSIST_NOTICE = '이 도우미는 준비된 화면 템플릿 안에서 이 장면의 화면 글과 대본만 바꿔줘요. 이미지·화면 모양 변경은 안 돼요.'
export const ASSIST_PLACEHOLDER = '예: 이 장면을 단계별로 보여 주세요' // 예전 문구 (화면은 assistTarget.js 의 assistPlaceholder 를 쓴다)
// 도우미 안내문 (접이식 "자세히 보기" 안). 장면이라는 말로 통일한다
export const ASSIST_BASIC = '바꿀 수 있는 것: 화면의 글, 대본, 사진'
export const ASSIST_CANT = '바꿀 수 없는 것: 장면 추가·삭제, 색·크기·위치 조절, 영상·음악 넣기,\n여러 장면 한 번에 바꾸기' // 항목은 쉼표로 나눈다 (가운데 점은 한 항목 안의 '또는'에만). \n 에서 줄을 바꿔 첫 항목과 같은 세로선에서 이어진다
export const ASSIST_PHOTO_RIGHTS = '사용 권한이 있는 이미지만 올려 주세요'
const NO_ASSIST = new Set(['image_focus', 'slide_image']) // 그림이 들어간 화면은 도우미로 바꾸지 않는다 (서버도 거절한다)

export const canAssist = (scene) => Boolean(scene) && !NO_ASSIST.has(scene.template)

// 요청 글 상태: ok 일 때만 [부탁하기]를 누를 수 있다 (앞뒤 공백은 서버도 뺀다)
export function promptState(text) {
  const t = String(text || '').trim()
  return { len: t.length, empty: t.length === 0, over: t.length > ASSIST_MAX_CHARS, ok: t.length > 0 && t.length <= ASSIST_MAX_CHARS }
}

export const assistErrorText = (code) => errorText(code)

// 되돌리기 (도우미 [적용] 직전의 그 장면으로, 장면마다 1단계). 서버 GET 장면 응답의 assist_undo: [{n, changed}] — 저장본이 있는 장면만 들어 있다
export const ASSIST_UNDO_LABEL = '이전 모습으로 되돌리기'
export const ASSIST_UNDO_CONFIRM = '그 뒤에 고친 내용도 사라져요. 되돌릴까요?'
export const ASSIST_UNDO_NOTICE = '이전 모습으로 되돌렸어요. 영상을 확인해 보세요'
export const ASSIST_UNDO_DRAFT_NOTICE = '이전 모습으로 되돌리고, 고쳤던 대본도 다시 살렸어요. [이대로 만들기]로 만들 수 있어요' // 고친 대본을 바탕으로 적용했던 장면
export const undoInfo = (list, n) => (Array.isArray(list) ? list.find((u) => u && u.n === n) || null : null)
// 사진이 있는 장면의 [사진 빼기]는 되돌릴 저장본이 없을 때만 (되돌리기가 있으면 그것이 먼저, 사진 빼기는 대체 수단)
export const showRemovePhoto = (support, info) => Boolean(support && support.kind === 'photo' && !info)
export const photoHint = (hasUndo) => (hasUndo
  ? '이 장면에는 사진이 있어요. [이전 모습으로 되돌리기]를 누르거나, 새 사진을 올려 바꿔 주세요'
  : '이 장면에는 사진이 있어요. [사진 빼기]를 누르거나, 새 사진을 올려 바꿔 주세요')

// 관련 없어 보이는 사진: 서버가 photo_note(선택)를 줄 때만 옅게 알린다 (막지 않는다). AI 가 쓴 글은 보여 주지 않고 정해 둔 문구만
export const PHOTO_MISMATCH_TEXT = '사진이 이 장면 내용과 달라 보여요. 그래도 적용하시겠어요?'
export const photoNoteText = (proposal) => (proposal && typeof proposal.photo_note === 'string' && proposal.photo_note.trim() ? PHOTO_MISMATCH_TEXT : '')

// 미리보기의 "이웃 장면" 한 줄: rerender = {scenes, neighbors, estimate_sec}
export function rerenderText(rerender) {
  const r = rerender || {}
  const sec = Number.isFinite(r.estimate_sec) && r.estimate_sec > 0 ? r.estimate_sec : 30
  const time = `약 ${formatDuration(sec)}`
  // 이 장면만 다시 만들 때는 안내하지 않는다 (11/27, 빈 문자열). 이웃 장면까지 다시 만들 때만 알린다
  return r.neighbors > 0 ? `이웃 장면 ${r.neighbors}개도 다시 만들어져요 (장면 사이 효과가 달라져요) · ${time}` : ''
}

// 도우미가 돌려준 제안이 지금 장면과 똑같다 (11/27): 바꿀 것을 못 찾았거나(숫자 없는 장면에 숫자 강조 등) 못 하는 요청을 받아 그대로 돌려준 경우.
// 사진을 넣거나 빼는 제안은 글이 같아도 바뀐 것이라 여기에 들지 않는다. 이때는 미리보기·[적용] 대신 ASSIST_SAME 한 줄만 보인다
const screenAndScript = (v) => JSON.stringify([v.template, v.title, v.bullets || [], v.fields || {}, v.script])
export const sameProposal = (p) => Boolean(p && p.before && p.after) && !p.image && screenAndScript(p.before) === screenAndScript(p.after)
export const ASSIST_SAME = '바꿀 내용을 찾지 못해서 지금 장면과 같아요. 무엇을 어떻게 바꿀지 조금 더 자세히 적어 주세요.'
// 표로 바꿔 달라는 요청이었는데 그대로 돌아왔으면: 도우미 규칙상 비교할 대상·기준이 없는 장면이다 (#251). 요청 글로만 판단한다
export const ASSIST_SAME_TABLE = '이 장면에는 표로 나눠 비교할 내용이 없어서 그대로 두었어요. 다른 방법으로 바꿔 보거나, 비교할 내용이 있는 장면에서 해 보세요.'
// '표' 앞이 한글이면(목표·대표·발표) 표 요청이 아니고, 뒤가 시·정·현·준이면(표시·표정·표현·표준) 다른 낱말이다
const TABLE_ASK = /비교|(?<![가-힣])표(?![시정현준])/
export const asksTable = (prompt) => TABLE_ASK.test(String(prompt || ''))
export const sameText = (prompt) => (asksTable(prompt) ? ASSIST_SAME_TABLE : ASSIST_SAME)

// 전/후 비교 줄: 화면 글(제목·항목)과 대본. 바뀐 줄만 changed
const joined = (v) => (v.bullets || []).join(' / ')
export function previewRows(before, after, kindName) {
  const rows = [
    { key: 'template', label: '화면 종류', before: kindName(before.template), after: kindName(after.template) },
    { key: 'title', label: '제목', before: before.title, after: after.title },
    { key: 'bullets', label: '화면 글', before: joined(before), after: joined(after) },
    { key: 'script', label: '대본', before: before.script, after: after.script },
  ]
  // before/after 는 원문 그대로 (changed 는 이 원문으로 잰다). 화면에는 beforeText/afterText 를 쓴다: 대본의 강조 표시 {{e1}} 은 ①②로 바꿔 보여 준다.
  // ①~⑩ 밖의 번호나 모양이 다른 {{…}} 는 바꾸지 못해 그대로 남는다 (서버가 어긋난 제안을 줄 때)
  const show = (key, v) => (key === 'script' ? markersToCircled(String(v == null ? '' : v)) : v)
  return rows.map((r) => ({ ...r, changed: r.before !== r.after, beforeText: show(r.key, r.before), afterText: show(r.key, r.after) }))
}

// 대본 미리보기에서 바뀐 문장을 진하게 (11/27): 두 대본을 문장으로 나눠 같은 문장(공백·①② 표시는 무시)을 가장 길게 맞추고(LCS),
// 맞지 않은 문장을 changed 로 표시한다. 지금 쪽은 빠지거나 바뀐 문장, 도우미 제안 쪽은 새로 쓰거나 바뀐 문장. 고친 대본이 있든 없든 같다
const splitSentences = (text) => String(text || '').split(/(?<=[.?!])\s+/).filter((x) => x.trim())
const sentenceKey = (s) => s.replace(/[\u2460-\u2469]/g, '').replace(/\s+/g, ' ').trim()
export function sentenceDiff(beforeText, afterText) {
  const a = splitSentences(beforeText)
  const b = splitSentences(afterText)
  const ka = a.map(sentenceKey)
  const kb = b.map(sentenceKey)
  const dp = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) dp[i][j] = ka[i] === kb[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1])
  }
  const keepA = new Set()
  const keepB = new Set()
  for (let i = 0, j = 0; i < a.length && j < b.length;) {
    if (ka[i] === kb[j]) { keepA.add(i); keepB.add(j); i++; j++ } else if (dp[i + 1][j] >= dp[i][j + 1]) i++
    else j++
  }
  return {
    before: a.map((text, i) => ({ text, changed: !keepA.has(i) })),
    after: b.map((text, j) => ({ text, changed: !keepB.has(j) })),
  }
}

// ---------------------------------------------------------------- 미리보기에서 직접 고치기 (11/27)
// 도우미 제안의 대본은 누르면 고칠 수 있고, 표 화면(explain_table)이면 행 이름·열 이름·글 칸도 고칠 수 있다 (행·열 개수는 그대로).
// [적용] 때 바뀐 칸만 edit 으로 보낸다. 서버가 제안을 만들 때와 같은 규칙으로 다시 검사한다 (assist_edit_invalid)

// 미리보기(after/before 의 _view)에서 표 화면의 칸: { columns, rows: [{ name, cells }], editable: 글 칸 표(texts)인가 }. 표가 아니면 null
export function tableOf(view) {
  if (!view || view.template !== 'explain_table') return null
  const f = view.fields || {}
  const grid = Array.isArray(f.texts) ? f.texts : Array.isArray(f.cells) ? f.cells : []
  return {
    columns: Array.isArray(f.columns) ? f.columns : [],
    rows: (view.bullets || []).map((name, i) => ({ name, cells: Array.isArray(grid[i]) ? grid[i] : [] })),
    editable: Array.isArray(f.texts),
  }
}

// 표시 칸 표(cells)의 칸 값 -> 화면에 보일 기호 (영상 대본 만들기 server/pipeline/script_gen.py TABLE_CELL_MARKS 와 같은 기호)
const CELL_MARKS = { check: '✓', x: '✗', none: '-' }
export const cellMark = (v) => (Object.prototype.hasOwnProperty.call(CELL_MARKS, v) ? CELL_MARKS[v] : v)

// 고친 대본의 강조 표시(①②…)가 제안과 같은 순서·개수인가 (화면의 행·항목과 이어져 있어 지우거나 옮기면 안 된다)
const MARKS = /\{\{e[1-9][0-9]*\}\}/g
// 미리보기에서 고친 대본의 강조 표시가 그대로인가: 개수와 번호(집합)가 같으면 된다. 순서는 바꿔도 된다 (서버가 화면 종류별로 정한다)
const sortedMarks = (text) => (text.match(MARKS) || []).slice().sort()
export const marksKept = (afterScript, edited) => sameList(sortedMarks(String(afterScript || '')), sortedMarks(circledToMarkers(String(edited || ''))))
export const ASSIST_MARKS_CHANGED = '강조 표시(①②…)는 지우거나 새로 넣을 수 없어요. 순서는 바꿔도 돼요'
// 미리보기에서 고친 대본의 강조 표시 ("기대 집합 − no_cue" 기준): 순서만 바뀜 → {}, 뺀 것이 있으면 → { removed } (확인창),
// 뺄 수 없는 화면이거나 새 번호를 넣었으면 → { error }. after: 제안 (no_cue, cue_remove 를 서버가 준다)
export const draftMarks = (after, edited) => markChange(
  String((after && after.script) || '').match(MARKS) || [],
  circledToMarkers(String(edited || '')).match(MARKS) || [],
  { noCue: (after && after.no_cue) || [], removable: (after && after.cue_remove) || 'blocked' },
)

const sameList = (a, b) => JSON.stringify(a) === JSON.stringify(b)

// [적용] 때 보낼 edit: 고친 칸 중 제안과 달라진 것만. 없으면 null. draft: { script?(①② 보이는 글), bullets?, columns?, texts? }
// removed: 미리보기에서 뺀 강조 (확인창에서 [강조 빼기]를 고른 것). no_cue 가 제안과 달라지면 같이 보낸다
export function applyEdit(after, draft, removed = []) {
  if (!after || !draft) return null
  const out = {}
  if (typeof draft.script === 'string' && circledToMarkers(draft.script.trim()) !== after.script) out.script = circledToMarkers(draft.script.trim())
  if (typeof draft.script === 'string') {
    const noCue = nextNoCue(after.no_cue || [], removed, circledToMarkers(draft.script))
    if (!sameList(noCue, after.no_cue || [])) out.no_cue = noCue
  }
  if (typeof draft.title === 'string' && draft.title.trim() !== after.title) out.title = draft.title.trim()
  const f = after.fields || {}
  if (draft.bullets && !sameList(draft.bullets, after.bullets)) out.bullets = draft.bullets.map((x) => x.trim())
  if (draft.columns && !sameList(draft.columns, f.columns)) out.columns = draft.columns.map((x) => x.trim())
  if (draft.texts && !sameList(draft.texts, f.texts)) out.texts = draft.texts.map((r) => r.map((x) => x.trim()))
  return Object.keys(out).length ? out : null
}

// [대본도 맞추기] (11/27): 표 칸을 고쳤으면 고친 표(와 고친 대본)를 보내 대본만 다시 받는다. 표 칸을 안 고쳤으면 null (버튼을 띄우지 않는다)
const TABLE_EDIT_KEYS = ['bullets', 'columns', 'texts']
export function syncEdit(after, draft) {
  const edit = applyEdit(after, draft)
  return edit && TABLE_EDIT_KEYS.some((k) => k in edit) ? edit : null
}
// 마지막으로 맞춘 표와 같은지 보는 열쇠 (대본은 빼고 표 칸만. 맞춘 뒤 대본을 고쳐도 버튼이 다시 뜨지 않는다)
export const syncKey = (edit) => (edit ? JSON.stringify(TABLE_EDIT_KEYS.map((k) => edit[k] || null)) : '')
export const ASSIST_SYNC_LABEL = '대본도 표에 맞추기'
export const ASSIST_SYNC_FAILED = '대본을 표에 맞추지 못했어요. 대본을 눌러 직접 고쳐 주세요'
export const syncErrorText = (code) => (code === 'assist_invalid' ? ASSIST_SYNC_FAILED : assistErrorText(code))

// 미리보기 표에 보일 줄: 바뀐 줄만 (그대로인 화면 종류·제목 등은 숨긴다, 11/27). 하나도 안 바뀌었으면(사진만 바꾼 제안 등) 모든 줄을 그대로 보인다
export const changedRows = (rows) => (rows.some((r) => r.changed) ? rows.filter((r) => r.changed) : rows)

// 서버 경고(대본 길이·문장 길이·강조 순서)와 안내(notes)를 사용자 문구로. 모르는 것은 보여 주지 않는다
export function noticeLines(proposal) {
  const out = []
  for (const w of (proposal && proposal.warnings) || []) {
    if (w && ['length_out_of_range', 'sentence_too_long', 'marker_order', 'cue_removed'].includes(w.kind)) out.push({ level: 'warn', text: checkMessage(w, 'warn') })
  }
  const notes = {
    photo_tone_differs: '사진은 영상의 색·분위기와 다르게 보일 수 있어요',
    photo_not_in_pptx: '사진을 넣으면 PPT 받기 파일에는 사진이 들어가지 않고, 새로 만들어지지도 않아요',
    display_terms_applied: '나만의 용어 사전의 표시 글자를 적용했어요', display_terms_skipped: '용어 사전의 표시 글자는 문장 규칙 때문에 적용하지 않았어요', subtitle_reset: '자막 크기는 이 화면에 맞게 기본으로 돌아가요', placement_reset: '화면 배치(옮긴 자리·크기)는 기본으로 돌아가요',
    cue_remove_blocked: '이 화면은 강조를 뺄 수 없어서 강조 표시를 그대로 뒀어요' }
  for (const n of (proposal && proposal.notes) || []) if (notes[n]) out.push({ level: 'info', text: notes[n] })
  if (proposal && proposal.image && proposal.voice_kept) out.push({ level: 'info', text: '목소리는 그대로 써요' })
  if (proposal && proposal.tts && proposal.tts.exceeded && proposal.tts.exceeded.length) out.push({ level: 'warn', text: '목소리를 새로 만드는 양이 한도를 넘어 적용할 수 없을 수 있어요' })
  return out
}

// 서버가 돌려주는 제안인지 (모양이 어긋나면 미리보기를 열지 않는다)
export const validProposal = (p) => Boolean(p && typeof p.proposal_id === 'string' && p.before && p.after && p.rerender)
