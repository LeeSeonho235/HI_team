// 파일을 넣어 박스가 길어졌을 때 박스 아래 끝이 화면 밖이면, 그만큼만 부드럽게 한 번에 내려 보여 준다.
// 계산(얼마나 내릴지)은 순수 함수 scrollNeeded, 화면 조작은 revealBelow.

// 박스 아래로 남길 여백: 박스 끝이 화면 끝에 붙지 않게 조금 보이되, 박스 아래 칸 사이(24px)보다 작아서 그 아래 둘러보기의 버튼은 보이지 않게
export const REVEAL_MARGIN = 16
export const REVEAL_DELAY_MS = 280 // 파일 줄·추천 줄이 펼쳐지는 효과(240ms)가 끝난 뒤에 잰다
export const REVEAL_WAIT_MS = 1200 // 추천·예상 길이가 이만큼 안 오면 기다리지 않고 내린다

// bottom: 요소 아래 끝의 화면 좌표, viewport: 화면 높이 -> 내려야 할 px (0 이면 이미 보임)
export function scrollNeeded(bottom, viewport, margin = REVEAL_MARGIN) {
  if (!Number.isFinite(bottom) || !Number.isFinite(viewport)) return 0
  return Math.max(0, Math.ceil(bottom + margin - viewport))
}

export const REVEAL_DURATION_MS = 500 // 내리고 올리는 시간 (둘 다 같다). 기본 smooth(약 0.3초)는 툭 떨어지고 0.7초는 느려서 0.5초

// 천천히 출발해 가운데서 빠르고 끝에서 천천히 멈춘다 (0..1 -> 0..1)
export const easeInOutCubic = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

// 화면을 y 위치까지 REVEAL_DURATION_MS 동안 부드럽게 옮긴다. 움직임 줄이기 설정이면 바로 이동.
// 움직이는 중에 사용자가 휠·터치·키로 직접 스크롤하면 바로 멈춘다 (손과 싸우지 않게)
export function smoothScrollTo(y) {
  if (typeof window === 'undefined') return
  const from = window.scrollY
  const by = y - from
  if (Math.abs(by) < 1) return
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (reduce) { window.scrollTo(0, y); return }
  const start = performance.now()
  let frame = 0
  const stop = () => {
    cancelAnimationFrame(frame)
    for (const ev of ['wheel', 'touchstart', 'keydown']) window.removeEventListener(ev, stop)
  }
  for (const ev of ['wheel', 'touchstart', 'keydown']) window.addEventListener(ev, stop, { passive: true })
  const step = (now) => {
    const t = Math.min(1, (now - start) / REVEAL_DURATION_MS)
    window.scrollTo(0, from + by * easeInOutCubic(t))
    if (t < 1) frame = requestAnimationFrame(step)
    else stop()
  }
  frame = requestAnimationFrame(step)
}

// el 이 화면 아래로 넘쳤으면 그만큼 내린다 (위로는 올리지 않는다)
export function revealBelow(el) {
  if (!el || typeof window === 'undefined') return
  const by = scrollNeeded(el.getBoundingClientRect().bottom, window.innerHeight)
  if (by > 0) smoothScrollTo(window.scrollY + by)
}

// 파일을 다 빼서 박스가 짧아지면 맨 위로 부드럽게 올린다
export const backToTop = () => smoothScrollTo(0)
