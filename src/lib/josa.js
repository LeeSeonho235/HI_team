// 한글 받침에 맞는 조사 고르기. 단어 끝의 따옴표·괄호는 건너뛰고 마지막 "읽히는" 글자로 판정한다.
// 모르는 끝(기호·한자 등)은 "을(를)" 처럼 둘 다 적는다.

const TRAIL = /[\s'"‘’“”`´「」『』《》〈〉()[\]{}<>.,!?…·~:;*_-]+$/
const DIGIT_FINAL = new Set(['0', '1', '3', '6', '7', '8']) // 영·일·삼·육·칠·팔 (받침 있음)
const LATIN_FINAL = new Set(['l', 'm', 'n', 'r']) // 엘·엠·엔·알 (받침 있음)

// 받침이 있으면 true, 없으면 false, 판정할 수 없으면 null
export function hasBatchim(word) {
  const s = String(word == null ? '' : word).replace(TRAIL, '')
  if (!s) return null
  const ch = s[s.length - 1]
  const code = ch.charCodeAt(0)
  if (code >= 0xac00 && code <= 0xd7a3) return (code - 0xac00) % 28 !== 0
  if (/[0-9]/.test(ch)) return DIGIT_FINAL.has(ch)
  if (/[a-z]/i.test(ch)) return LATIN_FINAL.has(ch.toLowerCase())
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
