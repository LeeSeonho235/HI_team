import { useEffect, useRef, useState } from 'react'
import {
  RATES, RATE_KEY, SKIP_SEC, barDragStarts, barMoveAction, formatTime, makeSeekThrottle, parseRate, percent, rateLabel, shortcutFor, skipTo, sourceAction, stepRate, swapSource, timeAtX,
} from '../lib/videoControls'
import {
  barVisible, chapterSegments, holdRate, makeHold, previewLeft, previewSize, segmentAt, segmentFill, segmentStyle, spriteStyle,
} from '../lib/playerPreview'
import LayoutButton from './LayoutButton'
import './VideoPlayer.css'

// 우리가 만든 영상 재생바 (브라우저 기본 재생바 대신, 유튜브처럼 영상 위 아래쪽에 겹친다)
//   ━━━━━━━━━━●───────────────────────
//   ▶  ⟲  ⟳  🔊━  1:04 / 2:57              ⏲ 1.5배  ⛶
// - ⟲ ⟳: 10초 뒤로·앞으로. ⏲: 누르면 배속 메뉴. ⛶: 전체 화면 (재생바째로)
// - 단축키: K 재생·멈춤, J / L 10초, ← / → 5초, < / > 배속, M 소리, F 전체 화면 (글 쓰는 칸에서는 안 먹는다. lib/videoControls.shortcutFor)
//   유튜브처럼 영상·재생바를 마지막으로 눌렀을 때만 먹는다 (멈춘 상태에서도). 다른 곳을 누르거나 초점이 나가면 꺼진다. 확인 창(<dialog>)이 떠 있으면 안 먹는다.
// - 재생 중 마우스를 2.5초 움직이지 않거나 영상 밖으로 나가면 재생바가 숨는다. 멈춤·메뉴·자막 크기 칸·화면 배치를 연 동안·끄는 동안·키보드로 고르는 동안은 보인다.
//   자막은 영상에 구워져 있어(burn) 재생바가 보이는 동안 겹칠 수 있다. 그래서 가만히 있으면 빨리 숨긴다
// - 마우스로 영상을 누르면 0.25초 기다렸다 재생·멈춤, 그 안에 한 번 더 누르면 재생·멈춤 없이 전체 화면만 (소리가 끊기지 않게).
// - 손가락으로 누르면 재생·멈춤 없이 재생바만 보이기·숨기기 (재생·멈춤은 ▶/⏸ 버튼으로).
// - 재생 중 영상을 꾹(0.5초) 누르고 있으면 2배속, 떼면 원래 속도 (유튜브처럼, 위에 "2배속" 표시). 꾹 누른 뒤의 클릭은 무시한다.
// - 진행바는 장면 길이대로 칸을 나눈다(칸 사이 3px). 마우스를 올리거나 끄는 동안 작은 화면·장면 이름·시간을 띄운다 (lib/playerPreview).
// props: videoRef (부모가 영상 위치를 직접 옮길 때도 쓴다), videoKey (<video key>, 바뀌면 새 영상), className (<video> 의 class),
//        src (영상 주소. videoKey 가 같은데 src 만 바뀌면(서명 주소를 다시 받음) <video> 를 그대로 두고 주소만 바꿔 재생 위치·재생 상태·배속을 이어 간다),
//        min·max (⟲ ⟳·J·L·←→ 가 옮길 수 있는 범위. 진행바는 영상 전체), onJump(t): 사용자가 진행바를 놓거나 건너뛰기로 옮긴 시각, 나머지는 <video> 에 그대로 (src, onTimeUpdate …)
//        locked (필수 강의를 처음 볼 때, LearningLayer): 1배속보다 빠르게·앞으로 건너뛰기를 누를 수 없게 한다 (진행바로 본 곳보다 앞에 가는 것은 LearningLayer 가 <video> 에서 막는다).
//        onBlocked('skip' | 'rate'): 잠긴 동작을 단축키로 눌렀다, closeFull: true 면 화면 채우기(아래 cover)를 끝낸다
//        chapters ([{title, start}], 서버의 장면 경계. 없으면 한 줄 진행바), preview ({url, version, interval, count, cols}, 서버의 작은 화면 스프라이트. 없으면 시간 글자만)
// 고른 배속은 이 브라우저의 localStorage(video:rate)에 남겨 결과 화면 ↔ 대본 수정 화면, 새로고침에도 그대로.
const readRate = () => { try { return parseRate(window.localStorage.getItem(RATE_KEY)) } catch { return 1 } }
const writeRate = (r) => { try { window.localStorage.setItem(RATE_KEY, String(r)) } catch { /* 저장 못 해도 재생은 그대로 */ } }
const IDLE_MS = 2500
const DOUBLE_MS = 250 // 이 안에 한 번 더 누르면 두 번 누름 (전체 화면)
const VIDEO_EVENTS = ['play', 'pause', 'timeupdate', 'durationchange', 'loadedmetadata', 'volumechange', 'seeked', 'emptied', 'ended']

function Icon({ children, fill = false }) {
  return (
    <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false"
      fill={fill ? 'currentColor' : 'none'} stroke={fill ? 'none' : 'currentColor'} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  )
}
const PlayIcon = () => <Icon fill><path d="M7 4.5v15a1 1 0 0 0 1.5.86l12-7.5a1 1 0 0 0 0-1.72l-12-7.5A1 1 0 0 0 7 4.5z" /></Icon>
const PauseIcon = () => <Icon fill><rect x="6" y="4" width="4" height="16" rx="1" /><rect x="14" y="4" width="4" height="16" rx="1" /></Icon>
const SkipIcon = ({ forward }) => (
  <Icon>
    <path d={forward ? 'M20 12a8 8 0 1 1-2.34-5.66M20 4v4h-4' : 'M4 12a8 8 0 1 0 2.34-5.66M4 4v4h4'} />
    <text x="12" y="15.5" textAnchor="middle" fontSize="8" fontWeight="700" fill="currentColor" stroke="none">{SKIP_SEC}</text>
  </Icon>
)
const VolumeIcon = ({ muted }) => (
  <Icon>
    <path d="M11 5 6 9H3v6h3l5 4V5z" fill="currentColor" />
    {muted ? <path d="m16 9 5 6M21 9l-5 6" /> : <path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />}
  </Icon>
)
// 자막: 채운 둥근 네모에 CC 글자를 뚫은 모양 (유튜브 자막 버튼처럼)
const SubtitleIcon = () => (
  <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false">
    <mask id="player-cc-mask">
      <rect width="24" height="24" fill="#fff" />
      <path d="M10.6 10.2A2.2 2.2 0 1 0 10.6 13.8M17.1 10.2A2.2 2.2 0 1 0 17.1 13.8" fill="none" stroke="#000" strokeWidth="1.8" strokeLinecap="round" />
    </mask>
    <rect x="2" y="5" width="20" height="14" rx="3" fill="currentColor" mask="url(#player-cc-mask)" />
  </svg>
)
const SpeedIcon = () => <Icon><path d="m12 14 4-4" /><path d="M3.34 19a10 10 0 1 1 17.32 0" /></Icon>
const FullIcon = ({ exit }) => (
  <Icon>
    <path d={exit
      ? 'M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3'
      : 'M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3'} />
  </Icon>
)

// subtitle: {open, controls, onToggle} 를 넘기면 배속 버튼 왼쪽에 자막 버튼 (대본 수정 화면만). 전체 화면에서는 숨긴다 (자막 칸이 영상 밖에 있어서)
// layout: {open, blocked, controls, onToggle} 를 넘기면 자막 버튼 바로 왼쪽에 [화면 배치] 버튼 (LayoutButton.jsx). 전체 화면에서는 숨긴다
// overlay: 영상 바로 위, 재생바 아래에 겹칠 것 (영어 자막 EnglishSubtitleLayer). 전체 화면에서도 같이 커진다
export default function VideoPlayer({ videoRef, videoKey, src, className = 'video', min, max, children, onRetry, onError, onJump, subtitle, layout, chapters, preview, overlay = null, locked = false, onBlocked, closeFull = false, ...videoProps }) {
  // <video> 에 처음 붙인 주소: videoKey 가 바뀔 때(새 영상)만 지금 src 로 바꾼다. 같은 영상의 주소 바꾸기는 아래 효과가 직접 한다
  // (src 를 JSX 로 바로 넘기면 React 가 주소를 먼저 바꿔 재생 위치가 0초가 된 뒤라 되돌릴 수 없다)
  const [mounted, setMounted] = useState({ key: videoKey, src })
  if (mounted.key !== videoKey) setMounted({ key: videoKey, src })
  const mountSrc = mounted.key === videoKey ? mounted.src : src
  const applied = useRef({ key: videoKey, src: mountSrc })
  const wrapRef = useRef(null)
  const barRef = useRef(null)
  const [savedRate, setRate] = useState(readRate)
  const rate = locked ? Math.min(savedRate, 1) : savedRate // 잠긴 동안만 1배속까지 (고른 배속은 지우지 않는다)
  const [st, setSt] = useState({ paused: true, t: 0, dur: 0, muted: false, volume: 1 })
  const [active, setActive] = useState(false) // 마우스를 움직인 지 얼마 안 됐다 (재생바 보이기)
  const [menu, setMenu] = useState(false) // 배속 메뉴
  const [dragT, setDragT] = useState(null) // 진행바를 끄는 중이면 그 시각
  const [hoverT, setHoverT] = useState(null) // 눌리지 않은 채 진행바 위에 올린 자리의 시각 (미리보기 표시만, 영상은 옮기지 않는다)
  const [pointX, setPointX] = useState(null) // 미리보기를 띄울 커서 위치 (진행바 왼쪽 기준 px)
  const [holding, setHolding] = useState(false) // 영상을 꾹 눌러 2배속 중
  const [spriteUrl, setSpriteUrl] = useState(null) // 다 받은 미리보기 그림 주소 (다 받기 전에는 시간 글자만)
  const [nativeFull, setFull] = useState(false)
  const [cover, setCover] = useState(false) // 전체 화면 기능이 없는 아이폰에서 잠긴 영상: 영상만 크게 하면 아이폰 재생바가 나오므로 우리 재생바째로 화면을 채운다
  const full = nativeFull || cover
  const [tapHidden, setTapHidden] = useState(false) // 손가락으로 눌러 재생바를 숨겼다 (멈춤이어도 숨긴다)
  const [loadFailed, setLoadFailed] = useState(false) // 영상을 불러오지 못했다 (주소가 만료됐거나 파일이 없다)
  const idleTimer = useRef(null)
  const clickTimer = useRef(null) // 한 번 누름을 0.25초 미루는 타이머
  const armed = useRef(false) // 단축키가 먹는가: 영상·재생바를 마지막으로 눌렀다
  const touch = useRef(false) // 방금 누른 것이 손가락인가

  // 영상 상태를 화면에 (재생·시간·소리). 새 영상이 붙으면 다시 건다
  useEffect(() => {
    const v = videoRef.current
    if (!v) return undefined
    const sync = () => setSt({
      paused: v.paused, t: v.currentTime, dur: Number.isFinite(v.duration) ? v.duration : 0, muted: v.muted || v.volume === 0, volume: v.volume,
    })
    sync()
    VIDEO_EVENTS.forEach((e) => v.addEventListener(e, sync))
    return () => VIDEO_EVENTS.forEach((e) => v.removeEventListener(e, sync))
  }, [videoRef, videoKey])

  // 서명 주소를 다시 받아 주소만 바뀌었다(같은 videoKey): <video> 를 새로 만들지 않고 주소만 바꾼 뒤 재생 위치·재생 상태·배속을 되돌린다
  useEffect(() => {
    const v = videoRef.current
    const next = { key: videoKey, src }
    const action = sourceAction(applied.current, next)
    if (action === 'remount') applied.current = { key: videoKey, src: mountSrc } // 새 <video> 가 mountSrc 로 붙었다
    if (sourceAction(applied.current, next) === 'swap' && v) {
      applied.current = next
      swapSource(v, src)
    }
  }, [videoRef, videoKey, src, mountSrc])

  // 배속: 새 영상(다시 만든 영상 포함)에도 다시 건다. defaultPlaybackRate 도 같이 (다시 불러오면 브라우저가 이 값으로 되돌린다)
  useEffect(() => {
    const v = videoRef.current
    if (!v) return
    v.defaultPlaybackRate = rate
    v.playbackRate = rate
  }, [videoRef, videoKey, rate])

  // 전체 화면이 바뀌면 (Esc 로 나와도) 아이콘을 맞춘다
  useEffect(() => {
    const onFs = () => setFull(document.fullscreenElement === wrapRef.current)
    document.addEventListener('fullscreenchange', onFs)
    return () => document.removeEventListener('fullscreenchange', onFs)
  }, [])

  // 화면 채우기: Esc 로 나오고, 확인 문제가 뜨면(closeFull) 끝낸다 (문제 칸은 영상 밖에 있다)
  useEffect(() => { if (closeFull) setCover(false) }, [closeFull])
  useEffect(() => {
    if (!cover) return undefined
    const onKey = (e) => { if (e.key === 'Escape') setCover(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [cover])

  // 배속 메뉴: 바깥을 누르거나 Esc 면 닫는다
  useEffect(() => {
    if (!menu) return undefined
    const onDown = (e) => { if (!e.target.closest('.player-speed')) setMenu(false) }
    const onKey = (e) => { if (e.key === 'Escape') setMenu(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [menu])

  useEffect(() => () => {
    clearTimeout(idleTimer.current)
    clearTimeout(clickTimer.current)
  }, [])

  // 단축키 켜고 끄기: 영상·재생바 안을 누르거나 초점이 들어오면 켜고, 바깥을 누르거나 초점이 나가면 끈다
  useEffect(() => {
    const inside = (t) => Boolean(wrapRef.current && t && wrapRef.current.contains(t))
    const onDown = (e) => { armed.current = inside(e.target) }
    const onFocusIn = (e) => { armed.current = inside(e.target) }
    document.addEventListener('pointerdown', onDown, true)
    document.addEventListener('focusin', onFocusIn)
    return () => {
      document.removeEventListener('pointerdown', onDown, true)
      document.removeEventListener('focusin', onFocusIn)
    }
  }, [])

  // 미리보기 그림: 버전(영상을 다시 만들면 바뀐다)마다 한 번만 받는다. 서명 주소가 다시 와도 버전이 같으면 새로 받지 않는다
  const previewUrl = preview && preview.url
  const previewVersion = preview && (preview.version || preview.url)
  const previewUrlRef = useRef(previewUrl)
  previewUrlRef.current = previewUrl
  useEffect(() => {
    setSpriteUrl(null)
    const url = previewUrlRef.current
    if (!previewVersion || !url) return undefined
    let alive = true
    const img = new Image()
    img.onload = () => { if (alive) setSpriteUrl(url) }
    img.src = url
    return () => { alive = false }
  }, [previewVersion])

  // 꾹 누르기 2배속: 지금 고른 배속(rate)은 바꾸지 않고(저장도 안 한다) 영상 속도만 잠깐 바꾼다
  const rateRef = useRef(rate)
  rateRef.current = rate
  const hold = useRef(null)
  if (!hold.current) {
    hold.current = makeHold({
      onStart: () => {
        const v = videoRef.current
        if (v) v.playbackRate = holdRate(rateRef.current)
        clearTimeout(clickTimer.current) // 바로 앞의 한 번 누름(재생·멈춤 대기)도 없던 일로
        clickTimer.current = null
        setHolding(true)
      },
      onEnd: () => {
        const v = videoRef.current
        if (v) v.playbackRate = rateRef.current
        setHolding(false)
      },
    })
  }
  useEffect(() => () => hold.current.cancel(), [])
  useEffect(() => { hold.current.cancel() }, [videoKey, locked]) // 새 영상이거나 잠기면 끝낸다
  function onVideoDown(e) {
    const v = video()
    if (locked || !v || v.paused || v.ended || (e.pointerType === 'mouse' && e.button !== 0)) return // 재생 중일 때만
    hold.current.down()
  }
  const endHold = () => hold.current.up()

  const video = () => videoRef.current
  function wake() {
    setTapHidden(false)
    setActive(true)
    clearTimeout(idleTimer.current)
    idleTimer.current = setTimeout(() => setActive(false), IDLE_MS)
  }
  function togglePlay() {
    const v = video()
    if (!v) return
    if (v.paused || v.ended) v.play().catch(() => {})
    else v.pause()
  }
  function skip(delta) {
    const v = video()
    if (locked && delta > 0) { if (onBlocked) onBlocked('skip'); return }
    if (!v || v.readyState < 1) return // 길이를 읽기 전에는 옮기지 않는다
    const t = skipTo(v.currentTime, delta, { duration: v.duration, min, max })
    v.currentTime = t
    wake()
    if (onJump) onJump(t)
  }
  function pickRate(r) {
    if (locked && r > 1) { if (onBlocked) onBlocked('rate'); return }
    setRate(r)
    writeRate(r)
  }
  function toggleMute() {
    const v = video()
    if (!v) return
    if (v.muted || v.volume === 0) {
      v.muted = false
      if (v.volume === 0) v.volume = 0.5
    } else v.muted = true
  }
  function setVolume(value) {
    const v = video()
    if (!v) return
    v.volume = value
    v.muted = value === 0
  }
  function hideBar() {
    clearTimeout(idleTimer.current)
    setActive(false)
    setTapHidden(true)
  }
  // 영상을 눌렀을 때. 손가락: 재생바만 보이기·숨기기. 마우스: 0.25초 안에 또 누르면 전체 화면만, 아니면 재생·멈춤
  function onVideoClick() {
    if (!hold.current.takeClick()) return // 꾹 누른 뒤 손을 뗄 때 오는 클릭: 재생·멈춤·전체 화면을 바꾸지 않는다
    if (touch.current) {
      if (shown) hideBar()
      else wake()
      return
    }
    if (clickTimer.current) {
      clearTimeout(clickTimer.current)
      clickTimer.current = null
      toggleFull()
      return
    }
    clickTimer.current = setTimeout(() => {
      clickTimer.current = null
      togglePlay()
    }, DOUBLE_MS)
  }
  function toggleFull() {
    const wrap = wrapRef.current
    const v = video()
    if (!wrap) return
    if (cover) setCover(false)
    else if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
    else if (wrap.requestFullscreen) wrap.requestFullscreen().catch(() => {})
    else if (locked) setCover(true)
    else if (v && v.webkitEnterFullscreen) v.webkitEnterFullscreen() // 아이폰 사파리는 영상만 전체 화면
  }

  // 진행바: 누른 자리로 옮기고, 끄는 동안 따라간다 (손을 떼면 그 자리)
  function seekAt(e) {
    const bar = barRef.current
    const v = video()
    if (!bar || !v || !(st.dur > 0)) return null
    const r = bar.getBoundingClientRect()
    setPointX(Math.min(r.width, Math.max(0, e.clientX - r.left)))
    return timeAtX(e.clientX, r.left, r.width, v.duration)
  }
  // 끄는 동안 영상 위치는 100ms 마다 한 번만 옮기고 (SEEK_THROTTLE_MS), 손을 떼면 마지막 위치로 한 번 더 옮긴다
  const seeker = useRef(null)
  if (!seeker.current) seeker.current = makeSeekThrottle((t) => { const v = videoRef.current; if (v) v.currentTime = t })
  const lastDragT = useRef(0)
  useEffect(() => () => seeker.current.cancel(), [])
  const dragging = useRef(false) // 누르고 끄는 중 (state 는 다음 그림 전까지 옛값이라 move 가 연달아 올 때를 위해 ref 로 따로 둔다)
  function onBarDown(e) {
    if (!barDragStarts(e)) return
    const t = seekAt(e)
    if (t === null) return
    e.currentTarget.setPointerCapture(e.pointerId)
    dragging.current = true
    lastDragT.current = t
    setDragT(t)
    setHoverT(null)
    wake()
    seeker.current.flush(t)
  }
  // 눌렀을 때만 옮긴다. 누르지 않은 hover 는 미리보기 시각만 갱신 (영상 위치는 그대로)
  function onBarMove(e) {
    const t = seekAt(e)
    if (t === null) return
    const action = barMoveAction(dragging.current, e)
    if (action === 'hover') { if (e.pointerType === 'mouse') setHoverT(t); return }
    if (action === 'end') { onBarUp(); return }
    lastDragT.current = t
    setDragT(t)
    seeker.current.push(t)
  }
  // 놓으면(또는 끌기가 끊기면) 마지막 위치로 정확히 한 번 옮기고 끝낸다
  function onBarUp() {
    const was = dragging.current
    if (was) seeker.current.flush(lastDragT.current)
    dragging.current = false
    setDragT(null)
    if (was && onJump) onJump(lastDragT.current) // 손을 뗀 자리만 알린다 (끄는 동안은 알리지 않는다)
  }

  // 단축키는 페이지 어디서나 (최신 함수를 쓰도록 ref 로)
  const actions = useRef(null)
  actions.current = { skip, togglePlay, toggleMute, toggleFull, rate, pickRate, wake }
  useEffect(() => {
    const onKey = (e) => {
      if (!armed.current || document.querySelector('dialog[open]')) return
      const act = shortcutFor(e)
      if (!act || !videoRef.current) return
      e.preventDefault() // ← / → 가 페이지를 옆으로 밀지 않게
      const a = actions.current
      if (act.type === 'skip') a.skip(act.delta)
      else if (act.type === 'rate') a.pickRate(stepRate(a.rate, act.dir))
      else if (act.type === 'play') a.togglePlay()
      else if (act.type === 'mute') a.toggleMute()
      else if (act.type === 'fullscreen') a.toggleFull()
      a.wake()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [videoRef])

  // 주소가 바뀌면(새 영상이나 새로 받은 서명 주소) 오류 표시를 지운다
  useEffect(() => { setLoadFailed(false) }, [videoKey, src])
  function retryLoad() {
    setLoadFailed(false)
    if (onRetry) onRetry() // 부모가 주소를 새로 받는다 (서명 주소는 바뀌어 새로 불러온다)
    const v = videoRef.current
    if (v) v.load() // 주소가 그대로여도 다시 요청한다
  }

  const shownT = dragT ?? st.t
  // 진행바 칸 (장면마다) 과 미리보기: 끄는 중이면 끄는 자리, 아니면 마우스를 올린 자리
  const segments = chapterSegments(chapters, st.dur)
  const peekT = dragT ?? hoverT
  const peekSeg = peekT === null ? -1 : segmentAt(segments, peekT)
  const wrapW = wrapRef.current ? wrapRef.current.clientWidth : 0
  const size = previewSize(wrapW)
  const sprite = spriteUrl && peekT !== null ? spriteStyle(preview, peekT, size) : null
  let peekLeft = 0
  let peekW = 0
  if (peekT !== null && pointX !== null && barRef.current && wrapRef.current) {
    const bar = barRef.current.getBoundingClientRect()
    const wrap = wrapRef.current.getBoundingClientRect()
    peekW = sprite ? size.width : 0
    // 그림이 없으면 글자 말풍선 폭을 모르니 가운데 정렬 대신 넉넉히 잡는다 (시간만: 60px)
    const boxW = sprite ? size.width : 60
    peekLeft = previewLeft(pointX, boxW, wrap.left - bar.left, wrap.right - bar.left)
    if (!sprite) peekLeft += boxW / 2 // 시간 글자는 가운데 기준(translateX(-50%))
  }
  const peekTitle = segments.length > 1 && peekSeg >= 0 ? segments[peekSeg].title : ''
  // 자막 크기 칸·화면 배치를 열어 둔 동안은 숨기지 않는다 (재생바의 버튼으로 연 칸이라 버튼이 사라지면 닫을 곳을 잃는다)
  const panelOpen = Boolean((subtitle && subtitle.open) || (layout && layout.open))
  const shown = barVisible({ paused: st.paused, tapHidden, active, menu, dragging: dragT !== null, panelOpen })
  return (
    <div
      ref={wrapRef}
      className={`player${shown ? '' : ' is-idle'}${full ? ' is-full' : ''}${cover ? ' is-cover' : ''}`}
      onPointerDown={(e) => { touch.current = e.pointerType === 'touch' }}
      // 손가락은 누를 때도 move·leave 가 와서 재생바가 바로 다시 나오거나 숨으므로 마우스에서만
      onPointerMove={(e) => { if (e.pointerType !== 'touch') wake() }}
      onPointerLeave={(e) => { if (e.pointerType !== 'touch') { clearTimeout(idleTimer.current); setActive(false) } }}
      onFocus={wake}
    >
      <video
        key={videoKey} ref={videoRef} className={className} preload="metadata" playsInline src={mountSrc} {...videoProps}
        onClick={onVideoClick}
        onPointerDown={onVideoDown} onPointerUp={endHold} onPointerCancel={endHold} onPointerLeave={endHold}
        // 손가락으로 꾹 누르면 휴대폰이 '저장·공유' 메뉴를 띄운다: 영상 위에서는 막는다 (마우스 오른쪽 버튼 메뉴는 그대로)
        onContextMenu={(e) => { if (touch.current) e.preventDefault() }}
        onError={(e) => { setLoadFailed(true); if (onError) onError(e) }}
      >
        {children}
      </video>
      {overlay}
      {holding && <div className="player-hold" aria-live="polite">{holdRate(rate)}배속 ▶▶</div>}
      {loadFailed && (
        <div className="player-error" role="alert">
          <p>영상을 불러오지 못했어요</p>
          <button type="button" className="primary" onClick={retryLoad}>다시 불러오기</button>
          {layout && !full && <LayoutButton {...layout} text />}
        </div>
      )}

      {/* 재생바 버튼을 손가락으로 누르는 동안에는 숨지 않게 다시 센다 */}
      <div className="player-bar" onPointerDown={(e) => { if (e.pointerType === 'touch') wake() }}>
        <div
          ref={barRef} className={`player-progress${dragT !== null ? ' is-dragging' : ''}`}
          role="slider" tabIndex={0} aria-label="재생 위치"
          aria-valuemin={0} aria-valuemax={Math.round(st.dur)} aria-valuenow={Math.round(shownT)}
          aria-valuetext={`${formatTime(shownT)} / ${formatTime(st.dur)}`}
          style={{ '--played': `${percent(shownT, st.dur)}%` }}
          onPointerDown={onBarDown} onPointerMove={onBarMove} onPointerUp={onBarUp} onPointerCancel={onBarUp} onLostPointerCapture={onBarUp}
          onPointerLeave={() => setHoverT(null)}
        >
          {peekT !== null && pointX !== null && (sprite ? (
            <div className="player-preview" aria-hidden="true" style={{ left: `${peekLeft}px`, width: `${peekW}px` }}>
              <div className="player-preview-frame" style={{ width: `${size.width}px`, height: `${size.height}px`, backgroundImage: `url("${spriteUrl}")`, ...sprite }} />
              {peekTitle && <div className="player-preview-title">{peekTitle}</div>}
              <div className="player-preview-time">{formatTime(peekT)}</div>
            </div>
          ) : (
            <span className="player-progress-hover" aria-hidden="true" style={{ left: `${peekLeft}px` }}>{formatTime(peekT)}</span>
          ))}
          <div className="player-progress-segments">
            {segments.map((seg) => (
              <div key={seg.index} className={`player-progress-track${seg.index === peekSeg ? ' is-hover' : ''}`} style={segmentStyle(seg, segments.length)}>
                <div className="player-progress-fill" style={{ width: `${segmentFill(seg, shownT)}%` }} />
              </div>
            ))}
          </div>
          <div className="player-progress-thumb" />
        </div>

        <div className="player-row">
          <button type="button" className="player-btn" aria-label={st.paused ? '재생' : '일시정지'} title={st.paused ? '재생 (K)' : '일시정지 (K)'}
            onClick={togglePlay}>
            {st.paused ? <PlayIcon /> : <PauseIcon />}
          </button>
          <button type="button" className="player-btn" aria-label={`${SKIP_SEC}초 뒤로`} title={`${SKIP_SEC}초 뒤로 (J)`} onClick={() => skip(-SKIP_SEC)}>
            <SkipIcon />
          </button>
          <button type="button" className="player-btn" aria-label={`${SKIP_SEC}초 앞으로`} disabled={locked}
            title={locked ? '필수 강의는 처음 볼 때 앞으로 건너뛸 수 없어요' : `${SKIP_SEC}초 앞으로 (L)`} onClick={() => skip(SKIP_SEC)}>
            <SkipIcon forward />
          </button>
          <div className="player-volume">
            <button type="button" className="player-btn" aria-label={st.muted ? '소리 켜기' : '소리 끄기'} title={st.muted ? '소리 켜기 (M)' : '소리 끄기 (M)'}
              onClick={toggleMute}>
              <VolumeIcon muted={st.muted} />
            </button>
            <input
              type="range" className="player-volume-range" aria-label="소리 크기" min={0} max={1} step={0.05}
              value={st.muted ? 0 : st.volume} style={{ '--fill': `${(st.muted ? 0 : st.volume) * 100}%` }}
              onChange={(e) => setVolume(Number(e.target.value))}
            />
          </div>
          <span className="player-time">{formatTime(shownT)} / {formatTime(st.dur)}</span>

          <span className="player-spacer" />

          {layout && !full && <LayoutButton {...layout} />}
          {subtitle && !full && (
            <button type="button" className={`player-btn${subtitle.open ? ' is-on' : ''}`} aria-label="자막 크기와 위치" title="자막 크기와 위치"
              aria-expanded={subtitle.open} aria-controls={subtitle.controls} onClick={subtitle.onToggle}>
              <SubtitleIcon />
            </button>
          )}
          <div className="player-speed">
            <button type="button" className={`player-btn${rate !== 1 ? ' has-label' : ''}`} aria-label={`재생 속도 ${rateLabel(rate)}`} title="재생 속도 (< >)"
              aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
              <SpeedIcon />
              {rate !== 1 && <span className="player-speed-value">{rateLabel(rate)}</span>}
            </button>
            {menu && (
              <div className="player-menu" role="menu" aria-label="재생 속도">
                <div className="player-menu-title">재생 속도</div>
                {RATES.map((r) => (
                  <button key={r} type="button" role="menuitemradio" aria-checked={r === rate} className="player-menu-item" disabled={locked && r > 1}
                    onClick={() => { pickRate(r); setMenu(false) }}>
                    <span className="player-menu-check" aria-hidden="true">{r === rate ? '✓' : ''}</span>
                    {rateLabel(r)}
                  </button>
                ))}
              </div>
            )}
          </div>
          <button type="button" className="player-btn" aria-label={full ? '전체 화면 끄기' : '전체 화면'} title={full ? '전체 화면 끄기 (F)' : '전체 화면 (F)'}
            onClick={toggleFull}>
            <FullIcon exit={full} />
          </button>
        </div>
      </div>
    </div>
  )
}
