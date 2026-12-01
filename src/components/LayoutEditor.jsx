import { Player } from '@remotion/player'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Scene } from '../../renderer/src/Scene'
import { getStage } from '../api'
import { errorText } from '../lib/format'
import {
  BOX_LABEL, W, dragCorner, moveTo, normalize, nudge, overlaps, samePlacement, sliderTo, sliderValue, stillFrame, subtitleBand, subtitleStyleOf,
  valueOf, visualRect,
} from '../lib/sceneLayout'

// [화면 배치] 편집 화면 (대본 수정 화면의 영상 자리 전체 + 아래 편집 막대). 시안: docs/scene_edit/scene_layout_mockup.html
// 장면 그림은 렌더러의 Scene 을 @remotion/player 로 그대로 띄워 실제 영상과 같다. 모든 요소가 다 나온 프레임(stillFrame)에 멈춰 둔다.
// 그 위에 투명한 조작층을 얹어 상자(제목·사진·글상자)를 고르고, 끌어 옮기고, 모서리로 크기를 바꾼다. 자막 띠는 보기만 한다.
// 상자 위치는 렌더러가 그린 감싸개(data-place)를 재서 얻는다 (그래서 템플릿마다 좌표를 따로 적지 않는다).
// [적용]은 서버에 보내지 않고 onApply 로 화면 안 수정본에 넣는다 ([이대로 만들기]가 보낸다). ×는 적용하지 않은 것을 버린다.
const FPS = 30
const HINT = '상자를 눌러 고른 뒤 끌어 옮기고, 모서리를 끌어 크기를 바꿔요. 방향키로 조금씩 옮길 수도 있어요.'
const CORNERS = ['nw', 'ne', 'sw', 'se']
const SILENCE = '/silence.wav' // 템플릿이 모두 <Audio> 를 두어서 넣는 아주 짧은 무음 (멈춘 그림이라 소리는 나지 않는다)
const abs = (src) => (/^https?:\/\//.test(src) ? src : new URL(src, window.location.origin).href) // 렌더러는 http(s) 주소만 그대로 쓴다

let measureCtx = null
// 자막 한 줄의 폭 (렌더러 자막과 같은 굵은 48px Pretendard)
function textWidth(line) {
  if (!line) return 0
  measureCtx = measureCtx || document.createElement('canvas').getContext('2d')
  measureCtx.font = '700 48px Pretendard'
  return measureCtx.measureText(line).width
}

// 렌더러가 그린 감싸개를 재서 "배치 0" 기준 사각형과 기준점으로 되돌린다 (1920x1080 좌표). draft: 지금 그려진 배치
function measure(host, layer, draft, ids) {
  const base = layer.getBoundingClientRect()
  const k = base.width / W
  if (!k) return null
  const toCanvas = (r) => ({ x: (r.left - base.left) / k, y: (r.top - base.top) / k, w: r.width / k, h: r.height / k })
  const out = {}
  for (const el of host.querySelectorAll('[data-place]')) {
    const id = el.dataset.place
    if (!ids.includes(id)) continue
    const v = valueOf(draft, id)
    const fill = el.style.position === 'absolute' && el.style.width === '1920px' // 화면 전체 틀 (여러 요소를 한 덩어리로)
    let vis = null
    if (fill) { // 안쪽 요소들의 합 (화면 전체 크기 화살표 그림 svg 는 뺀다)
      for (const c of el.children) {
        if (c.tagName.toLowerCase() === 'svg') continue
        const r = toCanvas(c.getBoundingClientRect())
        if (!r.w || !r.h) continue
        vis = vis ? { x: Math.min(vis.x, r.x), y: Math.min(vis.y, r.y), w: Math.max(vis.x + vis.w, r.x + r.w) - Math.min(vis.x, r.x), h: Math.max(vis.y + vis.h, r.y + r.h) - Math.min(vis.y, r.y) } : r
      }
    } else {
      vis = toCanvas(el.getBoundingClientRect())
    }
    if (!vis || !vis.w || !vis.h) continue
    if (fill) {
      const [ox, oy] = (el.style.transformOrigin || '0px 0px').split(' ').map((p) => parseFloat(p) || 0)
      const o = { x: ox, y: oy }
      out[id] = { rect: { x: o.x + (vis.x - o.x - v.dx) / v.s, y: o.y + (vis.y - o.y - v.dy) / v.s, w: vis.w / v.s, h: vis.h / v.s }, origin: o }
    } else {
      const r = { x: vis.x - v.dx, y: vis.y - v.dy, w: vis.w / v.s, h: vis.h / v.s }
      out[id] = { rect: r, origin: { x: r.x, y: r.y } }
    }
  }
  return out
}

const sameGeoms = (a, b) => JSON.stringify(a, (_, v) => (typeof v === 'number' ? Math.round(v) : v)) === JSON.stringify(b, (_, v) => (typeof v === 'number' ? Math.round(v) : v))
const fullDraft = (ids, placement) => Object.fromEntries(ids.map((id) => [id, valueOf(placement, id)]))

// scene: GET .../scenes 의 장면 (placeable). initial: 지금 배치 (적용해 둔 것 또는 저장된 것). pick: 처음부터 고를 상자 ('image' 등)
// subtitleSize: 자막 칸에서 고른 크기 {scale %, lift} (자막 띠를 그 모양으로 보여 준다). onApply(배치|null), onClose(버린 게 있는지), onToast(글)
export default function LayoutEditor({ jobId, scene, initial, pick, subtitleSize, onApply, onClose, onToast }) {
  const ids = scene.placeable || []
  const [stage, setStage] = useState(null)
  const [error, setError] = useState('')
  const [opened] = useState(() => normalize(initial)) // 편집 화면을 연 때의 모습 ([원래대로]는 배치와 화면 글 모두 여기로)
  const [draft, setDraft] = useState(() => fullDraft(ids, initial))
  const [sel, setSel] = useState(() => (pick && ids.includes(pick) ? pick : null))
  const [geoms, setGeoms] = useState({})
  const [guides, setGuides] = useState({ x: null, y: null })
  const [k, setK] = useState(0) // 화면 px / 영상 px
  const [lineW, setLineW] = useState(0)
  const hostRef = useRef(null)
  const layerRef = useRef(null)
  const playerRef = useRef(null)
  const drag = useRef(null)

  useEffect(() => {
    let alive = true
    getStage(jobId, scene.n)
      .then((s) => alive && setStage(s))
      .catch((e) => alive && setError(errorText(e.code)))
    return () => { alive = false }
  }, [jobId, scene.n])

  const dur = stage ? Math.max(1, Math.ceil(stage.props.durationInSeconds * FPS)) : 1
  const frame = stage ? stillFrame(dur, String(stage.props.template || '').startsWith('explain_')) : 0
  const line = stage ? stage.subtitle_line : null
  const styleNow = subtitleSize ? subtitleStyleOf(subtitleSize) : stage && stage.props.subtitleStyle
  const styleKey = JSON.stringify(styleNow ?? null)
  const style = useMemo(() => JSON.parse(styleKey) ?? undefined, [styleKey]) // 값이 같으면 같은 객체 (그릴 때마다 장면을 다시 그리지 않게)
  const inputProps = useMemo(() => {
    if (!stage) return null
    const p = { ...stage.props, audioSrc: abs(SILENCE), cues: [], placement: draft }
    if (p.image && p.image.src) p.image = { ...p.image, src: abs(p.image.src) }
    if (line) p.subtitles = [{ start: 0, end: stage.props.durationInSeconds, lines: [line] }]
    if (style) p.subtitleStyle = style
    else delete p.subtitleStyle
    return p
  }, [stage, draft, line, style])

  // 상자 위치 재기: 그림이 바뀔 때마다 (글꼴이 늦게 들어와 글 폭이 바뀌어도 맞게), 화면 크기가 바뀔 때
  const remeasure = useCallback(() => {
    const host = hostRef.current
    const layer = layerRef.current
    if (!host || !layer || drag.current) return // 끄는 동안은 재지 않는다 (상자 기준 사각형은 배치와 상관없이 같다)
    const kk = layer.getBoundingClientRect().width / W
    setK((old) => (Math.abs(old - kk) > 1e-6 ? kk : old))
    const g = measure(host, layer, draft, ids)
    if (g) setGeoms((old) => (sameGeoms(old, g) ? old : g))
    setLineW(textWidth(line))
  }, [draft, ids, line])
  useLayoutEffect(() => { remeasure() })
  useEffect(() => {
    const layer = layerRef.current
    if (!layer) return undefined
    const ro = new ResizeObserver(() => remeasure())
    ro.observe(layer)
    let alive = true
    if (document.fonts) document.fonts.ready.then(() => alive && remeasure())
    const t = setTimeout(remeasure, 400) // 그림(사진)이 늦게 들어오는 경우
    return () => { alive = false; ro.disconnect(); clearTimeout(t) }
  }, [remeasure, stage])
  useEffect(() => { if (playerRef.current) playerRef.current.seekTo(frame) }, [frame, stage])

  const rects = Object.fromEntries(ids.filter((id) => geoms[id]).map((id) => [id, visualRect(geoms[id], draft[id])]))
  const band = line ? subtitleBand(lineW, style) : null
  const hits = ids.filter((id) => rects[id] && overlaps(rects[id], band))
  const changed = !samePlacement(draft, opened)

  function setBox(id, v) {
    setDraft((d) => ({ ...d, [id]: v }))
  }

  function onPointerDown(e) {
    if (e.button !== 0) return
    const layer = layerRef.current
    layer.focus({ preventScroll: true })
    if (e.target.closest('[data-band]')) { onToast('자막은 재생바의 자막 버튼에서 옮기고 키워요'); return }
    const box = e.target.closest('[data-box]')
    if (!box) { setSel(null); return } // 빈 곳: 고른 상자 풀기
    const id = box.dataset.box
    if (!geoms[id]) return
    e.preventDefault()
    setSel(id)
    const corner = e.target.closest('[data-corner]')
    drag.current = { id, corner: corner ? corner.dataset.corner : null, x0: e.clientX, y0: e.clientY, start: draft[id] }
    layer.setPointerCapture(e.pointerId)
  }
  function onPointerMove(e) {
    const d = drag.current
    if (!d || !k) return
    const ddx = (e.clientX - d.x0) / k
    const ddy = (e.clientY - d.y0) / k
    if (d.corner) {
      setBox(d.id, dragCorner(geoms[d.id], d.start, d.corner, ddx))
    } else {
      const m = moveTo(geoms[d.id], d.start, d.start.dx + ddx, d.start.dy + ddy)
      setBox(d.id, m.value)
      setGuides(m.guides)
    }
  }
  function endDrag() {
    drag.current = null
    setGuides({ x: null, y: null })
  }
  function onKeyDown(e) {
    if (e.key === 'Escape') { setSel(null); return }
    if (!sel || !geoms[sel] || !e.key.startsWith('Arrow')) return
    e.preventDefault()
    setBox(sel, nudge(geoms[sel], draft[sel], e.key, e.shiftKey))
  }

  const px = (r) => ({ left: r.x * k, top: r.y * k, width: r.w * k, height: r.h * k })
  const selValue = sel ? sliderValue(draft[sel]) : 100

  return (
    <div className="layout-edit" id="layout-edit">
      <div className="layout-edit-screen" ref={hostRef}>
        {inputProps && (
          <Player
            ref={playerRef} component={Scene} inputProps={inputProps} durationInFrames={dur} fps={FPS} compositionWidth={1920} compositionHeight={1080}
            style={{ width: '100%', height: '100%' }} initialFrame={frame} controls={false} clickToPlay={false} doubleClickToFullscreen={false}
            spaceKeyToPlayOrPause={false} moveToBeginningWhenEnded={false} acknowledgeRemotionLicense
          />
        )}
        {!stage && <p className="layout-edit-status">{error || '장면을 불러오는 중이에요…'}</p>}
        <div
          ref={layerRef} className="layout-edit-layer" tabIndex={0} role="application" aria-label={`장면 ${scene.n} 화면 배치. 상자를 눌러 고르고 방향키로 옮겨요`}
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endDrag} onPointerCancel={endDrag} onKeyDown={onKeyDown}
        >
          {band && (
            <div data-band className={`layout-edit-band${hits.length ? ' is-hit' : ''}`} style={px(band)} title="자막은 재생바의 자막 버튼에서 바꿔요" />
          )}
          {ids.filter((id) => rects[id]).map((id) => (
            <div key={id} data-box={id} className={`layout-edit-box${sel === id ? ' is-sel' : ''}${rects[id].y * k < 32 ? ' is-label-in' : ''}`} style={px(rects[id])}>
              <span className="layout-edit-label">{BOX_LABEL[id]}</span>
              {sel === id && CORNERS.map((c) => <i key={c} data-corner={c} className={`layout-edit-handle is-${c}`} />)}
            </div>
          ))}
          {guides.x !== null && <div className="layout-edit-guide is-v" style={{ left: guides.x * k }} />}
          {guides.y !== null && <div className="layout-edit-guide is-h" style={{ top: guides.y * k }} />}
        </div>
      </div>

      <div className="layout-edit-bar">
        <div className="layout-edit-row">
          <span className="layout-edit-title">화면 배치 · 장면 {scene.n}</span>
          <span className="layout-edit-hint">{HINT}</span>
          <span className="layout-edit-spacer" />
          <button type="button" className="layout-edit-x" aria-label="닫기 (적용하지 않은 것은 버려요)" title="닫기" onClick={() => onClose(changed)}>×</button>
        </div>
        <div className="layout-edit-row">
          <label className="layout-edit-size">
            크기
            <input
              type="range" min={40} max={160} step={5} value={selValue} disabled={!sel || !geoms[sel]}
              onChange={(e) => sel && geoms[sel] && setBox(sel, sliderTo(geoms[sel], draft[sel], Number(e.target.value)))}
            />
            <output>{sel ? `${selValue}%` : '–'}</output>
          </label>
          <span className="layout-edit-spacer" />
          <span className="layout-edit-btns">
            <button type="button" className="layout-edit-btn" onClick={() => setDraft(fullDraft(ids, opened))}>원래대로</button>
            <button type="button" className="layout-edit-btn is-primary" disabled={!stage} onClick={() => onApply(normalize(draft))}>적용</button>
          </span>
        </div>
        {hits.length > 0 && (
          <p className="layout-edit-warn" role="status">
            자막과 겹쳐요 ({hits.map((id) => BOX_LABEL[id]).join(', ')}). 글이 가려질 수 있으니 상자를 조금 위로 올려 주세요. 적용은 할 수 있어요.
          </p>
        )}
      </div>
    </div>
  )
}
