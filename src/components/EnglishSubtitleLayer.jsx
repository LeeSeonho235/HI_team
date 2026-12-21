import { useEffect, useRef } from 'react'
import { videoBox } from '../lib/subtitleSize'
import { COVER_SRC_Y, COVER_Y, EN_BAND, bandBox, cueAt, wrap } from '../lib/englishSubtitle'

// 영어 자막 (대본 수정 화면 자막 칸의 [English]). VideoPlayer 의 overlay 로 영상 바로 위, 재생바 아래에 겹친다.
// 영상에 구운 한국어 자막 자리(아래쪽 띠 영역)를 바로 위 8px 줄을 늘려 덮고, 지금 시각의 영어 줄을 같은 모양의 띠로 그린다 (lib/englishSubtitle).
// 재생 중에는 화면마다 다시 그린다 (requestAnimationFrame). 영상 파일은 바뀌지 않는다: 받는 영상에는 한국어 자막 그대로다.
// cues: [{start, end, text}] (강의 기준 초). 그리기 요소는 pointer-events: none 이라 영상·재생바 조작은 그대로.
const FALLBACK_FONT = 'Pretendard, -apple-system, system-ui, sans-serif'

export default function EnglishSubtitleLayer({ cues }) {
  const canvasRef = useRef(null)
  const cuesRef = useRef(cues)
  cuesRef.current = cues

  useEffect(() => {
    const canvas = canvasRef.current
    const v = canvas && canvas.parentElement ? canvas.parentElement.querySelector('video') : null
    if (!canvas || !v) return undefined
    let raf = 0
    const family = getComputedStyle(document.documentElement).getPropertyValue('--font-family').trim() || FALLBACK_FONT
    const draw = () => {
      raf = requestAnimationFrame(draw)
      const w = v.clientWidth
      const h = v.clientHeight
      const box = videoBox(w, h)
      if (!box || v.readyState < 2 || !v.videoWidth) return
      const dpr = window.devicePixelRatio || 1
      const pw = Math.max(1, Math.round(w * dpr))
      const ph = Math.max(1, Math.round(h * dpr))
      if (canvas.width !== pw || canvas.height !== ph) {
        canvas.width = pw
        canvas.height = ph
      }
      canvas.style.left = `${v.offsetLeft}px`
      canvas.style.top = `${v.offsetTop}px`
      canvas.style.width = `${w}px`
      canvas.style.height = `${h}px`
      const ctx = canvas.getContext('2d')
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)
      ctx.translate(box.left, box.top)
      const r = box.r
      const ky = v.videoHeight / 1080
      // 1) 한국어 자막 자리 덮기: 바로 위 줄을 아래 끝까지 늘린다
      ctx.drawImage(v, 0, COVER_SRC_Y * ky, v.videoWidth, (COVER_Y - COVER_SRC_Y) * ky, 0, COVER_Y * r, box.width, (1080 - COVER_Y) * r)
      // 2) 영어 줄
      const cue = cueAt(cuesRef.current, v.currentTime)
      if (!cue) return
      ctx.font = `700 ${EN_BAND.font * r}px ${family}`
      const measure = (s) => ctx.measureText(s).width / r // 1080 기준 폭
      const lines = wrap(cue.text, measure, EN_BAND.maxWidth)
      const textW = Math.max(...lines.map(measure))
      const b = bandBox(lines.length, textW, r)
      ctx.fillStyle = 'rgba(0, 0, 0, 0.6)'
      ctx.beginPath()
      if (ctx.roundRect) ctx.roundRect(b.x, b.y, b.w, b.h, b.radius)
      else ctx.rect(b.x, b.y, b.w, b.h)
      ctx.fill()
      ctx.fillStyle = '#ffffff'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      lines.forEach((line, i) => ctx.fillText(line, box.width / 2, b.y + (EN_BAND.padY + EN_BAND.line * (i + 0.5)) * r))
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [])

  return <canvas ref={canvasRef} className="english-subtitle-layer" aria-hidden="true" />
}
