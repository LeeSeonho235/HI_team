// 대본 수정 화면(SceneEditor)용 순수 함수 (React 없음). 테스트: sceneScript.test.js (node --test)
// 대본은 강조 마커 {{e1}}, {{e2}} … 를 품고 있다. 화면은 마커를 ①②로 보여 준다. 번호는 항목 번호라 다시 매기지 않는다 (순서만 바뀔 수 있다).

const MARKER = /\{\{e[1-9][0-9]*\}\}/
const MARKER_ID = /\{\{(e[1-9][0-9]*)\}\}/g
const ANY_MARKER = /\{\{[^}]*\}\}/g
export const CIRCLED = ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩']
export const DEFAULT_LIMITS = { length_tolerance: 0.1, max_length_ratio: 2.0, sentence_max_chars: 50 }

// "{{e1}}" 앞은 도입, "{{eN}}" 뒤부터 다음 마커 전까지가 N번 칸 (칸 수 = 항목 수 + 1)
export function splitScript(script, n, skip = []) {
  const s = script || ''
  const ids = [...s.matchAll(MARKER_ID)].map((m) => m[1]) // 대본에 나온 차례대로의 마커 번호 (e2, e1 … 일 수 있다)
  const parts = s.split(MARKER)
  // 모자란 칸은 대본에 없는 번호로 뒤에 빈 칸을 붙인다 (예전과 같다). 일부러 뺀 강조(skip = no_cue)는 칸을 만들지 않는다
  const want = n + 1 - skip.length
  for (let k = 1; parts.length < want && k <= n; k++) {
    if (!ids.includes(`e${k}`) && !skip.includes(`e${k}`)) { ids.push(`e${k}`); parts.push('') }
  }
  while (parts.length < want) parts.push('')
  const out = parts.slice(0, Math.max(want, 1))
  // 칸 i(1부터)의 마커 번호. 배열 비교(deepEqual)에 끼지 않게 보이지 않는 속성으로 붙인다
  Object.defineProperty(out, 'ids', { value: ids.slice(0, out.length - 1), enumerable: false })
  return out
}
// 칸을 이어 붙이며 마커를 다시 넣는다. 사용자는 {{ }}를 보지도 쓰지도 않는다.
// 칸마다 splitScript 가 기억한 번호를 그대로 쓴다 (순서를 바꾼 대본을 칸에 넣었다 빼도 번호가 차례대로 다시 매겨지지 않게.
// 다시 매기면 e번호가 다른 항목을 가리켜 다른 항목이 강조된다). 번호가 없으면 차례대로 (예전과 같다)
export const joinScript = (parts, ids = parts.ids) => parts.map((p, i) => (i === 0 ? '' : `{{${(ids && ids[i - 1]) || `e${i}`}}}`) + p).join('')
// 칸 i(1부터)가 가리키는 항목 번호 (1부터)
export const slotItem = (parts, i) => (parts.ids && parts.ids[i - 1] ? Number(parts.ids[i - 1].slice(1)) : i)

export const cleanScript = (s) => (s || '').replace(ANY_MARKER, '')
// 마커를 뺀 글자 수 (서버의 chars 와 같은 기준: 앞뒤 공백 제외)
export const countChars = (s) => cleanScript(s).trim().length
export const sentences = (s) => cleanScript(s).split(/(?<=[.?!])\s+/).map((x) => x.trim()).filter(Boolean)

export const itemLabel = (items, i) => `${CIRCLED[i - 1] || `${i}.`} ${items[i - 1] || ''}`.trim()

// 목표 글자 수의 허용 범위: 그 밖이면 경고, max 를 넘으면 거절
export function lengthRange(target, limits = DEFAULT_LIMITS) {
  const tol = limits.length_tolerance
  return {
    min: Math.ceil(target * (1 - tol)),
    max: Math.floor(target * (1 + tol)),
    hardMax: Math.floor(target * limits.max_length_ratio),
  }
}

// 타자 칠 때마다 보여 줄 숫자
export function draftStats(parts, scene, limits = DEFAULT_LIMITS) {
  const text = joinScript(parts)
  const chars = countChars(text)
  const range = lengthRange(scene.target_chars, limits)
  const lengthLevel = chars > range.hardMax ? 'err' : chars < range.min || chars > range.max ? 'warn' : 'ok'
  const longSentences = sentences(text).filter((s) => s.length > limits.sentence_max_chars).length
  const emptySlots = parts.filter((p, i) => i > 0 && !p.trim()).length
  return { text, chars, range, lengthLevel, longSentences, emptySlots }
}

// 고친 대본으로 다시 만들면 씬이 지금 영상보다 몇 초 달라지는지 (지금 씬의 글자당 시간으로 어림, 반올림)
export function lengthDeltaSec(scene, chars) {
  const now = countChars(scene.script)
  if (!now || !Number.isFinite(scene.duration_sec)) return 0
  return Math.round(((chars - now) * scene.duration_sec) / now)
}

// 화면에서만 하는 안내 (서버 검사에는 없음, 저장은 막지 않는다): 빈 항목 칸, 화면 글이 없는 칸
export function slotNotes(parts, items) {
  const notes = []
  parts.forEach((p, i) => {
    if (i === 0) return
    const item = slotItem(parts, i) // 순서를 바꾼 대본이면 칸 차례와 항목 번호가 다르다
    const name = items[item - 1]
    if (!p.trim()) notes.push({ level: 'warn', text: `${itemLabel(items, item)} 뒤에 말이 없어요. 말없이 강조만 지나가요` })
    else if (name && name !== '그림' && !p.includes(name)) {
      notes.push({ level: 'info', text: `${itemLabel(items, item)} 뒤 대본에 화면 글 “${name}”이 없어요. 같은 뜻이면 괜찮아요` })
    }
  })
  return notes
}

// 검사 결과(errors, warnings)의 kind → 문구. 서버는 숫자만 보낸다. level: 'warn' 이면 경고 목록의 문구 (저장은 된다)
export function checkMessage(v, level = 'error') {
  switch (v.kind) {
    case 'empty_script': return '대본이 비어 있어요'
    case 'too_long': return `${v.chars}자예요. 목표 ${v.target}자의 두 배(${v.max}자)를 넘으면 저장할 수 없어요`
    case 'marker_format':
    case 'marker_duplicate':
    case 'marker_set':
      return '강조 표시가 맞지 않아요. 처음 대본으로 되돌린 뒤 다시 고쳐 주세요'
    case 'marker_order':
      return level === 'warn'
        ? '강조 표시(①②…) 순서가 화면 순서와 달라요. 저장은 되지만, 이 화면은 말하는 순서대로 나타나서 흐름이 어색할 수 있어요'
        : '이 화면은 강조 표시(①②…)의 순서를 바꿀 수 없어요. 원래 순서로 돌려 주세요'
    case 'cue_removed': return `강조를 뺀 항목이 ${v.count}개 있어요. 저장은 되지만, 이 화면은 그 항목에 단계·확인 표시가 붙지 않을 수 있어요`
    case 'cue_remove_not_allowed': return '이 화면은 강조를 뺄 수 없어요. 뺀 강조 표시(①②…)를 다시 넣어 주세요'
    case 'no_cue_invalid': return '강조를 뺀 항목 정보가 맞지 않아요. 처음 대본으로 되돌린 뒤 다시 고쳐 주세요'
    case 'length_out_of_range': return `${v.chars}자예요. 목표는 ${v.min}~${v.max}자예요. 저장은 할 수 있어요`
    case 'sentence_too_long': return `${v.sentence}번째 문장이 ${v.chars}자예요 (${v.max}자 권장)`
    default: return `검사 항목: ${v.kind}`
  }
}

// 가짜 모드의 [검사]: 서버 check 응답과 같은 모양을 화면 규칙으로 흉내 낸다 (마커는 칸 나누기가 지키므로 보지 않는다)
export function fakeCheck(script, scene, limits = DEFAULT_LIMITS) {
  const chars = countChars(script)
  const target = scene.target_chars
  const range = lengthRange(target, limits)
  const errors = []
  const warnings = []
  if (!chars) errors.push({ kind: 'empty_script' })
  else if (chars > range.hardMax) errors.push({ kind: 'too_long', chars, max: range.hardMax, target })
  else if (chars < range.min || chars > range.max) {
    warnings.push({ kind: 'length_out_of_range', chars, target, min: range.min, max: range.max, direction: chars < range.min ? 'short' : 'long' })
  }
  sentences(script).forEach((s, i) => {
    if (s.length > limits.sentence_max_chars) warnings.push({ kind: 'sentence_too_long', sentence: i + 1, chars: s.length, max: limits.sentence_max_chars })
  })
  return { ok: errors.length === 0, changed: script.trim() !== scene.script.trim(), chars, target_chars: target, errors, warnings }
}

// 씬 목록의 "경고" 표시: 지금 저장된 대본이 분량·문장 기준을 벗어나는지
export function sceneHasWarning(scene, limits = DEFAULT_LIMITS) {
  const r = fakeCheck(scene.script, scene, limits)
  return r.errors.length > 0 || r.warnings.length > 0
}

// 영상 위치: 씬 시작, 또는 N번 칸이면 그 항목이 강조되는 순간
export function cueTime(scene, slot) {
  const cue = slot > 0 ? (scene.cues || [])[slot - 1] : null
  return scene.start_sec + (cue ? cue.t : 0)
}

// 초 → "m:ss"
export function formatClock(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '0:00'
  const t = Math.round(sec)
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`
}

// 초 → "42초" / "1분" / "1분 5초" (씬 목록의 씬 길이)
export function formatDuration(sec) {
  const t = Number.isFinite(sec) && sec > 0 ? Math.round(sec) : 0
  const m = Math.floor(t / 60)
  const s = t % 60
  if (!m) return `${s}초`
  return s ? `${m}분 ${s}초` : `${m}분`
}

// 편집 화면을 열 수 없을 때(editable: false)의 reason → 문구. 같은 코드가 check/edit 오류로도 오므로 errorText 도 이 문구를 쓴다
export const REASON_TEXT = {
  not_done: '아직 영상을 만드는 중이에요. 다 만든 뒤에 고칠 수 있어요',
  real_edit_not_supported: '진짜 목소리로 만든 영상은 아직 화면에서 고칠 수 없어요',
  flow_not_supported: '문서로 만든 영상의 대본 수정은 곧 지원돼요',
}
export const reasonText = (reason) => REASON_TEXT[reason] || `이 작업은 고칠 수 없어요 (${reason || '이유 없음'})`

// 따라 읽기: 대본의 문장마다 씬 안에서 몇 초에 시작하고 끝나는지 어림한다.
// 문장별 시간은 API에 없어서, 강조 항목 시간(cues)을 기준점으로 두고 그 사이는 글자 수에 비례해 나눈다
// (mock 음성은 글자 수로 길이를 정하므로 거의 맞는다).
// 반환: [{text, raw, from, to, slot, start, end}] — text 는 마커를 뺀 문장, raw 는 마커를 품은 원문, from/to 는 대본 안 위치,
// start/end 는 씬 시작 기준 초. 마커만 있고 글이 없는 조각은 문장으로 치지 않는다.
export function sentenceTimeline(script, durationSec, cues = []) {
  const src = script || ''
  const cleanPos = (i) => cleanScript(src.slice(0, i)).length
  const markers = [...src.matchAll(new RegExp(MARKER.source, 'g'))].map((m) => cleanPos(m.index))
  const anchors = [{ pos: 0, t: 0 }]
  markers.forEach((pos, i) => {
    const cue = cues[i]
    if (cue && Number.isFinite(cue.t)) anchors.push({ pos, t: cue.t })
  })
  anchors.push({ pos: cleanScript(src).length, t: durationSec })
  anchors.sort((a, b) => a.pos - b.pos || a.t - b.t)
  const timeAt = (pos) => {
    let k = 0
    while (k < anchors.length - 2 && anchors[k + 1].pos <= pos) k++
    const a = anchors[k]
    const b = anchors[k + 1]
    if (b.pos === a.pos) return b.t
    return a.t + ((pos - a.pos) / (b.pos - a.pos)) * (b.t - a.t)
  }
  const out = []
  for (const m of src.matchAll(/[^.?!]+[.?!]*/g)) {
    const raw = m[0].trim()
    const text = cleanScript(raw).trim()
    if (!text) continue
    const from = m.index + m[0].indexOf(raw)
    const to = from + raw.length
    // 시간과 칸은 마커를 뺀 글자 위치로: 문장 첫 글자(마커 뒤)부터 끝까지
    const startPos = cleanPos(from) + cleanScript(raw).indexOf(text)
    const endPos = startPos + text.length
    out.push({
      text, raw, from, to,
      slot: markers.filter((p) => p <= (startPos + endPos) / 2).length, // 문장 가운데 글자가 든 칸 (마커가 문장 중간에 있는 경우)
      start: timeAt(startPos),
      end: timeAt(endPos),
    })
  }
  return out
}

// 줄에서 바로 고치기: 마커 {{eN}} 를 동그라미 숫자(②)로 보여 주고, 고친 글을 다시 마커로 돌린다
export const markersToCircled = (raw) => raw.replace(/\{\{e([1-9][0-9]*)\}\}/g, (m, n) => CIRCLED[n - 1] || m)
export const circledToMarkers = (text) => text.replace(new RegExp(`[${CIRCLED.join('')}]`, 'g'), (c) => `{{e${CIRCLED.indexOf(c) + 1}}}`)
const markerList = (raw) => raw.match(new RegExp(MARKER.source, 'g')) || []
// 강조 표시가 그대로인가: 개수와 번호(집합)가 같으면 된다. 순서는 바꿔도 된다 (서버가 화면 종류별로 통과·경고·거절을 정한다)
const sameMarks = (a, b) => a.length === b.length && [...a].sort().join() === [...b].sort().join()
export const MARKS_CHANGED = '강조 표시(①②…)는 새로 넣거나 번호를 바꿀 수 없어요. 순서는 바꿔도 돼요'
export const CUE_REMOVE_BLOCKED = '이 화면은 강조를 뺄 수 없어요'
// 강조 표시가 어떻게 바뀌었나. opts: { noCue: 일부러 뺀 번호(이미 저장했거나 이번에 뺀), removable: 'free'|'warn'|'blocked' (서버 cue_remove) }
//   같은 번호 그대로(순서만 바뀜) → {}, 뺀 번호가 있으면 → { removed: [...] } (확인창을 띄운다), 막힌 화면이면 → { error }
//   새 번호를 넣거나 같은 번호를 두 번 쓰면 → { error }. 뺐던 번호(noCue)를 다시 넣는 것은 된다 (강조 되살리기)
// 기본값(removable 없음)은 예전처럼 빼기를 막는다
export function markChange(before, after, { noCue = [], removable = 'blocked' } = {}) {
  if (sameMarks(before, after)) return {}
  const b = new Set(before)
  const a = new Set(after)
  if (a.size !== after.length) return { error: MARKS_CHANGED } // 같은 번호 두 번
  const added = [...a].filter((m) => !b.has(m))
  if (added.some((m) => !noCue.includes(m.slice(2, -2)))) return { error: MARKS_CHANGED }
  const removed = [...b].filter((m) => !a.has(m)).map((m) => m.slice(2, -2))
  if (!removed.length) return {}
  if (removable === 'blocked') return { error: CUE_REMOVE_BLOCKED }
  return { removed }
}
// 저장할 no_cue: (지금까지 뺀 번호 + 이번에 뺀 번호) 중 대본에 다시 나오지 않는 것 (마커를 다시 넣으면 강조가 되살아난다). 번호 차례대로
export function nextNoCue(noCue, removed, script) {
  const present = new Set(markerList(script || '').map((m) => m.slice(2, -2)))
  return [...new Set([...(noCue || []), ...(removed || [])])].filter((id) => !present.has(id)).sort((x, y) => Number(x.slice(1)) - Number(y.slice(1)))
}
// 확인창 문구: "③ 강조를 뺄까요?" (여러 개면 "②③ 강조를 뺄까요?")
export const removeCueTitle = (ids) => `${ids.map((id) => CIRCLED[Number(id.slice(1)) - 1] || id).join('')} 강조를 뺄까요?`

// 문장 하나를 고친 대본. 강조 표시를 지우거나 더하면 {error} (한 문장 안에서 순서를 바꾸는 것은 된다)
export function replaceSentence(script, line, edited, opts) {
  const raw = circledToMarkers(edited.trim())
  const before = markerList(line.raw)
  const after = markerList(raw)
  const change = markChange(before, after, opts)
  if (change.error) return { error: change.error }
  if (before.length && !cleanScript(raw).trim()) return { error: '강조 표시가 있는 문장은 비울 수 없어요' }
  // 끝의 마침표(?!)를 지우면 다음 문장과 한 줄로 붙어 버린다 → 원래 끝맺음을 다시 붙여 그 줄에 남긴다
  const ending = (line.raw.match(/[.?!]+$/) || [''])[0]
  const kept = raw && ending && !/[.?!]$/.test(raw) ? raw + ending : raw
  return { script: script.slice(0, line.from) + kept + script.slice(line.to), ...(change.removed ? { removed: change.removed } : {}) }
}

// 줄 되돌리기: 지금 문장마다 저장된 대본의 어느 문장이었는지 (바뀌지 않은 줄, 짝을 알 수 없는 줄은 null)
// 그대로인 문장들을 기준점으로 맞추고, 그 사이에서 바뀐 문장 수가 같을 때만 순서대로 짝짓는다 (문장을 나누거나 합쳤으면 null)
export function baseLines(lines, baseLines) {
  const a = lines.map((l) => l.raw)
  const b = baseLines.map((l) => l.raw)
  const lcs = Array.from({ length: a.length + 1 }, () => Array.from({ length: b.length + 1 }, () => 0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  const out = Array.from({ length: a.length }, () => null)
  let i = 0
  let j = 0
  let gapA = []
  let gapB = []
  const flush = () => {
    if (gapA.length === gapB.length) gapA.forEach((k, m) => { out[k] = b[gapB[m]] })
    gapA = []
    gapB = []
  }
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      flush()
      i++
      j++
    } else if (j < b.length && (i >= a.length || lcs[i][j + 1] >= lcs[i + 1][j])) gapB.push(j++)
    else gapA.push(i++)
  }
  flush()
  return out
}

// 고쳐 둔 대본 script 와 서버에 저장된 대본 saved 를 문장 단위로 비교한다: 같은 문장을 순서대로 짝지은 뒤(LCS)
// script 쪽에만 남은 문장(고친 문장·새 문장, [{text, raw}])과 saved 쪽에만 남은 문장 수(고치기 전 문장·지운 문장)
export function changedLines(script, saved) {
  if (script === undefined || script === null || script === saved) return { added: [], removed: 0 }
  const a = sentenceTimeline(script, 0)
  const b = sentenceTimeline(saved, 0).map((l) => l.raw)
  const lcs = Array.from({ length: a.length + 1 }, () => Array.from({ length: b.length + 1 }, () => 0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] = a[i].raw === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  const added = []
  let i = 0
  let j = 0
  while (i < a.length) {
    if (j < b.length && a[i].raw === b[j]) {
      i++
      j++
    } else if (j < b.length && lcs[i][j + 1] >= lcs[i + 1][j]) {
      j++
    } else {
      added.push({ text: a[i].text, raw: a[i].raw })
      i++
    }
  }
  return { added, removed: b.length - lcs[0][0] }
}

// 씬 카드의 "문장 N개 고침": 서버에 저장된 대본과 비교해 아직 만들지 않은 수정만 센다.
// 고친 문장은 양쪽에 하나씩, 새 문장·지운 문장은 한쪽에만 남으므로 둘 중 큰 쪽
export function editedCount(script, saved) {
  const { added, removed } = changedLines(script, saved)
  return Math.max(added.length, removed)
}

// 줄을 고치는 동안(완료 전) 화면에 미리 보일 대본: 그 문장만 입력 중인 글로 바꾼다. 강조 표시가 깨진 입력이면 지금 대본 그대로
export function liveScript(script, line, edited) {
  if (!line) return script
  const res = replaceSentence(script, line, edited)
  return res.error ? script : res.script
}

// 줄 지우기: 새로 생긴 문장(저장된 대본에 짝이 없는 문장)을 대본에서 뺀다. 강조 표시가 든 문장은 지울 수 없다
export function removeSentence(script, line) {
  if (markerList(line.raw).length) return { error: '강조 표시(①②…)가 있는 문장은 지울 수 없어요' }
  const before = script.slice(0, line.from).replace(/[ \t]+$/, '')
  const after = script.slice(line.to).replace(/^[ \t]+/, '')
  const gap = before && after && !/\s$/.test(before) && !/^\s/.test(after) ? ' ' : ''
  return { script: before + gap + after }
}

// 전체 대본 칸에서 고친 대본 (①②로 보이는 글). 강조 표시를 지우거나 더하면 {error} (순서를 바꾸거나 다른 문장으로 옮기는 것은 된다)
export function replaceWholeScript(script, edited, opts) {
  const raw = circledToMarkers(edited)
  const change = markChange(markerList(script), markerList(raw), opts)
  if (change.error) return { error: change.error }
  return { script: raw, ...(change.removed ? { removed: change.removed } : {}) }
}

// 지금 재생 위치(씬 시작 기준 초)의 문장 번호. 씬 밖이면 -1
export function sentenceAt(timeline, t) {
  if (!timeline.length || t < 0 || t > timeline[timeline.length - 1].end + 0.5) return -1
  let i = 0
  while (i < timeline.length - 1 && t >= timeline[i + 1].start) i++
  return i
}
