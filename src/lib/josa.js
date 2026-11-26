// 한글 받침에 맞는 조사 고르기. 단어 끝의 따옴표·괄호는 건너뛰고 마지막 "읽히는" 글자로 판정한다.
// 모르는 끝(기호·한자 등)은 "을(를)" 처럼 둘 다 적는다.

const TRAIL = /[\s'"‘’“”`´「」『』《》〈〉()[\]{}<>.,!?…·~:;*_-]+$/
const DIGIT_FINAL = new Set(['0', '1', '3', '6', '7', '8']) // 영·일·삼·육·칠·팔 (받침 있음)
const LATIN_FINAL = new Set(['l', 'm', 'n', 'r']) // 엘·엠·엔·알 (받침 있음)
const VOWEL = /[aeiou]/

// 소문자로 끝나는 영어 낱말을 영어로 읽을 때 마지막 소리에 받침이 생기는지 (대강의 규칙, 2026-11-26)
// 받침 있음: Excel(엑셀) Zoom(줌) Python(파이썬) Spring(스프링) Slack(슬랙) App(앱) Chat(챗) Mac(맥) lib(립) Google(구글) Phone(폰)
// 받침 없음: Docker(도커) Cloud(클라우드) Desk(데스크) Test(테스트) Blog(블로그) GitHub(깃허브) Code(코드) Linux(리눅스)
function englishBatchim(w) {
  const last = w[w.length - 1]
  const prev = w[w.length - 2] === last ? w[w.length - 3] || '' : w[w.length - 2] // 겹친 글자(App·Webb)는 하나로 본다
  if ('lmn'.includes(last)) return true
  if (last === 'g') return prev === 'n'
  if (last === 'k') return VOWEL.test(prev) || prev === 'c'
  if ('ptc'.includes(last)) return VOWEL.test(prev)
  if (last === 'b') return VOWEL.test(prev) && !w.endsWith('hub')
  if (last === 'e') return 'lmn'.includes(prev)
  return false
}

// 받침이 있으면 true, 없으면 false, 판정할 수 없으면 null
export function hasBatchim(word) {
  const s = String(word == null ? '' : word).replace(TRAIL, '')
  if (!s) return null
  const ch = s[s.length - 1]
  const code = ch.charCodeAt(0)
  if (code >= 0xac00 && code <= 0xd7a3) return (code - 0xac00) % 28 !== 0
  if (/[0-9]/.test(ch)) return DIGIT_FINAL.has(ch)
  if (/[a-z]/i.test(ch)) {
    // 대문자로 끝나거나(PPT·API·ChatGPT) 한 글자·모음 없는 덩어리(GPT-4o 의 o, df, js)는 알파벳 이름으로 읽는다
    const run = s.match(/[A-Za-z]+$/)[0]
    if (/[A-Z]/.test(ch) || run.length < 2 || !/[aeiouy]/i.test(run)) return LATIN_FINAL.has(ch.toLowerCase())
    return englishBatchim(run.toLowerCase())
  }
  return null
}

// pick('주소', '을', '를') -> '를' 처럼 조사만 돌려준다 (받침 있으면 withFinal, 없으면 without, 모르면 "withFinal(without)")
export function pickJosa(word, withFinal, without) {
  const b = hasBatchim(word)
  return b === null ? `${withFinal}(${without})` : b ? withFinal : without
}

export const eulReul = (word) => pickJosa(word, '을', '를')
export const eunNeun = (word) => pickJosa(word, '은', '는')
export const iGa = (word) => pickJosa(word, '이', '가')

// 낱말 + 조사: withEulReul('주소 분포') -> '주소 분포를'
export const withEulReul = (word) => `${word}${eulReul(word)}`
