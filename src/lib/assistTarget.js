// AI 도우미의 "대상 장면": 요청 글 속의 장면 번호를 뽑는 순수 함수와 사진 파일 검사. 모델·회사 이름은 어떤 문구에도 쓰지 않는다.
//
// parseSceneNumber(text, total) -> { status, n?, numbers? }
//   none         번호가 없다 (드롭다운 값을 쓴다)
//   single       장면 하나 (n)
//   out_of_range 1~total 밖의 번호 (n)
//   multiple     여러 장면 ("2번과 3번", "2,3번", "2~3번") — 지원하지 않는다
//   all          전체 ("모든 장면", "전체 장면") — 지원하지 않는다
//   uncertain    번호가 여러 개인데 무슨 뜻인지 확실하지 않다 — 드롭다운 값을 쓴다

import { eulReul } from './josa.js'

// 고유어 수 (한, 두, 세, 네 ... 한 자리) 와 한자어 수
const NATIVE = { 한: 1, 하나: 1, 첫: 1, 두: 2, 둘: 2, 세: 3, 셋: 3, 석: 3, 서: 3, 네: 4, 넷: 4, 넉: 4, 너: 4, 다섯: 5, 여섯: 6, 일곱: 7, 여덟: 8, 아홉: 9 }
const NATIVE_TENS = { 열: 10, 스물: 20, 스무: 20, 서른: 30, 마흔: 40, 쉰: 50, 예순: 60, 일흔: 70, 여든: 80, 아흔: 90 }
const SINO = { 일: 1, 이: 2, 삼: 3, 사: 4, 오: 5, 육: 6, 칠: 7, 팔: 8, 구: 9 }

// "세", "열두", "스물한", "열", "다섯" 같은 고유어 수 -> 숫자 (모르면 null)
function nativeNumber(word) {
  if (NATIVE[word]) return NATIVE[word]
  for (const [tens, v] of Object.entries(NATIVE_TENS)) {
    if (word === tens) return v
    if (word.startsWith(tens)) {
      const rest = nativeNumber(word.slice(tens.length))
      if (rest && rest < 10) return v + rest
    }
  }
  return null
}

// "삼", "십", "십이", "이십삼" 같은 한자어 수 -> 숫자 (99까지, 모르면 null)
function sinoNumber(word) {
  if (SINO[word]) return SINO[word]
  const i = word.indexOf('십')
  if (i < 0) return null
  const head = word.slice(0, i)
  const tail = word.slice(i + 1)
  const tens = head === '' ? 1 : SINO[head]
  const ones = tail === '' ? 0 : SINO[tail]
  return tens && ones !== undefined ? tens * 10 + ones : null
}

const koreanNumber = (word) => nativeNumber(word) || sinoNumber(word)

const KO_WORD = '(?:스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|열|[일이삼사오육칠팔구]?십[일이삼사오육칠팔구]?|하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|한|두|세|네|첫|일|이|삼|사|오|육|칠|팔|구)(?:한|두|세|네|하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉)?'
// 장면 번호로 읽는 꼴: "3번", "3 번 장면", "3번째", "3장면", "세 번째 (장면)". 한글 수는 "번째"일 때만 ("이 장면", "이번 장면"의 이/번 을 번호로 읽지 않게).
// 뒤에 항목·문장·단계 같은 말이 오면 장면 번호가 아니다 ("2번째 항목")
const NOT_SCENE = '(?!\\s*(?:항목|문장|줄|칸|단계|글자))'
const MARK = new RegExp(`(\\d{1,3})\\s*(?:번째|째|번(?!째)|장면)(?:\\s*장면)?${NOT_SCENE}|(${KO_WORD})\\s*(?:번째|째)(?:\\s*장면)?${NOT_SCENE}`, 'g')
const ALL = /(?:전체|모든|모두|전부|각각의|각)\s*(?:장면|씬|슬라이드)|(?:장면|씬|슬라이드)\s*(?:전체|전부|모두)/
const JOIN = /^\s*(?:과|와|랑|이랑|하고|및|그리고|,|，|、|\/|~|∼|부터|에서)?\s*$/

function toNumber(token) {
  if (/^\d+$/.test(token)) return Number(token)
  return koreanNumber(token)
}

export function parseSceneNumber(text, total) {
  const t = String(text || '')
  if (ALL.test(t)) return { status: 'all' }
  const marks = []
  MARK.lastIndex = 0
  let m
  while ((m = MARK.exec(t)) !== null) {
    const n = toNumber(m[1] || m[2])
    if (n === null || n === undefined) continue
    marks.push({ n, start: m.index, end: m.index + m[0].length })
  }
  // "2,3번", "2·3번" 처럼 앞 숫자에 번 이 안 붙은 묶음: 번 이 붙은 숫자 바로 앞에 쉼표로 이어진 숫자
  const lead = /(\d{1,3})\s*[,，、·/~∼]\s*(\d{1,3})\s*(?:번째|째|번|장면)/g
  let l
  while ((l = lead.exec(t)) !== null) {
    if (Number(l[1]) !== Number(l[2])) return { status: 'multiple', numbers: [Number(l[1]), Number(l[2])] }
  }
  if (marks.length === 0) return { status: 'none' }
  const distinct = [...new Set(marks.map((x) => x.n))]
  if (distinct.length === 1) return finish(distinct[0], total)
  // 서로 다른 번호가 둘 이상: 접속하는 말로 이어졌으면 여러 장면, 아니면 확실하지 않다
  for (let i = 1; i < marks.length; i++) {
    const gap = t.slice(marks[i - 1].end, marks[i].start)
    if (marks[i].n !== marks[i - 1].n && JOIN.test(gap)) return { status: 'multiple', numbers: distinct }
  }
  return { status: 'uncertain', numbers: distinct }
}

function finish(n, total) {
  if (!Number.isInteger(n) || n < 1 || n > total) return { status: 'out_of_range', n }
  return { status: 'single', n }
}

// 요청 글이 열린 장면(currentN)이 아닌 다른 한 장면을 말했으면 그 번호, 아니면 null.
// 이때 [부탁하기]는 서버로 보내지 않고 그 장면으로 옮기기만 한다 (한 번 더 눌러야 보낸다). 범위 밖·여러 장면·불확실은 옮기지 않는다 (targetProblem 이 안내하거나 드롭다운 값을 쓴다).
// 미리보기를 보는 중(hasProposal)에는 옮기지 않는다: 예전 동작 그대로
export function sceneMoveTarget(parsed, currentN, hasProposal) {
  if (hasProposal || !parsed || parsed.status !== 'single') return null
  return parsed.n !== currentN ? parsed.n : null
}

// 옮긴 뒤 "[부탁하기]를 한 번 더 눌러 주세요" 안내를 보일 장면인지: 도우미가 바꿀 수 없는 장면(none)이나 사진을 올려야 하는 장면은 지금의 안내 문구만 보인다
export const movedNoteApplies = (support, hasFile) => Boolean(support) && support.kind !== 'none' && !(support.kind === 'photo' && !hasFile)
export const movedNoteText = (n) => `${n}번 장면으로 옮겼어요. [부탁하기]를 한 번 더 눌러 주세요`

// 번호 인식 결과를 사용자 문구로 (보낼 수 없는 경우만; 보낼 수 있으면 null)
export function targetProblem(parsed, total) {
  if (!parsed) return null
  if (parsed.status === 'out_of_range') return `그런 장면은 없어요. 1~${total}번 중에서 골라 주세요`
  if (parsed.status === 'multiple' || parsed.status === 'all') return '한 번에 한 장면씩 부탁해 주세요'
  return null
}

// ---------------------------------------------------------------- 대상 장면 드롭다운

// 미리보기 맨 위 문구: "3번 장면 '제목'을 바꿔요" (제목 끝 글자의 받침에 맞게 을/를)
export const targetLine = (t) => `${t.n}번 장면 '${t.title}'${eulReul(t.title)} 바꿔요`

export const sceneOptionLabel = (s) => `${s.n}번 · ${s.title}`

// 도우미가 이 장면에 할 수 있는 일: text(글·화면 종류 바꾸기), photo(사진이 있다: 사진 빼기 또는 새 사진으로 바꾸기만), none(할 수 없다)
export function assistSupport(scene) {
  if (!scene) return { kind: 'none', hasPhoto: false }
  if (scene.template === 'image_focus') return { kind: 'photo', hasPhoto: true }
  if (scene.template === 'slide_image') return { kind: 'none', hasPhoto: true }
  return { kind: 'text', hasPhoto: false }
}

// ---------------------------------------------------------------- 예시 문장 (번호는 지금 대상 장면)

// 화면 순서: 두 개씩 짝 — [단계별로][더 쉽게] / [표로][더 짧게] / [숫자 강조][사진] (도우미 창 폭에서 한 줄에 둘씩)
export const EXAMPLE_ACTIONS = [
  { key: 'steps', text: '단계별로 보여 주세요', josa: '을' },
  { key: 'easy', text: '더 쉽게 써 주세요', josa: '을' },
  { key: 'table', text: '표(비교)로 바꿔 주세요', josa: '을' },
  { key: 'short', text: '더 짧게 해 주세요', josa: '을' },
  { key: 'number', text: '숫자를 크게 강조해 주세요', josa: '의' },
]

// 장면 글(제목·화면 글·대본)에 숫자가 있는가: 없으면 [숫자를 크게 강조] 예시를 빼다 (강조할 숫자가 없어 도우미가 그대로 돌려준다, 11/27)
export function sceneHasNumber(scene) {
  if (!scene) return false
  const list = (v) => (Array.isArray(v) ? v.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))) : [])
  const texts = [scene.title, ...list(scene.items), ...list(scene.bullets), scene.script] // 장면 목록 응답은 화면 글을 items 로 준다
  return texts.some((t) => /[0-9０-９]/.test(String(t == null ? '' : t).replace(/\{\{e[0-9]+\}\}/g, ''))) // 강조 표시 {{e1}} 의 번호는 숫자가 아니다
}

// 표(비교)로 바꿀 만한 장면인가 (11/27): 도우미는 비교할 대상·기준이 없으면 그대로 돌려준다 (#251). 화면은 내용을 알 수 없어
// 확실히 안 되는 세 경우만 거른다. 항목이 1개 이하, 이미 표 화면, 강의의 첫 장면(도입)·마지막 장면(정리: 주제·배운 내용 나열)
// scenes: 장면 목록 (같은 lecture 안에서 첫·마지막을 본다)
export function sceneCanBeTable(scene, scenes = []) {
  if (!scene) return false
  if (!Array.isArray(scene.items) || scene.items.length < 2) return false
  if (scene.template === 'explain_table') return false
  const same = scenes.filter((s) => s && s.lecture === scene.lecture).map((s) => s.n)
  if (same.length > 1 && (scene.n === Math.min(...same) || scene.n === Math.max(...same))) return false
  return true
}

// hasNumber: 대상 장면에 숫자가 있는가 (false 면 숫자 강조 예시를 뺀다). canTable: 표로 바꿀 만한가 (false 면 표 예시를 뺀다).
// 넘기지 않으면 예전처럼 늘 보인다
export function exampleSentences(n, hasFile, hasNumber = true, canTable = true) {
  const out = EXAMPLE_ACTIONS.filter((a) => (hasNumber || a.key !== 'number') && (canTable || a.key !== 'table')).map((a) => ({ key: a.key, text: a.key === 'number' ? `${n}번 장면에서 숫자를 크게 강조해 주세요` : `${n}번 장면을 ${a.text}`, enabled: true }))
  out.push({ key: 'photo', text: `${n}번 장면에 이 사진을 넣어 주세요`, enabled: Boolean(hasFile) })
  return out
}

// 입력란 안 회색 안내: 무엇을 적으면 되는지만 (예시는 아래 [이렇게 해볼 수 있어요]에. 장면은 위 [장면 n ▾]에서 고르므로 번호는 넣지 않는다)
export const assistPlaceholder = () => '바꾸고 싶은 내용을 자유롭게 적어 주세요'

// ---------------------------------------------------------------- 사진 파일 검사 (서버의 검사와 같은 한도)

export const PHOTO_MAX_BYTES = 20 * 1024 * 1024 // 서버 media/images.py 의 MAX_IMAGE_BYTES 와 같다
const PHOTO_TYPES = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp' }

// 오류 코드(서버와 같은 이름) 또는 null
export function checkPhotoFile(file) {
  if (!file) return 'assist_image_invalid'
  const ext = String(file.name || '').split('.').pop().toLowerCase()
  const known = PHOTO_TYPES[ext]
  if (!known || (file.type && file.type !== known && !(ext === 'jpg' && file.type === 'image/jpeg'))) return 'assist_image_type'
  if (file.size > PHOTO_MAX_BYTES) return 'assist_image_too_large'
  if (file.size === 0) return 'assist_image_invalid'
  return null
}

// 붙여넣기로 온 이미지는 이름이 없거나 image.png 이다: 형식에서 이름을 만든다
export function namedPhoto(file) {
  if (!file) return file
  const hasExt = /\.[a-z0-9]+$/i.test(file.name || '')
  if (hasExt) return file
  const ext = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' }[file.type]
  return ext ? new File([file], `photo.${ext}`, { type: file.type }) : file
}
