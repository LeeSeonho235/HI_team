// 대본 수정 화면의 자막 크기 (순수 함수, React 없음). 서버 규칙: server/media/subtitles.py, 화면 띠: renderer/src/subtitle/Subtitle.tsx
// 크기는 퍼센트 정수. 범위는 GET /scenes 의 장면별 subtitle {scale, min, max, step, default} 를 그대로 쓴다 (image_focus 는 max 100).
// 장면에 subtitle 필드가 없으면(자막을 화면에 넣지 않은 영상) 크기 컨트롤을 그리지 않는다.

export const BASE_LINE_CHARS = 34 // 기본 크기에서 한 줄 글자 수 (서버 MAX_LINE_CHARS)
const CANVAS_W = 1920
const CANVAS_H = 1080
// 1920x1080 에서 기본 크기(100%)의 띠: 글자 48, 줄 높이 60, 위아래 안쪽 12, 양옆 32, 모서리 8, 아래 여백 28 (아래 여백만 배율과 상관없다)
const BAND = { font: 48, line: 60, padY: 12, padX: 32, radius: 8, bottom: 28 }

// 장면의 크기 범위. 서버가 보내지 않았으면 null (컨트롤 없음)
export function sizeRange(scene) {
  const s = scene && scene.subtitle
  if (!s || ![s.scale, s.min, s.max, s.step, s.default].every(Number.isFinite) || s.step <= 0 || s.min > s.max) return null
  return { min: s.min, max: s.max, step: s.step, default: s.default }
}

// 범위 안의 가장 가까운 단계 값 (숫자가 아니면 기본값)
export function clampSize(value, range) {
  if (!range) return null
  const v = Number(value)
  if (!Number.isFinite(v)) return range.default
  const snapped = range.min + Math.round((v - range.min) / range.step) * range.step
  return Math.min(range.max, Math.max(range.min, snapped))
}

export const sizeLabel = (scale) => `${scale}%`

// 크기에 맞는 한 줄 글자 수: 100 이하는 34, 넘으면 floor(34 / 배율) (서버 subtitle_max_line 과 같은 정수 계산)
export const maxLineChars = (scale) => (scale <= 100 ? BASE_LINE_CHARS : Math.floor((BASE_LINE_CHARS * 100) / scale))

// 영상 표시 크기(px)에서 1920x1080 화면이 실제로 그려지는 상자 (가로·세로 비가 다르면 가운데 맞춤, 남는 곳은 검은 띠)
export function videoBox(width, height) {
  if (!(width > 0) || !(height > 0)) return null
  const r = Math.min(width / CANVAS_W, height / CANVAS_H)
  return { r, left: (width - CANVAS_W * r) / 2, top: (height - CANVAS_H * r) / 2, width: CANVAS_W * r, height: CANVAS_H * r }
}

// 크기 scale(%)의 1줄 띠를 표시 상자 안 px 로: 글자·줄 높이·안쪽 여백·모서리에 배율을 곱하고, 아래 여백은 그대로
export function bandStyle(scale, box) {
  const s = scale / 100
  const r = box.r
  return {
    fontSize: BAND.font * s * r,
    lineHeight: BAND.line * s * r,
    padY: BAND.padY * s * r,
    padX: BAND.padX * s * r,
    radius: BAND.radius * s * r,
    bottom: BAND.bottom * r,
    top: (CANVAS_H - BAND.bottom - (BAND.line + BAND.padY * 2) * s) * r, // 1줄 띠 윗변 (상자 기준)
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

// 장면의 저장된 크기 (서버 값), 고르는 중인 크기 (drafts 에 없으면 저장된 값)
export const savedSize = (scene) => (sizeRange(scene) ? scene.subtitle.scale : null)
export const draftSize = (scene, drafts) => {
  const range = sizeRange(scene)
  if (!range) return null
  return drafts && drafts[scene.n] !== undefined ? clampSize(drafts[scene.n], range) : scene.subtitle.scale
}

// 고르는 중인 크기가 저장된 값과 다른 장면들: {씬 번호: 크기}
export function changedSizes(scenes, drafts) {
  const out = {}
  for (const s of scenes || []) {
    const v = draftSize(s, drafts)
    if (v !== null && v !== savedSize(s)) out[s.n] = v
  }
  return out
}

// "수정됨" 표시: 대본을 고쳐 두었거나, 저장된 크기가 기본과 다르거나, 고르는 중인 크기가 저장된 값과 다르면
export function sizeEdited(scene, drafts) {
  const range = sizeRange(scene)
  if (!range) return false
  return scene.subtitle.scale !== range.default || draftSize(scene, drafts) !== scene.subtitle.scale
}

// [모든 장면에 적용]: 크기를 고를 수 있는 모든 장면에 같은 값 (장면마다 범위로 자른다: 그림 화면은 100 까지)
export function applyToAll(scenes, drafts, value) {
  const out = { ...drafts }
  for (const s of scenes || []) {
    const range = sizeRange(s)
    if (range) out[s.n] = clampSize(value, range)
  }
  return out
}

// 다시 만들 목록: 대본이 바뀐 장면 [{n, script}] 와 크기가 바뀐 장면 {n: 크기} 를 씬 번호 순으로 합친다.
// 대본만이면 {n, script} (지금과 같다), 크기만이면 {n, subtitle}, 둘 다면 {n, script, subtitle}. subtitle 은 {scale}
export function mergeEdits(scriptEdits, sizes) {
  const byN = new Map()
  for (const p of scriptEdits || []) byN.set(p.n, { ...p })
  for (const [k, scale] of Object.entries(sizes || {})) {
    const n = Number(k)
    byN.set(n, { ...(byN.get(n) || { n }), subtitle: { scale } })
  }
  return [...byN.values()].sort((a, b) => a.n - b.n)
}

// ---------------------------------------------------------------- 영상에 구워진 띠 찾기 (미리보기에서 그 사각형만 덮으려고)
// 1920x1080 기준으로 읽을 두 줄: 띠 아래 안쪽 여백 줄(띠 아래 끝 1052 바로 위, 글자가 없는 곳)과 띠 아래 바깥 여백 줄(배경)
export const BAND_INNER_Y = 1080 - BAND.bottom - 4
export const BAND_BELOW_Y = 1080 - 8

const lum = (d, x) => 0.299 * d[x * 4] + 0.587 * d[x * 4 + 1] + 0.114 * d[x * 4 + 2]
export const rgbAt = (d, x) => [d[x * 4], d[x * 4 + 1], d[x * 4 + 2]]
export const cssRgb = (c) => `rgb(${c[0]}, ${c[1]}, ${c[2]})`

// 한 줄 RGBA(row)와 그 아래 배경 줄(below)에서 가운데를 지나는 어두운 띠 [left, right] (픽셀). 띠는 배경을 40% 밝기로 덮는다 (rgba(0,0,0,0.6)).
// 가운데가 어둡지 않으면(지금 자막이 없으면) null
export function findBand(row, below, width) {
  const dark = (x) => lum(row, x) < 0.75 * lum(below, x)
  const mid = Math.floor(width / 2)
  if (!(width > 2) || !dark(mid)) return null
  let left = mid
  while (left > 0 && dark(left - 1)) left--
  let right = mid
  while (right < width - 1 && dark(right + 1)) right++
  return { left, right }
}

// 두 줄을 읽은 결과 -> 1920 기준 띠 가로 범위와 색 (띠 색, 띠 바깥 배경색). 띠가 없으면 null
export function burnedBand(row, below, width) {
  const band = findBand(row, below, width)
  if (!band) return null
  const k = width / CANVAS_W
  const inside = Math.min(band.right, band.left + Math.max(2, Math.round(4 * k))) // 띠 안 왼쪽 여백 (글자 없음)
  return {
    left: band.left / k,
    right: (band.right + 1) / k,
    band: rgbAt(row, inside),
    bg: rgbAt(below, Math.floor((band.left + band.right) / 2)),
  }
}

// 덮을 사각형 (1920 기준): 저장된 크기의 1줄 띠 윗변부터 아래 끝까지, 가장자리 번짐만큼 2px 여유
export function coverRect(burned, savedScale) {
  const s = savedScale / 100
  const top = CANVAS_H - BAND.bottom - (BAND.line + BAND.padY * 2) * s
  return { left: burned.left - 2, top: top - 2, width: burned.right - burned.left + 4, height: CANVAS_H - BAND.bottom - top + 4 }
}
