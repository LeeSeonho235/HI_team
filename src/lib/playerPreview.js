// 재생바 장면 칸·마우스 미리보기·꾹 누르기 2배속 (VideoPlayer.jsx). 화면 없이 계산만 해서 테스트한다.

export const SEGMENT_GAP_PX = 3 // 장면 칸 사이 틈 (유튜브 챕터처럼)
export const PREVIEW_SIZE = { width: 192, height: 108 } // 미리보기 작은 화면
export const PREVIEW_SIZE_NARROW = { width: 144, height: 81 } // 좁은 화면(플레이어 폭 480px 미만)
export const NARROW_PX = 480
export const HOLD_MS = 500 // 이만큼 누르고 있으면 꾹 누르기
export const HOLD_RATE = 2
export const HOLD_CLICK_MS = 400 // 꾹 누르기를 뗀 뒤 이 안에 오는 클릭만 무시한다 (휴대폰은 꾹 누른 뒤 클릭이 안 오기도 해서, 다음 탭까지 먹지 않게)

// 영상이 완성된 뒤 서버가 미리보기 그림을 만드는 동안(강의의 preview_pending) 몇 초마다 다시 묻는다 (결과 화면·대본 수정 화면)
export const PREVIEW_POLL_MS = 5000 // 묻는 간격
export const PREVIEW_WAIT_MS = 5 * 60 * 1000 // 그 상한 (넘으면 새로고침 때 보인다)
export const previewPending = (lectures) => Array.isArray(lectures) && lectures.some((l) => l && l.preview_pending)

// 서버 응답의 강의 한 개 → VideoPlayer 의 preview prop (미리보기 그림이 없으면 null: 시간 글자만)
export function lecturePreview(lecture) {
  if (!lecture || typeof lecture.preview_url !== 'string' || !lecture.preview) return null
  return { ...lecture.preview, url: lecture.preview_url, version: lecture.preview_version || lecture.preview_url }
}

// 서버의 chapters([{title, start}], 시작 순) → 칸 [{index, title, start, end, left, width}] (left·width 는 진행바 폭의 %).
// 영상 길이를 모르거나 장면이 하나뿐이면 칸 하나(제목 없음): 예전처럼 한 줄 진행바.
// 영상 길이를 넘는 시작, 거꾸로 된 시작, 같은 시작은 버린다. 첫 칸은 늘 0초에서 시작한다.
export function chapterSegments(chapters, duration) {
  const dur = Number.isFinite(duration) && duration > 0 ? duration : 0
  const starts = []
  for (const c of Array.isArray(chapters) ? chapters : []) {
    const s = c && Number.isFinite(c.start) ? Math.max(0, c.start) : null
    if (s === null || (dur && s >= dur)) continue
    const prev = starts[starts.length - 1]
    if (prev && s <= prev.start) continue
    if (!prev && s > 0) starts.push({ title: '', start: 0 }) // 첫 장면이 0초가 아니면 앞을 채운다
    starts.push({ title: typeof c.title === 'string' ? c.title : '', start: prev || s > 0 ? s : 0 })
  }
  if (!dur || starts.length < 2) return [{ index: 0, title: starts.length === 1 ? starts[0].title : '', start: 0, end: dur, left: 0, width: 100 }]
  return starts.map((c, i) => {
    const end = i + 1 < starts.length ? starts[i + 1].start : dur
    return { index: i, title: c.title, start: c.start, end, left: (c.start / dur) * 100, width: ((end - c.start) / dur) * 100 }
  })
}

// t 초가 들어 있는 칸의 번호 (마지막 칸은 끝 시각도 포함)
export function segmentAt(segments, t) {
  if (!segments.length || !Number.isFinite(t)) return -1
  for (let i = segments.length - 1; i >= 0; i -= 1) if (t >= segments[i].start) return i
  return 0
}

// 칸 하나가 얼마나 찼는지 (0 ~ 100 %)
export function segmentFill(seg, t) {
  const len = seg.end - seg.start
  if (!Number.isFinite(t)) return 0
  if (!(len > 0)) return t >= seg.end ? 100 : 0
  return Math.min(100, Math.max(0, ((t - seg.start) / len) * 100))
}

// 칸의 CSS: 양옆에서 틈의 절반씩 덜어 낸다 (맨 앞 칸 왼쪽, 맨 뒤 칸 오른쪽은 덜지 않는다). 아주 짧은 칸도 2px 는 보이게
export function segmentStyle(seg, count) {
  if (count < 2) return { left: '0%', width: '100%' }
  const half = SEGMENT_GAP_PX / 2
  const cutL = seg.index === 0 ? 0 : half
  const cutR = seg.index === count - 1 ? 0 : half
  return { left: `calc(${seg.left}% + ${cutL}px)`, width: `max(2px, calc(${seg.width}% - ${cutL + cutR}px))` }
}

// 미리보기 상자의 왼쪽 위치(px, 진행바 왼쪽 기준). 커서 x 가운데에 두되 플레이어 밖으로 나가지 않게 양 끝에서 멈춘다.
// x: 진행바 안 커서 위치, boxW: 상자 폭, minLeft: 플레이어 왼쪽 끝(진행바 기준, 보통 음수), maxRight: 플레이어 오른쪽 끝(진행바 기준)
export function previewLeft(x, boxW, minLeft, maxRight) {
  const want = x - boxW / 2
  if (maxRight - minLeft <= boxW) return minLeft // 플레이어가 상자보다 좁으면 왼쪽에 붙인다
  return Math.min(maxRight - boxW, Math.max(minLeft, want))
}

export const previewSize = (playerWidth) => (playerWidth > 0 && playerWidth < NARROW_PX ? PREVIEW_SIZE_NARROW : PREVIEW_SIZE)

// 서버의 preview({interval, count, cols, width, height})에서 t 초의 작은 화면을 보여 줄 CSS 배경 값. 보여 줄 크기(size)에 맞춰 늘이고 줄인다
export function spriteStyle(preview, t, size) {
  if (!preview || !(preview.interval > 0) || !(preview.count > 0) || !(preview.cols > 0) || !Number.isFinite(t)) return null
  const i = Math.min(preview.count - 1, Math.max(0, Math.floor(t / preview.interval)))
  const cols = Math.min(preview.cols, preview.count)
  const rows = Math.ceil(preview.count / preview.cols)
  const col = i % preview.cols
  const row = Math.floor(i / preview.cols)
  return {
    backgroundSize: `${cols * size.width}px ${rows * size.height}px`,
    backgroundPosition: `-${col * size.width}px -${row * size.height}px`,
  }
}

// 꾹 누르기: down() 뒤 delay 동안 up() 이 없으면 onStart (2배속). 그 뒤 up()·cancel() 이면 onEnd (원래 속도).
// 꾹 누르기가 일어났으면 손을 뗀 직후(HOLD_CLICK_MS 안)에 오는 클릭 한 번은 먹는다: takeClick() 이 false (재생·멈춤·전체 화면이 바뀌지 않게).
// 시계와 타이머는 테스트용으로 바꿀 수 있다
export function makeHold({ onStart, onEnd, delay = HOLD_MS, setT = setTimeout, clearT = clearTimeout, now = () => Date.now() } = {}) {
  let timer = null
  let held = false
  let eatClick = false
  let releasedAt = -Infinity
  const stopTimer = () => {
    if (timer !== null) clearT(timer)
    timer = null
  }
  const release = () => {
    stopTimer()
    if (held) {
      held = false
      releasedAt = now()
      onEnd()
    }
  }
  return {
    down() {
      release()
      eatClick = false
      timer = setT(() => {
        timer = null
        held = true
        eatClick = true
        onStart()
      }, delay)
    },
    up: release,
    cancel: release,
    // 클릭을 처리해도 되는가 (꾹 누른 뒤의 클릭이면 false, 한 번만)
    takeClick() {
      if (held) return false // 아직 누르고 있다
      const eat = eatClick && now() - releasedAt <= HOLD_CLICK_MS
      eatClick = false
      return !eat
    },
    get holding() { return held },
  }
}

// 꾹 누르는 동안의 배속: 지금 배속이 2배보다 느리면 2배, 이미 빠르면 그대로 (유튜브처럼)
export const holdRate = (rate) => Math.max(HOLD_RATE, Number.isFinite(rate) ? rate : 1)

// 재생바(아래 띠)를 보일까: 멈춤(손가락으로 숨기지 않았으면), 마우스를 움직인 지 얼마 안 됨, 배속 메뉴, 끄는 중,
// 영상 옆 칸(대본 수정 화면의 자막 크기·화면 배치)이 열려 있으면 보인다. 아니면 숨긴다 (재생 중 2.5초 가만히 또는 마우스가 영상 밖)
export function barVisible({ paused, tapHidden, active, menu, dragging, panelOpen }) {
  return Boolean((paused && !tapHidden) || active || menu || dragging || panelOpen)
}
