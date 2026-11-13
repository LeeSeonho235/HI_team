// "나만의 용어 사전" 화면의 순수 계산 (화면 그리기와 떨어진 함수). 서버 계약: GET/POST /api/glossary
// 서버 규칙(server/api/pronunciation.py, media/speech.py)을 미리 안내하는 것이고, 최종 판단은 항상 서버다.
import { readingError } from './pronunciation.js'

export const GLOSSARY_HASH = '#glossary'
export const GLOSSARY_LIMITS = { entries: 500, word: 40, say: 60 }
export const SAY_NOTE = '영상 목소리에 적용돼요. 이미 만든 영상은 다시 만들 때 반영돼요'

// 표의 칸. 칸을 더 늘리려면(예: 2단계의 "표시 글자") 여기에 한 줄 더하고 값을 rows 에 같이 넣으면 된다.
export const COLUMNS = [
  { key: 'word', label: '낱말', placeholder: '예: ElevenLabs', maxLength: GLOSSARY_LIMITS.word },
  { key: 'say', label: '읽는 법', placeholder: '예: 일레븐랩스', maxLength: GLOSSARY_LIMITS.say, note: SAY_NOTE },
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

// 새로 넣거나 고칠 때 확인: 낱말·읽는 법 규칙, 새 낱말이면 상한. glossary: {낱말: 읽는 법}. editing: 고치는 중인 원래 낱말(없으면 새로 추가)
export function entryError(word, say, glossary = {}, editing = null, max = GLOSSARY_LIMITS.entries) {
  const w = (word || '').trim()
  const err = wordError(w) || readingError(say)
  if (err) return err
  const exists = Object.prototype.hasOwnProperty.call(glossary, w)
  if (exists && w !== editing) return '이미 있는 낱말이에요. 목록에서 [수정]을 눌러 고쳐 주세요'
  const count = Object.keys(glossary).length
  if (!exists && editing === null && count >= max) return `용어는 ${max}개까지 둘 수 있어요. 안 쓰는 용어를 지워 주세요`
  return null
}

// {낱말: 읽는 법} -> [{word, say}] 영어·숫자로 시작하는 낱말(대소문자 무시) 먼저, 그다음 한글 순. 브라우저 언어 설정과 상관없이 같은 순서
const startsKo = (w) => (HANGUL.test(w[0]) ? 1 : 0)
const lower = (w) => w.toLowerCase()
export function sortEntries(glossary = {}) {
  return Object.entries(glossary || {})
    .map(([word, say]) => ({ word, say }))
    .sort((a, b) => startsKo(a.word) - startsKo(b.word) || (lower(a.word) < lower(b.word) ? -1 : lower(a.word) > lower(b.word) ? 1 : a.word < b.word ? -1 : a.word > b.word ? 1 : 0))
}

// POST /api/glossary 에 보낼 entries. 새로 추가·읽는 법 수정: {낱말: 읽는 법}. 낱말을 바꾸면 옛 낱말은 null(삭제)로 함께 보낸다
export function saveEntries(word, say, editing = null) {
  const w = word.trim()
  const out = {}
  if (editing !== null && editing !== w) out[editing] = null
  out[w] = say.trim()
  return out
}
export const deleteEntries = (word) => ({ [word]: null })

// 서버 오류 코드 -> 쉬운 말 (그 밖의 코드는 format.js 의 errorText 로)
const CODE_TEXT = {
  glossary_invalid: '낱말이나 읽는 법을 확인해 주세요. 영어 낱말은 영어로 시작하고, 읽는 법은 비워 둘 수 없고 { } 는 쓸 수 없어요',
  glossary_too_large: `용어가 너무 많거나 너무 길어요. 최대 ${GLOSSARY_LIMITS.entries}개까지, 낱말은 ${GLOSSARY_LIMITS.word}자, 읽는 법은 ${GLOSSARY_LIMITS.say}자까지예요`,
}
export const glossaryErrorText = (code, fallback) => CODE_TEXT[code] || (fallback ? fallback(code) : `저장하지 못했어요 (코드: ${code})`)
