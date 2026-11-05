// 발음 교정 화면의 계산 (화면 그리기와 떨어진 순수 함수): 음성 글자를 바뀐 낱말·확인 필요 낱말·일반 글로 나눈다.
// 서버 계약: GET /api/jobs/{id}/pronunciation 의 scenes[].speech_text, replacements[].speech([시작, 끝]), unsure[].word

const escape = (w) => w.replace(/[.*+?^${}()|[\]\\/-]/g, '\\$&')
// 확인 필요 낱말(영어 낱말, v2.0·1:1 같은 숫자·기호 표기)을 서버(media/pron_check.py)와 같은 경계로 찾는 패턴: 긴 낱말 먼저,
// 앞뒤가 영어·숫자가 아니고 뒤에 ".숫자"·":숫자" 같은 이어지는 표기가 없을 때만
function unsurePattern(words) {
  const list = [...new Set(words)].filter(Boolean).sort((a, b) => b.length - a.length)
  if (!list.length) return null
  return new RegExp(`(?<![A-Za-z0-9])(?<![0-9][.:/~-])(?:${list.map(escape).join('|')})(?![A-Za-z0-9])(?![.:/~-][0-9])`, 'g')
}

// [{text, kind: 'plain' | 'replaced' | 'unsure', word?, say?}]. replaced 는 사전·용어집으로 바꾼 낱말(say 가 화면에 보이는 글), unsure 는 확인 필요 낱말
export function speechSegments(scene, unsureWords = []) {
  if (!scene || typeof scene.speech_text !== 'string') return []
  const text = scene.speech_text
  const marks = (scene.replacements || [])
    .map((r) => ({ start: r.speech[0], end: r.speech[1], kind: 'replaced', word: r.word, say: r.say }))
  const pattern = unsurePattern(unsureWords)
  for (const m of pattern ? text.matchAll(pattern) : []) {
    const start = m.index
    const end = start + m[0].length
    if (!marks.some((r) => start < r.end && r.start < end)) marks.push({ start, end, kind: 'unsure', word: m[0] })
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

// 씬 번호 -> 그 씬에 있는 확인 필요 낱말 수 (씬 목록의 ⚠ 표시)
export function unsureByScene(unsure = []) {
  const counts = {}
  for (const u of unsure) for (const n of u.scenes || []) counts[n] = (counts[n] || 0) + 1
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

// 바뀌는 씬 안내 한 줄
export const scenesText = (scenes) => (scenes && scenes.length
  ? `씬 ${scenes.join(', ')}의 목소리를 다시 만들어요`
  : '지금 대본에는 이 낱말이 없어요. 저장해 두면 다음부터 이렇게 읽어요')

// 여러 줄 입력 → 한 번에 보낼 entries. 빈 줄은 건너뛰고, 문제가 있는 줄은 errors[줄 id] 에 문구를 둔다.
// 문제가 하나라도 있거나 적은 줄이 없으면 entries 는 null (적용하기를 막는다)
export const MAX_ROWS = 50 // 서버 api/pronunciation.MAX_ENTRIES
export function rowsToEntries(rows) {
  const entries = {}
  const errors = {}
  for (const r of rows) {
    const w = (r.word || '').trim()
    const s = (r.say || '').trim()
    if (!w && !s) continue
    if (!w) errors[r.id] = '낱말을 적어 주세요'
    else if (!s) errors[r.id] = '읽는 법을 적어 주세요'
    else if (readingError(s)) errors[r.id] = readingError(s)
    else if (entries[w] !== undefined) errors[r.id] = '같은 낱말이 위에 있어요'
    else entries[w] = s
  }
  const ok = Object.keys(entries).length > 0 && Object.keys(errors).length === 0
  return { entries: ok ? entries : null, errors, count: Object.keys(entries).length }
}
