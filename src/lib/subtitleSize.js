// 대본 수정 화면의 자막 크기·위치 (순수 함수, React 없음). 서버 규칙: server/media/subtitles.py, 화면 띠: renderer/src/subtitle/Subtitle.tsx
// 크기는 퍼센트 정수. 범위는 GET /scenes 의 장면별 subtitle {scale, min, max, step, default} 를 그대로 쓴다 (image_focus 는 max 100).
// 장면에 subtitle 필드가 없으면(자막을 화면에 넣지 않은 영상) 크기 컨트롤을 그리지 않는다.

export const BASE_LINE_CHARS = 34 // 기본 크기에서 한 줄 글자 수 (서버 MAX_LINE_CHARS)
const CANVAS_W = 1920
const CANVAS_H = 1080
// 1920x1080 에서 기본 크기(100%)의 띠: 글자 48, 줄 높이 60, 위아래 안쪽 12, 양옆 32, 모서리 8, 아래 여백 28 (아래 여백만 배율과 상관없다)
const BAND = { font: 48, line: 60, padY: 12, padX: 32, radius: 8, bottom: 28 }

// 장면의 크기·위치 범위. 서버가 보내지 않았으면 null (컨트롤 없음).
// liftMax: 크기(문자열 키)별 위치 최대 px (GET /scenes 의 lift_max). 예전 서버라 없으면 null 이고 위치는 0 으로 둔다
export function sizeRange(scene) {
  const s = scene && scene.subtitle
  if (!s || ![s.scale, s.min, s.max, s.step, s.default].every(Number.isFinite) || s.step <= 0 || s.min > s.max) return null
  const liftMax = s.lift_max && typeof s.lift_max === 'object' ? s.lift_max : null
  return { min: s.min, max: s.max, step: s.step, default: s.default, liftMax, liftStep: Number.isFinite(s.lift_step) && s.lift_step > 0 ? s.lift_step : 5 }
}

// 범위 안의 가장 가까운 단계 값 (숫자가 아니면 기본값)
export function clampSize(value, range) {
  if (!range) return null
  const v = Number(value)
  if (!Number.isFinite(v)) return range.default
  const snapped = range.min + Math.round((v - range.min) / range.step) * range.step
  return Math.min(range.max, Math.max(range.min, snapped))
}

// 그 크기에서 올릴 수 있는 최대 px (서버 표). 표가 없거나 그 크기가 없으면 0
export function liftMaxFor(range, scale) {
  const v = range && range.liftMax ? Number(range.liftMax[String(scale)]) : 0
  return Number.isFinite(v) && v > 0 ? v : 0
}

// 위치를 0 ~ 그 크기의 최대 사이 단계로 (내림: 최대를 넘지 않게)
export function clampLift(value, range, scale) {
  const v = Number(value)
  const top = liftMaxFor(range, scale)
  if (!Number.isFinite(v) || v <= 0 || top <= 0) return 0
  return Math.min(top, Math.floor(v / range.liftStep) * range.liftStep)
}

// 고른 모양 {scale, lift} 를 범위에 맞춘다. 크기를 키워 위치가 새 최대를 넘으면 최대로 맞춘다. 숫자 하나면 크기로 본다 (위치 0)
export function clampStyle(value, range) {
  if (!range) return null
  const v = value !== null && typeof value === 'object' ? value : { scale: value, lift: 0 }
  const scale = clampSize(v.scale, range)
  return { scale, lift: clampLift(v.lift, range, scale) }
}

export const sameStyle = (a, b) => (a === b) || Boolean(a && b && a.scale === b.scale && a.lift === b.lift)

export const sizeLabel = (scale) => `${scale}%`
export const liftLabel = (lift) => (lift > 0 ? `위로 ${lift}px` : '맨 아래')

// 크기에 맞는 한 줄 글자 수: 100 이하는 34, 넘으면 floor(34 / 배율) (서버 subtitle_max_line 과 같은 정수 계산)
export const maxLineChars = (scale) => (scale <= 100 ? BASE_LINE_CHARS : Math.floor((BASE_LINE_CHARS * 100) / scale))

// 영상 표시 크기(px)에서 1920x1080 화면이 실제로 그려지는 상자 (가로·세로 비가 다르면 가운데 맞춤, 남는 곳은 검은 띠)
export function videoBox(width, height) {
  if (!(width > 0) || !(height > 0)) return null
  const r = Math.min(width / CANVAS_W, height / CANVAS_H)
  return { r, left: (width - CANVAS_W * r) / 2, top: (height - CANVAS_H * r) / 2, width: CANVAS_W * r, height: CANVAS_H * r }
}

// 크기 scale(%)·위치 lift(px)의 1줄 띠를 표시 상자 안 px 로: 글자·줄 높이·안쪽 여백·모서리에 배율을 곱하고, 아래 여백 28 에 lift 를 더한다
export function bandStyle(scale, box, lift = 0) {
  const s = scale / 100
  const r = box.r
  return {
    fontSize: BAND.font * s * r,
    lineHeight: BAND.line * s * r,
    padY: BAND.padY * s * r,
    padX: BAND.padX * s * r,
    radius: BAND.radius * s * r,
    bottom: (BAND.bottom + lift) * r,
    top: (CANVAS_H - BAND.bottom - lift - (BAND.line + BAND.padY * 2) * s) * r, // 1줄 띠 윗변 (상자 기준)
  }
}

// 미리보기 글: 지금 문장의 첫 자막 근사치 (한 줄 글자 수 안에서 가장 늦은 공백까지, 공백이 없으면 글자 수에서 자른다)
export function previewText(sentence, scale) {
  const text = String(sentence || '').replace(/\s+/g, ' ').trim()
  const n = maxLineChars(scale)
  if (text.length <= n) return text
  const cut = text.lastIndexOf(' ', n)
  return (cut > 0 ? text.slice(0, cut) : text.slice(0, n)).trim()
}

// 입력하는 대로 반영하는 자막 (대본 수정 중): 문장을 한 줄 글자 수로 나눠 최대 LIVE_MAX_LINES 줄.
// 공백에서 나누고, 한 줄보다 긴 낱말은 글자 수에서 자른다. 줄이 넘치면 overflow (앞 두 줄만 lines 에)
export const LIVE_MAX_LINES = 2
export function subtitleLines(sentence, scale = 100) {
  const text = String(sentence || '').replace(/\s+/g, ' ').trim()
  const n = maxLineChars(scale)
  const all = []
  let line = ''
  for (let word of text ? text.split(' ') : []) {
    while (word.length > n) {
      if (line) {
        all.push(line)
        line = ''
      }
      all.push(word.slice(0, n))
      word = word.slice(n)
    }
    if (!word) continue
    if (!line) line = word
    else if (line.length + 1 + word.length <= n) line += ` ${word}`
    else {
      all.push(line)
      line = word
    }
  }
  if (line) all.push(line)
  return { lines: all.slice(0, LIVE_MAX_LINES), overflow: all.length > LIVE_MAX_LINES }
}

// 장면의 저장된 모양 {scale, lift} (서버 값), 고르는 중인 모양 (drafts 에 없으면 저장된 값). drafts 값은 {scale, lift} 또는 크기 숫자
export const savedSize = (scene) => {
  const range = sizeRange(scene)
  return range ? { scale: scene.subtitle.scale, lift: Number.isFinite(scene.subtitle.lift) ? scene.subtitle.lift : 0 } : null
}
export const draftSize = (scene, drafts) => {
  const range = sizeRange(scene)
  if (!range) return null
  return drafts && drafts[scene.n] !== undefined ? clampStyle(drafts[scene.n], range) : savedSize(scene)
}

// 고르는 중인 모양이 저장된 값과 다른 장면들: {씬 번호: {scale, lift}}
export function changedSizes(scenes, drafts) {
  const out = {}
  for (const s of scenes || []) {
    const v = draftSize(s, drafts)
    if (v !== null && !sameStyle(v, savedSize(s))) out[s.n] = v
  }
  return out
}

// "수정됨" 표시: 저장된 모양이 기본(크기 기본·위치 0)과 다르거나, 고르는 중인 모양이 저장된 값과 다르면
export function sizeEdited(scene, drafts) {
  const range = sizeRange(scene)
  if (!range) return false
  const saved = savedSize(scene)
  return saved.scale !== range.default || saved.lift !== 0 || !sameStyle(draftSize(scene, drafts), saved)
}

// [모든 장면에 적용]: 고를 수 있는 모든 장면에 같은 크기·위치 (장면마다 범위로 자른다: 그림 화면은 100% 까지, 위치 0)
export function applyToAll(scenes, drafts, value) {
  const out = { ...drafts }
  for (const s of scenes || []) {
    const range = sizeRange(s)
    if (range) out[s.n] = clampStyle(value, range)
  }
  return out
}

// 다시 만들 목록: 대본이 바뀐 장면 [{n, script}] 와 모양이 바뀐 장면 {n: {scale, lift}} 를 씬 번호 순으로 합친다.
// 대본만이면 {n, script} (지금과 같다), 모양만이면 {n, subtitle}, 둘 다면 {n, script, subtitle}. subtitle 은 {scale, lift} (서버 본문 그대로)
export function mergeEdits(scriptEdits, sizes) {
  const byN = new Map()
  for (const p of scriptEdits || []) byN.set(p.n, { ...p })
  for (const [k, v] of Object.entries(sizes || {})) {
    const n = Number(k)
    const subtitle = v !== null && typeof v === 'object' ? { scale: v.scale, lift: v.lift || 0 } : { scale: v, lift: 0 }
    byN.set(n, { ...(byN.get(n) || { n }), subtitle })
  }
  return [...byN.values()].sort((a, b) => a.n - b.n)
}

// ---------------------------------------------------------------- canvas 미리보기 (원래 띠를 지우고 새 띠 하나만)
// 원래 띠는 영상 프레임의 "띠 바로 위 줄"을 세로로 늘려 덮는다 (배경색을 추정하지 않는다). 덮는 곳은 원래 띠와 새 띠를 모두 품는 아래쪽:
// 둘 중 더 높은 윗변 - FILL_MARGIN 부터 화면 아래 끝까지, 화면 폭 전체. 띠 윗변은 늘 SAFE_TOP(914) 아래라 내용(아래 끝 898)과 겹치지 않는다.
export const SAFE_TOP = 914
export const FILL_MARGIN = 4
export const SOURCE_STRIP = 8 // 덮을 때 늘려 쓰는 원본 줄 높이 (덮는 곳 바로 위)

// 1줄 띠의 위·아래 y (1920x1080 기준, 렌더러 subtitleTop 과 같은 식)
export function bandEdges(scale, lift = 0) {
  const bottom = CANVAS_H - BAND.bottom - lift
  return { top: bottom - (BAND.line + BAND.padY * 2) * (scale / 100), bottom }
}

// 덮는 곳과 원본 줄 (1920x1080 기준): {y: 덮기 시작, srcY: 원본 줄 시작, srcH}. 원래 모양 saved, 지금 그리는 모양 now ({scale, lift})
export function fillArea(saved, now) {
  const top = Math.min(bandEdges(saved.scale, saved.lift || 0).top, bandEdges(now.scale, now.lift || 0).top)
  const y = Math.max(SAFE_TOP - FILL_MARGIN, Math.floor(top - FILL_MARGIN))
  return { y, srcY: y - SOURCE_STRIP, srcH: SOURCE_STRIP }
}

// 새 띠 사각형 (표시 px): 글 폭 textWidth(표시 px, 그 글자 크기로 잰 값, 여러 줄이면 가장 긴 줄)에 양옆 안쪽 여백을 더하고 가운데 정렬,
// 아래 끝은 28 + lift. lines: 줄 수 (줄마다 줄 높이만큼 위로 커진다)
export function bandRect(scale, lift, textWidth, box, lines = 1) {
  const b = bandStyle(scale, box, lift || 0)
  const w = textWidth + b.padX * 2
  const h = b.lineHeight * Math.max(1, lines) + b.padY * 2
  return { x: (box.width - w) / 2, y: box.height - b.bottom - h, w, h, radius: b.radius, fontSize: b.fontSize }
}

// 원래 띠를 덮는 영역 (표시 상자 기준 px): 자막 미리보기를 canvas 로 그릴 수 없을 때(자막 크기 정보가 없거나 다른 출처 영상)
// 화면 아래쪽(SAFE_TOP - FILL_MARGIN 부터 끝까지)을 통째로 덮고 그 위에 글을 쓴다. 내용은 SAFE_TOP 위에서 끝나므로 가리지 않는다
export function coverArea(box) {
  const y = (SAFE_TOP - FILL_MARGIN) * box.r
  return { x: box.left, y: box.top + y, w: box.width, h: box.height - y, r: box.r }
}

// canvas 실제 픽셀 크기 (표시 크기 x devicePixelRatio, 반올림)
export const canvasSize = (box, dpr = 1) => ({ width: Math.max(1, Math.round(box.width * dpr)), height: Math.max(1, Math.round(box.height * dpr)) })

// 크기·위치 바뀜 보간: ease-out (t 0~1)
export const easeOut = (t) => 1 - (1 - Math.min(1, Math.max(0, t))) ** 3
export const lerpStyle = (a, b, t) => ({ scale: a.scale + (b.scale - a.scale) * t, lift: (a.lift || 0) + ((b.lift || 0) - (a.lift || 0)) * t })
export const TWEEN_MS = 150

// 다음 그리기를 무엇으로 예약할지: 띠가 옮겨 가는 중이면 rAF (부드럽게), 재생 중이면 영상 프레임마다 (requestVideoFrameCallback, 없으면 rAF),
// 멈춤이면 예약하지 않는다 (지금 프레임 한 장이면 된다)
export function frameSchedule({ tweening, paused, hasVideoFrameCallback }) {
  if (tweening) return 'raf'
  if (!paused) return hasVideoFrameCallback ? 'vfc' : 'raf'
  return null
}
