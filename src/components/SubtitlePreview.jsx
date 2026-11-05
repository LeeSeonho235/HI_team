import { useEffect, useRef, useState } from 'react'
import { bandStyle, previewText, sizeLabel, videoBox } from '../lib/subtitleSize'
import './SubtitleSize.css'

// 대본 수정 화면 영상 위의 자막 크기 미리보기. <video> 는 children 그대로 두고 감싸기만 한다.
// enabled 가 아니면(자막을 화면에 넣지 않은 영상) 감싸지도 않아 화면이 지금과 같다. 영상에 따라 정해지므로 씬을 옮겨도 바뀌지 않는다.
// 고르는 중인 크기(scale)가 저장된 크기(saved)와 다를 때만 그린다: 영상에 이미 그려진 띠 자리를 어둡게 가리고, 새 크기의 띠를 지금 문장으로 그린다
// (첫 자막 근사치: 서버처럼 한 줄 글자 수를 floor(34 / 배율)로 자른다). 클릭은 영상으로 그대로 간다 (pointer-events: none).
// videoKey: 감싼 <video> 의 key (다시 만든 뒤 영상이 새로 생기면 크기를 다시 잰다)
export default function SubtitlePreview({ enabled, videoKey, scale, saved, text, children }) {
  const ref = useRef(null)
  const [size, setSize] = useState(null) // 영상 표시 크기 {w, h, x, y} (감싼 상자 기준)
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
  if (!enabled) return children

  const box = size && videoBox(size.w, size.h)
  const show = box && Number.isFinite(scale) && Number.isFinite(saved) && scale !== saved
  const now = show && bandStyle(scale, box)
  const old = show && bandStyle(saved, box)
  return (
    <div className="subtitle-preview" ref={ref}>
      {children}
      {show && (
        <div className="subtitle-preview-layer" aria-hidden="true"
          style={{ left: size.x + box.left, top: size.y + box.top, width: box.width, height: box.height }}>
          <div className="subtitle-preview-mask" style={{ top: Math.max(0, Math.min(old.top, now.top) - 6 * box.r) }} />
          <div className="subtitle-preview-band-row" style={{ bottom: now.bottom }}>
            <div className="subtitle-preview-band" style={{
              fontSize: now.fontSize, lineHeight: `${now.lineHeight}px`, padding: `${now.padY}px ${now.padX}px`, borderRadius: now.radius,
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
