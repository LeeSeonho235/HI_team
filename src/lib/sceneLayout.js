// 화면 배치 편집 (대본 수정 화면의 [화면 배치]): 상자 옮기기·크기·맞춤선·겹침 계산 (순수 함수, node --test).
// 좌표는 모두 1920x1080 영상 기준 px. 배치 값은 상자마다 {dx, dy, s}: 원래 자리에서 옮긴 거리와 배율 (서버 media/placement.py, 렌더러 placement.tsx).
// 렌더러는 상자 감싸개에 transform-origin(기준점) o 로 translate(dx, dy) scale(s) 를 건다. 그래서 원래 사각형 r 의 화면 위 사각형은
//   x' = o.x + dx + s(r.x - o.x), y' = o.y + dy + s(r.y - o.y), w' = s·w, h' = s·h  (흐름 안 상자는 o = r 의 왼쪽 위라 x' = r.x + dx).
// geom = {rect: {x, y, w, h}, origin: {x, y}}: 배치 0 일 때 잰 상자와 기준점 (LayoutEditor 가 렌더러 DOM 에서 잰다).

export const W = 1920
export const H = 1080
export const MARGIN = 160 // 양쪽 여백 맞춤선 (템플릿 안전 영역 x 160 ~ 1760)
export const SNAP = 14 // 이만큼 가까우면 맞춤선에 붙는다
export const STEP = 10 // 방향키
export const STEP_SHIFT = 40 // Shift + 방향키
export const SCALE_MIN = 0.4
export const SCALE_MAX = 1.6
export const SLIDER_STEP = 5 // 크기 막대 5% 단위
export const BOX_LABEL = { title: '제목', image: '사진', body: '글상자' }
export const ZERO = Object.freeze({ dx: 0, dy: 0, s: 1 })

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const round2 = (v) => Math.round(v * 100) / 100

export const valueOf = (placement, id) => ({ ...ZERO, ...(placement && placement[id]) })

// 배치 값이 적용된 화면 위 사각형
export function visualRect(geom, v) {
  const { rect: r, origin: o } = geom
  return { x: o.x + v.dx + v.s * (r.x - o.x), y: o.y + v.dy + v.s * (r.y - o.y), w: r.w * v.s, h: r.h * v.s }
}

// 화면 위 왼쪽 위가 (x, y)가 되는 dx, dy (배율 s 그대로)
function deltaFor(geom, s, x, y) {
  const { rect: r, origin: o } = geom
  return { dx: Math.round(x - o.x - s * (r.x - o.x)), dy: Math.round(y - o.y - s * (r.y - o.y)) }
}

// 화면 밖으로 못 나가게 왼쪽 위를 자른다 (상자가 화면보다 크면 0 에 붙인다)
function clampXY(x, y, w, h) {
  return { x: clamp(x, 0, Math.max(0, W - w)), y: clamp(y, 0, Math.max(0, H - h)) }
}

// 끌어 옮기기: 원하는 dx, dy → 화면 안으로 자르고, 가운데선·양쪽 여백(160)에 가까우면 붙인다. guides: 보여 줄 맞춤선 {x, y} (없으면 null)
export function moveTo(geom, v, dx, dy, snap = true) {
  const want = visualRect(geom, { ...v, dx, dy })
  let { x, y } = clampXY(want.x, want.y, want.w, want.h)
  let gx = null
  let gy = null
  if (snap) {
    if (Math.abs(x + want.w / 2 - W / 2) < SNAP) { x = W / 2 - want.w / 2; gx = W / 2 }
    else if (Math.abs(x - MARGIN) < SNAP) { x = MARGIN; gx = MARGIN }
    else if (Math.abs(x + want.w - (W - MARGIN)) < SNAP) { x = W - MARGIN - want.w; gx = W - MARGIN }
    if (Math.abs(y + want.h / 2 - H / 2) < SNAP) { y = H / 2 - want.h / 2; gy = H / 2 }
    ;({ x, y } = clampXY(x, y, want.w, want.h))
  }
  return { value: { ...v, ...deltaFor(geom, v.s, x, y) }, guides: { x: gx, y: gy } }
}

// 방향키: 10px (Shift 40px). 맞춤선에는 붙이지 않는다 (누른 만큼만 움직이게)
export function nudge(geom, v, key, shift = false) {
  const step = shift ? STEP_SHIFT : STEP
  const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[key]
  if (!d) return v
  return moveTo(geom, v, v.dx + d[0], v.dy + d[1], false).value
}

// 크기 바꾸기: 고정 모서리 anchor('nw' | 'ne' | 'sw' | 'se', 반대쪽 모서리를 끄는 중)를 그대로 두고 배율 s 로. 40~160%, 화면보다 크지 않게
export function resizeTo(geom, v, s, anchor) {
  const { rect: r } = geom
  const ns = round2(clamp(Math.min(s, W / r.w, H / r.h), SCALE_MIN, SCALE_MAX))
  const cur = visualRect(geom, v)
  const ax = anchor.includes('w') ? cur.x : cur.x + cur.w
  const ay = anchor.includes('n') ? cur.y : cur.y + cur.h
  const w = r.w * ns
  const h = r.h * ns
  const { x, y } = clampXY(anchor.includes('w') ? ax : ax - w, anchor.includes('n') ? ay : ay - h, w, h)
  return { ...deltaFor(geom, ns, x, y), s: ns }
}

// 끄는 모서리 corner 의 반대가 고정된다
export const OPPOSITE = { nw: 'se', ne: 'sw', sw: 'ne', se: 'nw' }

// 모서리 끌기: 시작 값 start 에서 가로로 ddx(영상 px) 만큼 끌었을 때 (비율은 지킨다)
export function dragCorner(geom, start, corner, ddx) {
  const w0 = visualRect(geom, start).w
  const grow = corner.includes('e') ? ddx : -ddx
  return resizeTo(geom, start, start.s * Math.max(1, w0 + grow) / w0, OPPOSITE[corner])
}

// 크기 막대 (퍼센트): 5% 단위, 왼쪽 위 고정
export function sliderTo(geom, v, percent) {
  const p = clamp(Math.round(percent / SLIDER_STEP) * SLIDER_STEP, SCALE_MIN * 100, SCALE_MAX * 100)
  return resizeTo(geom, v, p / 100, 'nw')
}
export const sliderValue = (v) => Math.round((v ? v.s : 1) * 100)
// 자막 칸에서 고른 크기 {scale %, lift px} → 렌더러 props 의 subtitleStyle (기본이면 undefined)
export const subtitleStyleOf = (size) => (size && (size.scale !== 100 || size.lift) ? { scale: size.scale / 100, ...(size.lift ? { lift: size.lift } : {}) } : undefined)

// 두 사각형이 겹치는지
export const overlaps = (a, b) => Boolean(a && b) && a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

// 자막 띠 (렌더러 subtitle/Subtitle.tsx 와 같은 식, 1줄): 글 폭 textW(48px 굵은 글꼴 기준 px)와 렌더러 props 의 subtitleStyle {scale 배율, lift px}
export function subtitleBand(textW, style) {
  const k = (style && style.scale) || 1
  const lift = (style && style.lift) || 0
  const h = (60 + 12 * 2) * k
  const w = textW * k + 32 * 2 * k
  return { x: (W - w) / 2, y: H - 28 - lift - h, w, h }
}

// 저장할 모양: 기본값(0, 0, 1)인 상자는 빼고, 모두 빠지면 null. dx·dy 는 정수, s 는 소수 둘째 자리
export function normalize(placement) {
  const out = {}
  for (const id of ['title', 'body', 'image']) {
    const v = placement && placement[id]
    if (!v) continue
    const n = { dx: Math.round(v.dx || 0), dy: Math.round(v.dy || 0), s: round2(v.s ?? 1) }
    if (n.dx || n.dy || n.s !== 1) out[id] = n
  }
  return Object.keys(out).length ? out : null
}
export const samePlacement = (a, b) => JSON.stringify(normalize(a)) === JSON.stringify(normalize(b))

// 적용했지만 아직 만들지 않은 배치 중 서버에 저장된 것과 다른 장면: {씬 번호: 배치 또는 null(기본 자리로)}
export function changedLayouts(scenes, drafts) {
  const out = {}
  for (const s of scenes || []) {
    if (!drafts || !(s.n in drafts)) continue
    if (!samePlacement(drafts[s.n], s.placement)) out[s.n] = normalize(drafts[s.n])
  }
  return out
}
// 지금 보여 줄 배치 (적용해 둔 것, 없으면 서버에 저장된 것)
export const draftLayout = (scene, drafts) => normalize(drafts && scene.n in drafts ? drafts[scene.n] : scene.placement)

// 다시 만들 목록에 배치를 더한다: [{n, script?, subtitle?, no_cue?}] + {n: 배치|null} → placement 는 서버 본문 그대로 ({} 이면 기본 자리로)
export function mergeLayouts(queue, layouts) {
  const byN = new Map((queue || []).map((q) => [q.n, { ...q }]))
  for (const [k, v] of Object.entries(layouts || {})) {
    const n = Number(k)
    byN.set(n, { ...(byN.get(n) || { n }), placement: v || {} })
  }
  return [...byN.values()].sort((a, b) => a.n - b.n)
}

// 멈춰 보여 줄 프레임: 들어오기가 다 끝나고(강조 시각 없이 그리면 늦어도 약 100프레임) 밀려 나가기·페이드 아웃 전.
// 설명형은 마지막 min(18, (N-1)/2) 프레임 동안 밀려 나가고, 나머지는 마지막 8프레임 동안 어두워진다 (renderer Scene.tsx, SlideTransition.tsx)
export function stillFrame(durationInFrames, explainer = false) {
  const n = Math.max(1, Math.floor(durationInFrames))
  const out = explainer ? Math.min(18, Math.floor((n - 1) / 2)) : 8
  const lastClean = n - 2 - out
  return Math.max(0, Math.min(110, lastClean))
}

// 버튼 안내: 옮길 상자가 없는 장면이면 이유
export function layoutBlockedReason(scene) {
  if (!scene) return '장면을 불러오는 중이에요'
  if (scene.template === 'slide_image') return '원본 슬라이드 그림 장면은 배치를 바꿀 수 없어요'
  if (scene.placeable_reason === 'v4_pending') return '새 디자인(v4) 장면은 화면 배치를 준비 중이에요' // 서버 media/placement.py PENDING_REASON
  if (!scene.placeable || !scene.placeable.length) return '이 장면은 옮길 상자가 없어요'
  return null
}
