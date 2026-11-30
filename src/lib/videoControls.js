// 우리가 만든 영상 재생바(VideoPlayer)의 계산: 몇 초 옮길지, 배속 목록, 시간 글자, 진행바 위치, 유튜브와 같은 단축키.
// 화면(React)과 떼어 두어 node --test 로 확인한다 (src/lib/videoControls.test.js).

export const SKIP_SEC = 10 // ⟲ ⟳ 버튼, J / L 키
export const ARROW_SEC = 5 // ← / → 키 (유튜브와 같다)
export const RATES = [0.5, 0.75, 1, 1.25, 1.5, 2]
export const RATE_KEY = 'video:rate' // 이 브라우저에 고른 배속을 기억한다 (결과 화면 ↔ 대본 수정 화면, 새로고침해도 그대로)

// 영상을 옮길 위치: 0 ~ 영상 길이 사이. min·max 를 주면 그 안에서만 (대본 수정 화면은 지금 씬 안에서만 옮긴다)
export function skipTo(now, delta, { duration = Infinity, min = 0, max = Infinity } = {}) {
  const lo = Math.max(0, Number.isFinite(min) ? min : 0)
  let hi = Math.min(Number.isFinite(duration) && duration > 0 ? duration : Infinity, max)
  if (hi < lo) hi = lo
  const t = (Number.isFinite(now) ? now : 0) + delta
  return Math.min(hi, Math.max(lo, t))
}

// 배속 목록에서 한 칸 빠르게(+1)·느리게(-1). 목록 끝이면 그대로. 목록에 없는 값이면 가장 가까운 칸부터
export function stepRate(rate, dir) {
  let i = RATES.indexOf(rate)
  if (i < 0) {
    i = RATES.reduce((best, r, k) => (Math.abs(r - rate) < Math.abs(RATES[best] - rate) ? k : best), 0)
  }
  return RATES[Math.min(RATES.length - 1, Math.max(0, i + dir))]
}

// 저장된 배속 글자를 숫자로. 목록에 없거나 틀리면 1배
export function parseRate(saved) {
  const n = Number(saved)
  return RATES.includes(n) ? n : 1
}

export const rateLabel = (rate) => (rate === 1 ? '보통' : `${rate}배`)

// 재생 시간 글자: 1:04, 12:30, 1:02:03 (모르는 값은 0:00)
export function formatTime(sec) {
  const s = Number.isFinite(sec) && sec > 0 ? Math.floor(sec) : 0
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

// 진행바에서 누른 x 위치(px) → 영상 시각(초). 막대 밖이면 처음·끝
export function timeAtX(x, left, width, duration) {
  if (!(width > 0) || !(duration > 0)) return 0
  const ratio = Math.min(1, Math.max(0, (x - left) / width))
  return ratio * duration
}

// 진행바를 끄는 동안 영상 위치를 옮기는 횟수를 줄인다: 포인터가 움직일 때마다 옮기면 키프레임 간격이 긴 영상은 옮길 때마다 디코딩이 밀린다.
// push(t): wait(ms) 안에 이미 옮겼으면 마지막 값만 남겨 두었다가 시간이 되면 한 번 옮긴다. flush(t): 기다리지 않고 지금 t 로 옮긴다 (누를 때·놓을 때)
// 시계와 타이머는 테스트용으로 바꿀 수 있다
export const SEEK_THROTTLE_MS = 100
export function makeSeekThrottle(apply, wait = SEEK_THROTTLE_MS, { now = () => Date.now(), setT = setTimeout, clearT = clearTimeout } = {}) {
  let last = -Infinity
  let timer = null
  let pending = null
  const fire = (t) => { last = now(); pending = null; apply(t) }
  const clear = () => { if (timer !== null) { clearT(timer); timer = null } }
  return {
    push(t) {
      const left = wait - (now() - last)
      if (left <= 0) { clear(); fire(t); return }
      pending = t
      if (timer === null) timer = setT(() => { timer = null; if (pending !== null) fire(pending) }, left)
    },
    flush(t) { clear(); fire(t) },
    cancel() { clear(); pending = null },
  }
}

// 진행바 위 포인터 동작 판단 (눌러야만 옮긴다: hover 만으로는 옮기지 않는다)
// 시작: 마우스는 왼쪽 버튼만 (오른쪽 버튼·보조 버튼은 놓는 이벤트가 오지 않아 끌기가 풀리지 않는다). 손가락·펜은 그대로
export const barDragStarts = (e) => e.pointerType !== 'mouse' || e.button === 0
// 움직임: 'hover' = 누르지 않음 (미리보기 시간만), 'drag' = 누르고 끄는 중 (옮긴다),
// 'end' = 끄는 중이었는데 마우스 버튼이 이미 떼어져 있다 (놓는 이벤트를 놓쳤다 → 끌기를 끝낸다, 더 옮기지 않는다)
export function barMoveAction(dragging, e) {
  if (!dragging) return 'hover'
  if (e.pointerType === 'mouse' && e.buttons === 0) return 'end'
  return 'drag'
}

// 진행바 채우기 비율(0 ~ 100 %)
export const percent = (t, duration) => (duration > 0 ? Math.min(100, Math.max(0, (t / duration) * 100)) : 0)

// 키보드 단축키 → 할 일. 할 일이 없으면 null
// { type: 'skip', delta }, { type: 'rate', dir }, { type: 'play' } (K), { type: 'mute' } (M), { type: 'fullscreen' } (F)
// 글을 쓰는 칸(input, textarea, select, 직접 고치는 글)에서는 아무것도 하지 않는다 (대본을 고치다 J·L 이 영상을 옮기면 안 된다).
// Ctrl·Cmd·Alt 를 같이 누르면 브라우저 단축키이므로 건드리지 않는다.
export function shortcutFor(e) {
  if (!e || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return null
  const t = e.target || {}
  const tag = String(t.tagName || '').toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable) return null
  // J·L 은 키 자리(code)로도 본다: 한글 자판이면 e.key 가 'ㅓ'·'ㅣ'·'Process' 로 올 수 있다
  if (e.code === 'KeyJ' || e.key === 'j' || e.key === 'J' || e.key === 'ㅓ') return { type: 'skip', delta: -SKIP_SEC }
  if (e.code === 'KeyL' || e.key === 'l' || e.key === 'L' || e.key === 'ㅣ') return { type: 'skip', delta: SKIP_SEC }
  if (e.code === 'KeyK' || e.key === 'k' || e.key === 'K' || e.key === 'ㅏ') return { type: 'play' }
  if (e.code === 'KeyM' || e.key === 'm' || e.key === 'M' || e.key === 'ㅡ') return { type: 'mute' }
  if (e.code === 'KeyF' || e.key === 'f' || e.key === 'F' || e.key === 'ㄹ') return { type: 'fullscreen' }
  switch (e.key) {
    case 'ArrowLeft': return { type: 'skip', delta: -ARROW_SEC }
    case 'ArrowRight': return { type: 'skip', delta: ARROW_SEC }
    case '<': return { type: 'rate', dir: -1 }
    case '>': return { type: 'rate', dir: 1 }
    default: return null
  }
}

// 영상 주소가 바뀌었을 때 할 일. prev·next: { key, src } (key 는 format.videoKeyOf)
//   'remount': 새 영상 (다시 만들기·덮어쓰기로 버전이 바뀜, 다른 강의) → <video> 를 새로 만들고 처음부터
//   'swap': 같은 영상의 주소만 바뀜 (서명을 다시 받음) → 같은 <video> 에서 주소만 바꾸고 재생 위치·재생 상태·배속을 되돌린다
//   'none': 그대로
export function sourceAction(prev, next) {
  if (!prev || prev.key !== next.key) return 'remount'
  return next.src && next.src !== prev.src ? 'swap' : 'none'
}

// 같은 <video> 의 주소만 바꾼다. 주소를 바꾸면 브라우저가 0초·멈춤·기본 배속으로 되돌리므로, 바꾸기 전 상태를 적어 두고
// loadedmetadata 뒤에 되돌린다. 되돌리기 전에 또 바뀌면 처음 적어 둔 상태를 그대로 쓴다 (그 사이 위치는 0초라서). 적어 둔 상태를 돌려준다
const pendingSwap = new WeakMap()
export function swapSource(v, src) {
  const pending = pendingSwap.get(v)
  if (pending) v.removeEventListener('loadedmetadata', pending.restore)
  const keep = pending ? pending.keep : { t: v.currentTime || 0, playing: !v.paused && !v.ended, rate: v.playbackRate || 1 }
  const restore = () => {
    v.removeEventListener('loadedmetadata', restore)
    pendingSwap.delete(v)
    const dur = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : Infinity
    if (keep.t > 0) v.currentTime = Math.min(keep.t, dur)
    v.defaultPlaybackRate = keep.rate
    v.playbackRate = keep.rate
    if (keep.playing) {
      const p = v.play()
      if (p && typeof p.catch === 'function') p.catch(() => {}) // 브라우저가 자동 재생을 막으면 멈춘 채로 둔다
    }
  }
  pendingSwap.set(v, { keep, restore })
  v.addEventListener('loadedmetadata', restore)
  v.src = src
  return keep
}
