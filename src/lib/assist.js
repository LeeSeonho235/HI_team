// AI 도우미 (대본 수정 화면의 ✦ 버튼): 화면에 보이는 문구와 순수 계산. 모델·회사 이름은 어떤 문구에도 쓰지 않는다 ("도우미"로만 부른다).
import { errorText } from './format.js'
import { checkMessage, formatDuration } from './sceneScript.js'

export const ASSIST_MAX_CHARS = 200
export const ASSIST_NOTICE = '이 도우미는 준비된 화면 템플릿 안에서 이 장면의 화면 글과 대본만 바꿔줘요. 이미지·화면 모양 변경은 안 돼요.'
export const ASSIST_PLACEHOLDER = '예: 이 장면을 단계별로 보여 주세요' // 예전 문구 (화면은 assistTarget.js 의 assistPlaceholder 를 쓴다)
// 도우미 안내문 (접이식 "자세히 보기" 안). 장면이라는 말로 통일한다
export const ASSIST_CAN = '되는 것: 한 번에 한 장면씩, 고른 장면의 화면 종류 바꾸기, 화면 글과 대본 고치기, 사진 한 장 넣기·빼기'
export const ASSIST_CANT = '안 되는 것: 장면 추가·삭제, 색·모양 직접 바꾸기, 영상·음악 넣기, 자료와 상관없는 요청'
export const ASSIST_PHOTO_RIGHTS = '사용 권한이 있는 이미지만 올려 주세요'
const NO_ASSIST = new Set(['image_focus', 'slide_image']) // 그림이 들어간 화면은 도우미로 바꾸지 않는다 (서버도 거절한다)

export const canAssist = (scene) => Boolean(scene) && !NO_ASSIST.has(scene.template)

// 요청 글 상태: ok 일 때만 [부탁하기]를 누를 수 있다 (앞뒤 공백은 서버도 뺀다)
export function promptState(text) {
  const t = String(text || '').trim()
  return { len: t.length, empty: t.length === 0, over: t.length > ASSIST_MAX_CHARS, ok: t.length > 0 && t.length <= ASSIST_MAX_CHARS }
}

export const assistErrorText = (code) => errorText(code)

// 미리보기의 "이웃 장면" 한 줄: rerender = {scenes, neighbors, estimate_sec}
export function rerenderText(rerender) {
  const r = rerender || {}
  const sec = Number.isFinite(r.estimate_sec) && r.estimate_sec > 0 ? r.estimate_sec : 30
  const time = `약 ${formatDuration(sec)}`
  return r.neighbors > 0
    ? `이웃 장면 ${r.neighbors}개도 다시 만들어져요 (장면 사이 효과가 달라져요) · ${time}`
    : `이 장면만 다시 만들어져요 · ${time}`
}

// 전/후 비교 줄: 화면 글(제목·항목)과 대본. 바뀐 줄만 changed
const joined = (v) => (v.bullets || []).join(' / ')
export function previewRows(before, after, kindName) {
  const rows = [
    { key: 'template', label: '화면 종류', before: kindName(before.template), after: kindName(after.template) },
    { key: 'title', label: '제목', before: before.title, after: after.title },
    { key: 'bullets', label: '화면 글', before: joined(before), after: joined(after) },
    { key: 'script', label: '대본', before: before.script, after: after.script },
  ]
  return rows.map((r) => ({ ...r, changed: r.before !== r.after }))
}

// 서버 경고(대본 길이·문장 길이)와 안내(notes)를 사용자 문구로. 모르는 것은 보여 주지 않는다
export function noticeLines(proposal) {
  const out = []
  for (const w of (proposal && proposal.warnings) || []) {
    if (w && (w.kind === 'length_out_of_range' || w.kind === 'sentence_too_long')) out.push({ level: 'warn', text: checkMessage(w) })
  }
  const notes = {
    photo_tone_differs: '사진은 영상의 색·분위기와 다르게 보일 수 있어요',
    photo_not_in_pptx: '사진을 넣으면 PPT 받기 파일에는 사진이 들어가지 않고, 새로 만들어지지도 않아요',
    display_terms_applied: '나만의 용어 사전의 표시 글자를 적용했어요', display_terms_skipped: '용어 사전의 표시 글자는 문장 규칙 때문에 적용하지 않았어요', subtitle_reset: '자막 크기는 이 화면에 맞게 기본으로 돌아가요' }
  for (const n of (proposal && proposal.notes) || []) if (notes[n]) out.push({ level: 'info', text: notes[n] })
  if (proposal && proposal.image && proposal.voice_kept) out.push({ level: 'info', text: '목소리는 그대로 써요' })
  if (proposal && proposal.tts && proposal.tts.exceeded && proposal.tts.exceeded.length) out.push({ level: 'warn', text: '목소리를 새로 만드는 양이 한도를 넘어 적용할 수 없을 수 있어요' })
  return out
}

// 서버가 돌려주는 제안인지 (모양이 어긋나면 미리보기를 열지 않는다)
export const validProposal = (p) => Boolean(p && typeof p.proposal_id === 'string' && p.before && p.after && p.rerender)
