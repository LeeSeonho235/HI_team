// 화면 글 고치기 (대본 수정 화면의 [화면 배치] → 연필): 고친 글이 칸에 들어가는지 (순수 함수, node --test).
// 줄 수 규칙은 렌더러 textBudget.ts 를 그대로 가져다 쓴다 (서버 media/text_budget.py 와 같은 예시 파일로 맞춰져 있다).
// 그래서 화면에서는 들어간다고 했는데 서버가 거절하거나, 그 반대가 생기지 않는다.
//   - 설명형: 칸마다 가장 작은 글자 단계(계약 한도)에서의 줄 수와 한도, 단어 중간에서 끊기는지. 템플릿 단계 함수(…Step)의 ok 도 함께 본다.
//   - 기본 템플릿: 칸마다 글자 수 한도 (서버가 GET …/stage 의 text_rules 로 준다)
//   - 제목: 40자 이내 (설명형·사진 화면은 60px 한 줄도)
// 결과 bad[]: {key: 'bullets.0' 같은 칸 이름, text, kind: 'over'|'chars'|'word'|'empty'|'total', n, max}
import {
  FLOW_TEXT_W, LIMITS, STEPS, TABLE_COL_TEXT_W, TABLE_TEXT_W, TEXT_W, calloutBadgeStep, calloutStep, checklistStep, contrastLabelStep, contrastStep,
  estimateLines, flowStep, hubStep, itemStep, linesStep, longestWordEm, tableStep, tableTextStep, titleFits, validMark,
} from '../../renderer/src/explainer/textBudget.ts'

export const TEXT_KEYS = ['title', 'bullets', 'columns', 'texts', 'hub', 'badge', 'labels']
const CONTRAST_DEFAULT_LABELS = ['잘못된 예', '올바른 예'] // 서버 CONTRAST_DEFAULT_LABELS, 렌더러 ExplainContrast.tsx 와 같다
const last = (arr) => arr[arr.length - 1]
const cap = (w, size) => w / size

// 화면 글만 모은 것 (stage props 에서): {title, bullets, columns?, texts?, hub?, badge?, labels?, marks?}
export function screenOf(props) {
  const out = { title: props.title ?? '', bullets: [...(props.bullets || [])] }
  for (const k of ['columns', 'hub', 'badge', 'marks', 'cells']) if (props[k] !== undefined) out[k] = structuredClone(props[k]) // marks·cells 는 검사용 (고치지 않는다)
  if (Array.isArray(props.texts)) out.texts = structuredClone(props.texts)
  if (props.template === 'explain_contrast') out.labels = Array.isArray(props.labels) ? [...props.labels] : [...CONTRAST_DEFAULT_LABELS]
  return out
}

// 칸 이름 'bullets.1', 'texts.0.2', 'hub' 의 글
export function slotText(screen, key) {
  const [k, a, b] = key.split('.')
  const v = screen[k]
  if (a === undefined) return typeof v === 'string' ? v : ''
  if (b === undefined) return Array.isArray(v) ? (v[Number(a)] ?? '') : ''
  return Array.isArray(v) && Array.isArray(v[Number(a)]) ? (v[Number(a)][Number(b)] ?? '') : ''
}

// 칸 하나의 글을 바꾼 새 화면 글 (줄바꿈은 빈칸으로, 앞뒤 공백 그대로: 입력 중이라)
export function withSlot(screen, key, value) {
  const text = String(value).replace(/\s*[\r\n]+\s*/g, ' ')
  const [k, a, b] = key.split('.')
  const out = structuredClone(screen)
  if (a === undefined) out[k] = text
  else if (b === undefined) out[k][Number(a)] = text
  else out[k][Number(a)][Number(b)] = text
  return out
}

// 서버에 보낼 바뀐 칸만 (앞뒤 공백 정리). 바뀐 게 없으면 null. marks 는 서버가 고친 글에 맞춘다 (보내지 않는다)
export function changedScreen(base, now) {
  const clean = (v) => (typeof v === 'string' ? v.trim() : Array.isArray(v) ? v.map(clean) : v)
  const out = {}
  for (const k of TEXT_KEYS) {
    if (now[k] === undefined) continue
    if (JSON.stringify(clean(now[k])) !== JSON.stringify(clean(base[k]))) out[k] = clean(now[k])
  }
  return Object.keys(out).length ? out : null
}

// 화면 글 고친 것을 렌더러 props 에 넣는다 (미리보기). 강조 낱말은 글에 남아 있을 때만 렌더러가 그린다 (validMark)
export const applyScreen = (props, screen) => (screen ? { ...props, ...screen } : props)

function push(bad, key, text, kind, n, max) {
  if (!bad.some((b) => b.key === key)) bad.push({ key, text, kind, n, max })
}
// 칸 글이 비었거나, 한도 줄 수를 넘거나, 단어가 한 줄 폭을 넘는지 (설명형 칸 하나)
function lineSlot(bad, key, text, capEm, maxLines, opts = {}) {
  if (!text.trim()) return push(bad, key, text, 'empty')
  const n = estimateLines(text, capEm, opts.mark ?? null)
  if (n > maxLines) return push(bad, key, text, 'over', n, maxLines)
  if (opts.word && longestWordEm(text, opts.mark ?? null) > capEm) push(bad, key, text, 'word')
}
// 여러 칸 합계 줄 수: 넘으면 모든 칸에 표시
function totalLines(bad, keys, texts, capEm, maxTotal, marks) {
  const sum = texts.reduce((a, t, i) => a + estimateLines(t, capEm, marks ? validMark(t, marks[i]) : null), 0)
  if (sum > maxTotal) keys.forEach((k, i) => push(bad, k, texts[i], 'total', sum, maxTotal))
}

// 화면 글 검사: template, screen(화면 글), rules(서버 text_rules: {title_chars, item_chars[]}) → {ok, bad}
export function checkScreen(template, screen, rules = {}) {
  const bad = []
  const title = screen.title ?? ''
  const bullets = screen.bullets || []
  const titleMax = rules.title_chars ?? 40
  if (!title.trim()) push(bad, 'title', title, 'empty')
  else if (title.trim().length > titleMax) push(bad, 'title', title, 'chars', title.trim().length, titleMax)
  else if (template.startsWith('explain_') && !titleFits(title.trim())) push(bad, 'title', title, 'over', 2, 1) // 설명형만 (서버 check_explainer 와 같다)
  const keys = bullets.map((_, i) => `bullets.${i}`)
  bullets.forEach((b, i) => { if (!b.trim()) push(bad, keys[i], b, 'empty') })
  let stepOk = true
  switch (template) {
    case 'explain_lines': {
      const s = last(STEPS.lines).size
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.lines, s), LIMITS.lines.maxLinesEach, { mark: validMark(b, screen.marks?.[i]) }))
      totalLines(bad, keys, bullets, cap(TEXT_W.lines, s), LIMITS.lines.maxLinesTotal, screen.marks)
      stepOk = linesStep(bullets, screen.marks).ok
      break
    }
    case 'explain_checklist': {
      const s = last(STEPS.checklist).size
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.checklist, s), LIMITS.checklist.maxLinesEach))
      totalLines(bad, keys, bullets, cap(TEXT_W.checklist, s), LIMITS.checklist.maxLinesTotal)
      stepOk = checklistStep(bullets).ok
      break
    }
    case 'explain_callout': {
      const s = last(STEPS.callout).size
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.callout, s), LIMITS.callout.maxLinesEach, { mark: validMark(b, screen.marks?.[i]) }))
      totalLines(bad, keys, bullets, cap(TEXT_W.callout, s), LIMITS.callout.maxLinesTotal, screen.marks)
      lineSlot(bad, 'badge', screen.badge ?? '', cap(TEXT_W.badge, last(STEPS.badge).size), LIMITS.callout.badgeMaxLines)
      stepOk = calloutStep(bullets, screen.marks).ok && calloutBadgeStep(screen.badge ?? '').ok
      break
    }
    case 'explain_fanout': {
      lineSlot(bad, 'hub', screen.hub ?? '', cap(TEXT_W.hub, last(STEPS.hub).size), LIMITS.fanout.hubMaxLines, { word: true })
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.item, last(STEPS.item).size), LIMITS.fanout.itemMaxLines))
      stepOk = hubStep(screen.hub ?? '').ok && itemStep(bullets).ok
      break
    }
    case 'explain_flow': {
      const w = FLOW_TEXT_W[bullets.length] ?? FLOW_TEXT_W[LIMITS.flow.maxItems]
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(w, last(STEPS.flow).size), LIMITS.flow.maxLines, { word: true }))
      stepOk = flowStep(bullets).ok
      break
    }
    case 'explain_contrast': {
      bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.contrast, last(STEPS.contrast).size), LIMITS.contrast.maxLinesEach, { word: true }))
      const labels = screen.labels || CONTRAST_DEFAULT_LABELS
      labels.forEach((t, i) => lineSlot(bad, `labels.${i}`, t, cap(TEXT_W.contrastLabel, last(STEPS.contrastLabel).size), LIMITS.contrast.labelMaxLines))
      stepOk = contrastStep(bullets).ok && contrastLabelStep(labels).ok
      break
    }
    case 'explain_table': {
      const columns = screen.columns || []
      const L = LIMITS.table
      if (Array.isArray(screen.texts)) {
        const w = TABLE_TEXT_W[columns.length] ?? TABLE_TEXT_W[L.maxCols]
        bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(w, last(STEPS.tableRow).size), L.rowMaxLines))
        columns.forEach((c, i) => lineSlot(bad, `columns.${i}`, c, cap(w, last(STEPS.tableCol).size), L.colMaxLines))
        screen.texts.forEach((row, r) => row.forEach((t, c) => {
          if (t.trim()) lineSlot(bad, `texts.${r}.${c}`, t, cap(w, last(STEPS.tableCell).size), L.cellMaxLines, { word: true })
        }))
        stepOk = tableTextStep(bullets, columns, screen.texts).ok
      } else {
        const colW = TABLE_COL_TEXT_W[columns.length] ?? TABLE_COL_TEXT_W[L.maxCols]
        bullets.forEach((b, i) => lineSlot(bad, keys[i], b, cap(TEXT_W.tableRow, last(STEPS.tableRow).size), L.rowMaxLines))
        columns.forEach((c, i) => lineSlot(bad, `columns.${i}`, c, cap(colW, last(STEPS.tableCol).size), L.colMaxLines))
        stepOk = tableStep(bullets, columns, screen.cells).ok
      }
      break
    }
    default: { // 기본 템플릿: 칸마다 글자 수 (서버 max_item_chars)
      const limits = rules.item_chars || []
      bullets.forEach((b, i) => {
        const max = limits[i]
        if (max && b.trim().length > max) push(bad, keys[i], b, 'chars', b.trim().length, max)
      })
    }
  }
  return { ok: bad.length === 0 && stepOk, bad }
}

const excerpt = (t) => { const s = t.trim(); return s.length > 12 ? `${s.slice(0, 12)}…` : s }
// 화면에 띄우는 한 줄 (시안 문구): 글이 칸을 넘쳐요: "…" 2줄 (1줄까지), … 줄여야 적용할 수 있어요
export function screenMessage(result) {
  if (!result || result.ok) return ''
  const parts = []
  for (const b of result.bad) {
    if (b.kind === 'empty') { if (!parts.includes('비어 있는 글')) parts.push('비어 있는 글'); continue }
    if (b.kind === 'total') { const p = `합계 ${b.n}줄 (${b.max}줄까지)`; if (!parts.includes(p)) parts.push(p); continue }
    if (b.kind === 'over') parts.push(`"${excerpt(b.text)}" ${b.n}줄 (${b.max}줄까지)`)
    else if (b.kind === 'chars') parts.push(`"${excerpt(b.text)}" ${b.n}자 (${b.max}자까지)`)
    else if (b.kind === 'word') parts.push(`"${excerpt(b.text)}" 긴 낱말이 한 줄에 안 들어가요`)
  }
  if (!parts.length) parts.push('칸에 들어가지 않는 글')
  return `글이 칸을 넘쳐요: ${parts.join(', ')}. 줄여야 적용할 수 있어요`
}

// 다시 만들 목록에 화면 글을 더한다: [{n, script?, subtitle?, no_cue?, placement?}] + {n: 바뀐 칸} → screen 은 서버 본문에 그대로 펼친다
export function mergeScreens(queue, screens) {
  const byN = new Map((queue || []).map((q) => [q.n, { ...q }]))
  for (const [k, v] of Object.entries(screens || {})) {
    if (!v) continue
    const n = Number(k)
    byN.set(n, { ...(byN.get(n) || { n }), screen: v })
  }
  return [...byN.values()].sort((a, b) => a.n - b.n)
}
