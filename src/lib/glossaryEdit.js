// "나만의 용어 사전" 화면의 순수 계산 (화면 그리기와 떨어진 함수). 서버 계약: GET/POST /api/glossary
// 서버 규칙(server/api/pronunciation.py, media/speech.py)을 미리 안내하는 것이고, 최종 판단은 항상 서버다.
import { readingError } from './pronunciation.js'

export const GLOSSARY_HASH = '#glossary'
export const GLOSSARY_LIMITS = { entries: 500, word: 40, say: 60, display: 60 }

// 표의 칸. 칸을 더 늘리려면 여기에 한 줄 더하고, 값은 행(row)의 같은 key 로 넣으면 된다.
// 화면은 대본 수정의 발음 교정처럼 낱말·읽는 법 두 칸 (발음 단어장). 표시 글자(display)는 화면에서 받지 않지만,
// 서버에 이미 있는 값은 그대로 읽고 고칠 때도 지우지 않는다 (buildEntries·saveEntries).
export const COLUMNS = [
  { key: 'word', label: '낱말', placeholder: '예: CNS', maxLength: GLOSSARY_LIMITS.word },
  { key: 'say', label: '읽는 법', placeholder: '예: 씨엔에스', maxLength: GLOSSARY_LIMITS.say },
]

const ENGLISH = /^[A-Za-z][A-Za-z0-9]*$/
const HANGUL = /[가-힣ㄱ-ㅎㅏ-ㅣ]/
const DIGITS = /^[0-9]+$/
const NUMTOKEN = /^(?:[vV][0-9]+(?:\.[0-9]+)+|[0-9]+(?:\.[0-9]+)?[xX×]|[0-9]+(?:[:/~][0-9]+)+)$/
const PHRASE = /^\S+(?: \S+)*$/

// 낱말 입력 확인. 문제가 없으면 null
export function wordError(value) {
  const v = typeof value === 'string' ? value.trim() : ''
  if (!v) return '낱말을 적어 주세요'
  if (v.length > GLOSSARY_LIMITS.word) return `낱말은 ${GLOSSARY_LIMITS.word}자까지 쓸 수 있어요`
  if (/[{}]/.test(v)) return '{ } 는 쓸 수 없어요'
  if (ENGLISH.test(v)) return null
  if (HANGUL.test(v) || DIGITS.test(v) || NUMTOKEN.test(v)) {
    return PHRASE.test(v) ? null : '띄어쓰기는 낱말 사이에 한 칸만 쓸 수 있어요'
  }
  return '영어는 영어·숫자만(영어로 시작), 그 밖에는 한글이 들어가거나 숫자만, 또는 v2.0·1:1 같은 표기여야 해요'
}

// 낱말 규칙에 맞는 글자인가 (읽는 법과 함께 쓰는 표시 글자는 서버가 이 규칙으로 확인한다: 목소리가 표시 글자에서도 읽는 법을 찾아야 해서)
const isTermForm = (v) => ENGLISH.test(v) || ((HANGUL.test(v) || DIGITS.test(v) || NUMTOKEN.test(v)) && PHRASE.test(v) && !/[{}]/.test(v))

// 표시 글자 입력 확인 (비어 있으면 통과: 선택). 문제가 없으면 null
export function displayError(value) {
  const v = typeof value === 'string' ? value : ''
  if (!v.trim()) return null
  if (v !== v.trim()) return '표시 글자 앞뒤의 빈칸을 지워 주세요'
  if (v.length > GLOSSARY_LIMITS.display) return `표시 글자는 ${GLOSSARY_LIMITS.display}자까지 쓸 수 있어요`
  if (/[{}\r\n\t]/.test(v)) return '표시 글자에는 { } 와 줄바꿈을 쓸 수 없어요'
  return null
}

// 새로 넣거나 고칠 때 확인: 읽는 법은 꼭 있어야 한다. 낱말·표시 글자·읽는 법 규칙, 새 낱말이면 상한. values: {word, display, say}.
// entries: {낱말: {say, display}}. editing: 고치는 중인 원래 낱말(없으면 새로 추가)
export function entryError(values, entries = {}, editing = null, max = GLOSSARY_LIMITS.entries) {
  const w = (values.word || '').trim()
  const shown = (values.display || '').trim()
  const say = (values.say || '').trim()
  const err = wordError(w) || displayError(values.display) || (say ? readingError(say) : null)
  if (err) return err
  if (!say) return '읽는 법을 적어 주세요'
  if (shown && say && !isTermForm(shown)) return '표시 글자와 읽는 법을 함께 쓰려면 표시 글자가 영어(영어로 시작)·숫자, 또는 한글이 들어간 낱말이어야 해요 (예: LG CNS처럼 띄어 쓴 영어는 읽는 법 없이 쓰세요)'
  const exists = Object.prototype.hasOwnProperty.call(entries, w)
  if (exists && w !== editing) return '이미 있는 낱말이에요. 목록에서 [수정]을 눌러 고쳐 주세요'
  if (!exists && editing === null && Object.keys(entries).length >= max) return `용어는 ${max}개까지 둘 수 있어요. 안 쓰는 용어를 지워 주세요`
  return null
}

// 서버 응답 {glossary: {낱말: 읽는 법}, display?: {낱말: 표시 글자}} -> {낱말: {say, display}} (옛 응답은 display 가 없다)
export function buildEntries(glossary = {}, display = {}) {
  const out = {}
  for (const [word, say] of Object.entries(glossary || {})) out[word] = { say, display: '' }
  for (const [word, shown] of Object.entries(display || {})) out[word] = { say: out[word] ? out[word].say : '', display: shown }
  return out
}

// {낱말: {say, display}} -> [{word, say, display}] 영어·숫자로 시작하는 낱말(대소문자 무시) 먼저, 그다음 한글 순. 브라우저 언어 설정과 상관없이 같은 순서
const startsKo = (w) => (HANGUL.test(w[0]) ? 1 : 0)
const lower = (w) => w.toLowerCase()
export function sortEntries(entries = {}) {
  return Object.entries(entries || {})
    .map(([word, v]) => ({ word, say: (v && v.say) || '', display: (v && v.display) || '' }))
    .sort((a, b) => startsKo(a.word) - startsKo(b.word) || (lower(a.word) < lower(b.word) ? -1 : lower(a.word) > lower(b.word) ? 1 : a.word < b.word ? -1 : a.word > b.word ? 1 : 0))
}

// POST /api/glossary 에 보낼 entries. 새 모양 {낱말: {say, display}} (비운 칸은 null). 낱말을 바꾸면 옛 낱말은 null(삭제)로 함께 보낸다
export function saveEntries(values, editing = null) {
  const w = values.word.trim()
  const out = {}
  if (editing !== null && editing !== w) out[editing] = null
  out[w] = { say: (values.say || '').trim() || null, display: (values.display || '').trim() || null }
  return out
}
// 목록 검색: 낱말이나 읽는 법에 검색어가 들어 있는 줄만 (영어는 대소문자 무시, 앞뒤 빈칸 무시). 검색어가 비면 그대로
export function filterEntries(rows = [], query = '') {
  const q = (query || '').trim().toLowerCase()
  if (!q) return rows
  return rows.filter((r) => r.word.toLowerCase().includes(q) || (r.say || '').toLowerCase().includes(q))
}

// 등록한 용어 목록을 쪽으로 나눈다 (‹ 1 / 3 ›). 한 쪽 5개: 화면을 내리지 않고 추가 칸과 목록이 한눈에 보이게. 쪽 번호는 0부터
export const PAGE_SIZE = 5
export const pageCount = (n, size = PAGE_SIZE) => Math.max(1, Math.ceil(n / size))
// 지워서 쪽 수가 줄거나 검색으로 결과가 줄면 마지막 쪽으로 당긴다
export const clampPage = (page, n, size = PAGE_SIZE) => Math.min(Math.max(0, page), pageCount(n, size) - 1)
// 낱말이 있는 쪽 (추가·수정한 낱말로 넘어갈 때). 목록에 없으면 null
export function pageOfWord(rows = [], word, size = PAGE_SIZE) {
  const i = rows.findIndex((r) => r.word === word)
  return i < 0 ? null : Math.floor(i / size)
}

export const deleteEntries = (word) => ({ [word]: null })

export const LEAVE_TEXT = '저장하지 않은 입력이 있어요. 지금 나가면 그 입력이 사라져요. 나갈까요?'

// 저장하지 않은 입력이 있는가: 새로 추가 줄에 글이 있거나, 고치는 중인 줄이 원래 값과 다르다. entries: {낱말: {say, display}}
export function hasUnsaved(draft = {}, editing = null, editValues = {}, entries = {}) {
  if (COLUMNS.some((c) => (draft[c.key] || '').trim())) return true
  if (editing === null) return false
  const cur = entries[editing]
  if (!cur) return false
  return COLUMNS.some((c) => (editValues[c.key] || '').trim() !== (c.key === 'word' ? editing : (cur[c.key] || '')))
}

// 서버 오류 코드 -> 쉬운 말 (그 밖의 코드는 format.js 의 errorText 로)
const CODE_TEXT = {
  glossary_invalid: '낱말·표시 글자·읽는 법을 확인해 주세요. 영어 낱말은 영어로 시작하고, 표시 글자나 읽는 법 중 하나는 있어야 하고, { } 는 쓸 수 없어요. 표시 글자와 읽는 법을 함께 쓰면 표시 글자는 영어·숫자 또는 한글이 든 낱말이어야 해요',
  glossary_too_large: `용어가 너무 많거나 너무 길어요. 최대 ${GLOSSARY_LIMITS.entries}개까지, 낱말은 ${GLOSSARY_LIMITS.word}자, 표시 글자와 읽는 법은 ${GLOSSARY_LIMITS.say}자까지예요`,
}
export const glossaryErrorText = (code, fallback) => CODE_TEXT[code] || (fallback ? fallback(code) : `저장하지 못했어요 (코드: ${code})`)
