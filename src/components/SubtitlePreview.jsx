import { useEffect, useRef, useState } from 'react'
import {
  TWEEN_MS, bandRect, bandStyle, canvasSize, coverArea, easeOut, fillArea, frameSchedule, lerpStyle, liftLabel, previewText, sizeLabel, subtitleLines, videoBox,
} from '../lib/subtitleSize'
import './SubtitleSize.css'

// 대본 수정 화면의 자막 크기·위치 미리보기. <video> 는 children 그대로 두고 감싸기만 한다 (팀의 <video> 줄은 바꾸지 않는다).
// 영상은 늘 같은 상자로 감싼다 (미리보기를 켤 때 감싸면 <video> 가 새로 만들어져 재생 위치를 잃는다).
// enabled 가 아니면(자막을 화면에 넣지 않은 영상) 크기 미리보기는 없다.
// live: 대본 문장을 고치는 동안 {text} (입력하는 대로). 슬라이더와 상관없이 그동안 계속 덮어 그리고, 왼쪽 위에 "입력하는 대로 반영 중".
//   자막은 최대 2줄 (lib subtitleLines). canvas 로 그릴 수 없으면(enabled 아님, 다른 출처 영상) 화면 아래쪽을 어두운 띠로 덮고 그 위에 쓴다.
// 슬라이더를 만지기 시작하면 영상 요소 전체를 덮는 canvas 를 띄운다 (부분 덮기 없음, 영상과 같은 모서리로 잘린다):
//   - 영상의 지금 프레임을 통째로 그리고, 자막이 오는 아래쪽(lib fillArea)은 바로 위 8px 줄을 늘려 채운 뒤 새 크기·위치의 띠 하나를 그린다
//   - 재생 중이면 영상 프레임마다(requestVideoFrameCallback, 없으면 rAF) 다시 그려 영상이 계속 움직인다. 소리·재생·시각은 영상 그대로
//   - 멈춤이면 지금 프레임 한 장. 크기·위치가 바뀌면 띠는 150ms ease-out 으로 옮겨 간다 (움직임 줄이기면 바로)
//   - 덮는 동안만 video.controls 를 끈다 (ref 로만, 기본 재생바가 canvas 경계에서 잘려 보이지 않게). 끝나면 원래 값으로 되돌린다
// 끝나는 때: 손을 떼고 약 1초 뒤, 또는 마우스가 영상 위로 들어오거나 영상을 누르거나 다른 키를 누르면 즉시 (opacity 150ms).
//   영상이 바뀌거나(다시 만든 뒤), 장면을 옮겨 영상 위치가 바뀌거나(seeking), 컴포넌트가 사라질 때도 반드시 되돌린다.
// 프레임을 읽을 수 없으면(다른 출처 영상 등) canvas 를 띄우지 않는다 (슬라이더 값 표시만). 미리보기 요소는 모두 pointer-events: none.
// scale·saved: 고르는 중인 모양과 저장된 모양 {scale, lift} (크기 숫자만 와도 위치 0). videoKey: 감싼 <video> 의 key
const LINGER_MS = 1000
const SLIDER = '.subtitle-size-range'
const FALLBACK_FONT = 'Pretendard, -apple-system, system-ui, sans-serif'

const asStyle = (v) => (v && typeof v === 'object' ? { scale: v.scale, lift: v.lift || 0 } : Number.isFinite(v) ? { scale: v, lift: 0 } : null)
const isSlider = (t) => Boolean(t && t.matches && t.matches(SLIDER))
const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath()
  if (ctx.roundRect) {
    ctx.roundRect(x, y, w, h, r)
    return
  }
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

export default function SubtitlePreview({ enabled, videoKey, scale, saved, text, live = null, children }) {
  const ref = useRef(null)
  const canvasRef = useRef(null)
  const lingerRef = useRef(null)
  const draggingRef = useRef(false)
  const controlsRef = useRef(null) // {el, orig}: 끈 재생바 (되돌릴 원래 값)
  const shownRef = useRef(null) // 지금 그리고 있는 모양 (보간 중이면 중간 값)
  const tweenRef = useRef(null) // {from, to, start}
  const kickRef = useRef(() => {}) // 그리기를 다시 깨운다
  const latest = useRef({}) // 그리기에 쓰는 최신 값 (고리를 다시 만들지 않으려고)
  const [size, setSize] = useState(null) // 영상 요소 크기 {w, h, x, y} (감싼 상자 기준)
  const [showing, setShowing] = useState(false) // 조절하는 중 (canvas 를 띄운다)
  const [drawn, setDrawn] = useState(false) // 이번에 한 장이라도 그렸다 (그 전에는 보이지 않는다)
  const [failed, setFailed] = useState(false) // 프레임을 읽을 수 없다
  const [radius, setRadius] = useState('0px') // 영상 모서리 (canvas 를 같은 모양으로 자른다)
  const cur = asStyle(scale)
  const sav = asStyle(saved)
  const box = size && videoBox(size.w, size.h)
  const liveOn = Boolean(live)
  const liveLines = liveOn ? subtitleLines(live.text, cur ? cur.scale : 100).lines : []
  const canvasLive = liveOn && enabled && !failed && Boolean(cur) // 입력 중 자막을 canvas 로 (아니면 아래쪽 띠)
  const active = showing || canvasLive // canvas 를 그리는 중
  latest.current = {
    cur, sav, size, box, live: canvasLive,
    lines: canvasLive ? (liveLines.length ? liveLines : ['']) : [cur ? previewText(text, cur.scale) || '자막 미리보기' : ''],
  }

  const video = () => (ref.current ? ref.current.querySelector('video') : null)
  const restoreControls = () => {
    const c = controlsRef.current
    if (c) {
      c.el.controls = c.orig
      controlsRef.current = null
    }
  }
  // 슬라이더 미리보기만 끝낸다. 입력 중 자막(live)은 그리던 것을 그대로 둔다 (live 가 끝나면 아래 효과가 정리한다)
  const hide = () => {
    clearTimeout(lingerRef.current)
    draggingRef.current = false
    setShowing(false)
    if (latest.current.live) return
    restoreControls()
    setDrawn(false)
  }
  const start = () => {
    clearTimeout(lingerRef.current)
    if (!failed && latest.current.cur && latest.current.box) setShowing(true)
  }
  const endSoon = () => {
    clearTimeout(lingerRef.current)
    lingerRef.current = setTimeout(hide, LINGER_MS)
  }
  const hideRef = useRef(hide)
  hideRef.current = hide

  // 사라질 때 반드시 재생바를 되돌린다
  useEffect(() => () => {
    clearTimeout(lingerRef.current)
    restoreControls()
  }, [])

  // 그리기가 모두 끝나면(슬라이더도 입력도 아님) 재생바를 되돌리고 다음에는 첫 장부터 다시 보인다
  useEffect(() => {
    if (active) return
    restoreControls()
    setDrawn(false)
  }, [active])

  // 입력하는 대로: 글이 바뀌면 멈춘 화면에도 다시 그린다
  const liveKey = canvasLive ? liveLines.join('\n') : null
  useEffect(() => {
    if (liveKey !== null) kickRef.current()
  }, [liveKey])

  // 영상 요소 크기·모서리
  useEffect(() => {
    const v = video()
    if (!v) return undefined
    const measure = () => {
      const next = { w: v.clientWidth, h: v.clientHeight, x: v.offsetLeft, y: v.offsetTop }
      setSize((prev) => (prev && prev.w === next.w && prev.h === next.h && prev.x === next.x && prev.y === next.y ? prev : next))
      setRadius(getComputedStyle(v).borderRadius || '0px')
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(v)
    return () => ro.disconnect()
  }, [videoKey])

  // 영상이 바뀌거나 장면을 옮기면(저장된 모양이 바뀌거나 영상 위치를 옮기면) 끝내고 되돌린다
  const savScale = sav ? sav.scale : null
  const savLift = sav ? sav.lift : 0
  useEffect(() => {
    setFailed(false)
    const v = enabled ? video() : null
    const onSeeking = () => hideRef.current()
    if (v) v.addEventListener('seeking', onSeeking)
    return () => {
      if (v) v.removeEventListener('seeking', onSeeking)
      hideRef.current()
    }
  }, [enabled, videoKey, savScale, savLift])

  // 값이 바뀌면: 그리는 모양을 새 값 쪽으로 150ms 보간 (움직임 줄이기면 바로)
  const curScale = cur ? cur.scale : null
  const curLift = cur ? cur.lift : 0
  useEffect(() => {
    if (curScale === null) return
    const to = { scale: curScale, lift: curLift }
    if (!shownRef.current || reducedMotion()) {
      shownRef.current = to
      tweenRef.current = null
    } else {
      tweenRef.current = { from: { ...shownRef.current }, to, start: performance.now() }
    }
    kickRef.current()
  }, [curScale, curLift])

  // 그리기: 조절하는 동안과 입력하는 동안만. 옮겨 가는 중이면 rAF, 재생 중이면 영상 프레임마다, 멈춤이면 한 장 (seek·재생 때 다시)
  useEffect(() => {
    const v = video()
    const canvas = canvasRef.current
    if (!active || !v || !canvas) return undefined
    let raf = null
    let vfc = null
    let checked = false
    const draw = () => {
      const { sav: from, size: s, box: b, lines } = latest.current
      const now = shownRef.current
      if (!from || !s || !b || !now || v.readyState < 2 || !v.videoWidth) return
      const dpr = window.devicePixelRatio || 1
      const px = canvasSize({ width: s.w, height: s.h }, dpr)
      if (canvas.width !== px.width || canvas.height !== px.height) {
        canvas.width = px.width
        canvas.height = px.height
      }
      const ctx = canvas.getContext('2d')
      ctx.setTransform(px.width / s.w, 0, 0, px.height / s.h, 0, 0)
      ctx.fillStyle = getComputedStyle(v).backgroundColor || '#000' // 영상 둘레(가운데 맞춤으로 남는 곳)는 영상 요소 배경색
      ctx.fillRect(0, 0, s.w, s.h)
      ctx.translate(b.left, b.top)
      // 1) 지금 프레임 통째로
      ctx.drawImage(v, 0, 0, v.videoWidth, v.videoHeight, 0, 0, b.width, b.height)
      if (!checked) {
        try {
          ctx.getImageData(0, 0, 1, 1) // 다른 출처 영상이면 여기서 막힌다
          checked = true
        } catch {
          setFailed(true)
          hideRef.current()
          return
        }
      }
      // 2) 자막이 오는 아래쪽: 바로 위 8px 줄을 늘려 채운다 (원래 띠 지우기)
      const f = fillArea(from, now)
      const ky = v.videoHeight / 1080
      ctx.drawImage(v, 0, f.srcY * ky, v.videoWidth, f.srcH * ky, 0, f.y * b.r, b.width, (1080 - f.y) * b.r)
      // 3) 새 띠 하나 (렌더러 Subtitle.tsx 와 같은 모양). 입력 중이면 최대 2줄, 글이 비면 띠 없이 지운 화면만
      const family = getComputedStyle(document.documentElement).getPropertyValue('--font-family').trim() || FALLBACK_FONT
      ctx.font = `700 ${(48 * now.scale / 100) * b.r}px ${family}`
      if (lines.some(Boolean)) {
        const width = Math.max(...lines.map((l) => ctx.measureText(l).width))
        const r = bandRect(now.scale, now.lift, width, b, lines.length)
        const lineH = bandStyle(now.scale, b).lineHeight
        ctx.fillStyle = 'rgba(0, 0, 0, 0.6)'
        roundRect(ctx, r.x, r.y, r.w, r.h, r.radius)
        ctx.fill()
        ctx.fillStyle = '#ffffff'
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        const top = r.y + (r.h - lineH * lines.length) / 2
        lines.forEach((l, k) => ctx.fillText(l, b.width / 2, top + lineH * (k + 0.5)))
      }
      // 첫 장을 그린 뒤에 재생바를 끈다 (덮기 전에 끄면 깜빡인다)
      if (!controlsRef.current) {
        controlsRef.current = { el: v, orig: v.controls }
        v.controls = false
      }
      setDrawn(true)
    }
    const tick = (t) => {
      raf = null
      vfc = null
      const tw = tweenRef.current
      if (tw) {
        const k = (t - tw.start) / TWEEN_MS
        shownRef.current = lerpStyle(tw.from, tw.to, easeOut(k))
        if (k >= 1) {
          shownRef.current = tw.to
          tweenRef.current = null
        }
      }
      draw()
      schedule()
    }
    const schedule = () => {
      const kind = frameSchedule({ tweening: Boolean(tweenRef.current), paused: v.paused, hasVideoFrameCallback: typeof v.requestVideoFrameCallback === 'function' })
      if (kind === 'raf') raf = requestAnimationFrame(tick)
      else if (kind === 'vfc') vfc = v.requestVideoFrameCallback((t) => tick(t))
    }
    const kick = () => {
      if (raf === null && vfc === null) raf = requestAnimationFrame(tick)
    }
    kickRef.current = kick
    kick()
    const events = ['seeked', 'play', 'pause', 'loadeddata']
    events.forEach((e) => v.addEventListener(e, kick))
    return () => {
      if (raf !== null) cancelAnimationFrame(raf)
      if (vfc !== null && typeof v.cancelVideoFrameCallback === 'function') v.cancelVideoFrameCallback(vfc)
      kickRef.current = () => {}
      events.forEach((e) => v.removeEventListener(e, kick))
    }
  }, [active, videoKey])

  // 슬라이더를 만지면 시작, 손을 떼면 약 1초 뒤 끝. 영상을 누르거나 다른 키를 누르면 즉시 끝
  useEffect(() => {
    if (!enabled) return undefined
    const down = (e) => {
      if (isSlider(e.target)) {
        draggingRef.current = true
        start()
      } else if (ref.current && ref.current.contains(e.target)) {
        hideRef.current()
      }
    }
    const up = () => {
      if (!draggingRef.current) return
      draggingRef.current = false
      endSoon()
    }
    const key = (e) => {
      if (isSlider(e.target)) {
        start()
        endSoon()
      } else {
        hideRef.current()
      }
    }
    document.addEventListener('pointerdown', down)
    document.addEventListener('pointerup', up)
    document.addEventListener('pointercancel', up)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('pointerup', up)
      document.removeEventListener('pointercancel', up)
      document.removeEventListener('keydown', key)
    }
  }, [enabled, failed])

  const visible = active && drawn
  const cover = liveOn && !canvasLive && box ? coverArea(box) : null // canvas 를 못 쓰는 입력 중 자막
  return (
    <div className={`subtitle-preview${enabled ? ' has-bar' : ''}`} ref={ref} onMouseEnter={() => hideRef.current()}>
      {children}
      {enabled && size && !failed && (
        <div className={`subtitle-preview-layer${visible ? '' : ' is-hidden'}`} aria-hidden="true"
          style={{ left: size.x, top: size.y, width: size.w, height: size.h, borderRadius: radius }}>
          <canvas ref={canvasRef} className="subtitle-preview-canvas" style={{ width: size.w, height: size.h }} />
          {cur && !liveOn && <span className="subtitle-preview-tag">미리보기 {sizeLabel(cur.scale)}{cur.lift > 0 ? ` · ${liftLabel(cur.lift)}` : ''}</span>}
        </div>
      )}
      {cover && (
        <div className="subtitle-live-cover" aria-hidden="true"
          style={{ left: size.x + cover.x, top: size.y + cover.y, width: cover.w, height: cover.h, '--live-r': cover.r }}>
          {liveLines.map((l, k) => <span key={k}>{l}</span>)}
        </div>
      )}
      {liveOn && size && (
        <span className="subtitle-live-badge" role="status" style={{ left: size.x, top: size.y }}>입력하는 대로 반영 중</span>
      )}
    </div>
  )
}
