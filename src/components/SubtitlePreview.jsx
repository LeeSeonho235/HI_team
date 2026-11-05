import { useEffect, useRef, useState } from 'react'
import { BAND_BELOW_Y, BAND_INNER_Y, bandStyle, burnedBand, coverRect, cssRgb, previewText, sizeLabel, videoBox } from '../lib/subtitleSize'
import './SubtitleSize.css'

// 대본 수정 화면 영상 위의 자막 크기 미리보기. <video> 는 children 그대로 두고 감싸기만 한다.
// enabled 가 아니면(자막을 화면에 넣지 않은 영상) 감싸지도 않아 화면이 지금과 같다. 영상에 따라 정해지므로 씬을 옮겨도 바뀌지 않는다.
// 고르는 중인 크기(scale)가 저장된 크기(saved)와 다를 때만 그린다. 화면에는 자막 띠가 하나만 보이게:
//   지금 프레임에서 구워진 띠의 사각형(가로 범위와 색)을 두 줄만 읽어 찾고, 그 사각형만 띠 바깥 배경색으로 덮은 뒤 새 크기의 띠를 같은 띠 색으로 그린다.
//   (작게 줄여도 원래 띠가 삐져나오지 않는다. 지금 자막이 없는 순간이거나 프레임을 읽을 수 없으면 덮지 않고 새 띠만 반투명으로 그린다.)
// 기본 재생바가 늘 위: 마우스가 영상 위에 있으면 미리보기를 부드럽게 숨기고, 일시정지 중에는 슬라이더를 움직인 직후(2.5초)나
//   슬라이더에 포커스가 있을 때만 보인다. 미리보기 요소는 모두 pointer-events: none 이라 클릭은 영상으로 간다.
// videoKey: 감싼 <video> 의 key (다시 만든 뒤 영상이 새로 생기면 다시 잰다)
const LINGER_MS = 2500
const SLIDER_CLASS = 'subtitle-size-range'

const sameBand = (a, b) => a === b || (a && b && a.left === b.left && a.right === b.right && String(a.band) === String(b.band) && String(a.bg) === String(b.bg))

export default function SubtitlePreview({ enabled, videoKey, scale, saved, text, children }) {
  const ref = useRef(null)
  const canvasRef = useRef(null)
  const [size, setSize] = useState(null) // 영상 표시 크기 {w, h, x, y} (감싼 상자 기준)
  const [burned, setBurned] = useState(null) // 지금 프레임의 구워진 띠 {left, right, band, bg} (1920 기준) 또는 null
  const [hovered, setHovered] = useState(false)
  const [paused, setPaused] = useState(true)
  const [recent, setRecent] = useState(false) // 슬라이더를 막 움직였다
  const [sliderFocus, setSliderFocus] = useState(false)
  const active = Boolean(enabled) && Number.isFinite(scale) && Number.isFinite(saved) && scale !== saved

  // 영상 표시 크기
  useEffect(() => {
    const video = enabled && ref.current ? ref.current.querySelector('video') : null
    if (!video) return undefined
    const measure = () => {
      const next = { w: video.clientWidth, h: video.clientHeight, x: video.offsetLeft, y: video.offsetTop }
      setSize((prev) => (prev && prev.w === next.w && prev.h === next.h && prev.x === next.x && prev.y === next.y ? prev : next))
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(video)
    return () => ro.disconnect()
  }, [enabled, videoKey])

  // 재생 중인지, 지금 프레임의 구워진 띠 (미리보기 중에만 읽는다: 재생 중 timeupdate 는 0.25초쯤마다)
  useEffect(() => {
    const video = enabled && ref.current ? ref.current.querySelector('video') : null
    if (!video) return undefined
    const onState = () => setPaused(video.paused)
    const read = () => {
      if (!active || video.readyState < 2 || !video.videoWidth) return
      const w = video.videoWidth
      const k = video.videoHeight / 1080
      const canvas = canvasRef.current || (canvasRef.current = document.createElement('canvas'))
      canvas.width = w
      canvas.height = 2
      try {
        const ctx = canvas.getContext('2d', { willReadFrequently: true })
        ctx.drawImage(video, 0, Math.round(BAND_INNER_Y * k), w, 1, 0, 0, w, 1)
        ctx.drawImage(video, 0, Math.round(BAND_BELOW_Y * k), w, 1, 0, 1, w, 1)
        const d = ctx.getImageData(0, 0, w, 2).data
        const next = burnedBand(d.subarray(0, w * 4), d.subarray(w * 4), w)
        setBurned((prev) => (sameBand(prev, next) ? prev : next))
      } catch {
        setBurned(null) // 프레임을 읽을 수 없다 (다른 출처 영상 등): 덮지 않고 새 띠만
      }
    }
    onState()
    read()
    const events = ['timeupdate', 'seeked', 'loadeddata']
    events.forEach((e) => video.addEventListener(e, read))
    video.addEventListener('play', onState)
    video.addEventListener('pause', onState)
    return () => {
      events.forEach((e) => video.removeEventListener(e, read))
      video.removeEventListener('play', onState)
      video.removeEventListener('pause', onState)
    }
  }, [enabled, videoKey, active])

  // 슬라이더를 움직이면 잠깐 보인다 (일시정지 중에도)
  useEffect(() => {
    if (!active) return undefined
    setRecent(true)
    const t = setTimeout(() => setRecent(false), LINGER_MS)
    return () => clearTimeout(t)
  }, [scale, active])

  // 슬라이더에 포커스가 있는 동안 보인다 (키보드로 고르는 중)
  useEffect(() => {
    if (!enabled) return undefined
    const check = () => setSliderFocus(Boolean(document.activeElement && document.activeElement.classList.contains(SLIDER_CLASS)))
    document.addEventListener('focusin', check)
    document.addEventListener('focusout', check)
    return () => {
      document.removeEventListener('focusin', check)
      document.removeEventListener('focusout', check)
    }
  }, [enabled])

  if (!enabled) return children

  const box = size && videoBox(size.w, size.h)
  const show = active && box
  const visible = show && !hovered && (!paused || recent || sliderFocus)
  const now = show && bandStyle(scale, box)
  const cover = show && burned && coverRect(burned, saved)
  return (
    <div className="subtitle-preview" ref={ref} onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}>
      {children}
      {show && (
        <div className={`subtitle-preview-layer${visible ? '' : ' is-hidden'}`} aria-hidden="true"
          style={{ left: size.x + box.left, top: size.y + box.top, width: box.width, height: box.height }}>
          {cover && (
            <div className="subtitle-preview-cover" style={{
              left: cover.left * box.r, top: cover.top * box.r, width: cover.width * box.r, height: cover.height * box.r, background: cssRgb(burned.bg),
            }} />
          )}
          <div className="subtitle-preview-band-row" style={{ bottom: now.bottom }}>
            <div className="subtitle-preview-band" style={{
              fontSize: now.fontSize, lineHeight: `${now.lineHeight}px`, padding: `${now.padY}px ${now.padX}px`, borderRadius: now.radius,
              ...(burned ? { background: cssRgb(burned.band) } : {}),
            }}>
              {previewText(text, scale) || '자막 미리보기'}
            </div>
          </div>
          <span className="subtitle-preview-tag">미리보기 {sizeLabel(scale)}</span>
        </div>
      )}
    </div>
  )
}
