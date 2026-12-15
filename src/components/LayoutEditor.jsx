import { Player } from '@remotion/player'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Scene } from '../../renderer/src/Scene'
import { getStage } from '../api'
import { errorText } from '../lib/format'
import { applyScreen, changedScreen, checkScreen, screenMessage, screenOf, slotText, withSlot } from '../lib/screenText'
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
const HINT = '상자를 끌어 옮기고 모서리로 크기를 바꿔요. 글은 두 번 눌러 고쳐요.'
const slotBox = (key) => (key === 'title' ? 'title' : 'body') // 글 칸이 속한 상자 (사진 상자에는 글이 없다)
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

// 칸 안에서 글이 실제로 그려진 세로 자리 (화면 px): 줄 수 × 줄 높이를, 그려진 글의 가운데에 맞춘다.
// 표 칸처럼 칸이 행 높이 전체이고 글은 세로 가운데에 있으면, 칸 크기 그대로 입력칸을 만들 때 글이 위로 어긋나고 이웃 칸과 겹친다.
// 글이 없으면(빈 칸) null: 칸 크기 그대로
function textBand(el, lineH) {
  const range = document.createRange()
  range.selectNodeContents(el)
  const rects = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0)
  if (!rects.length || !(lineH > 0)) return null
  const top = Math.min(...rects.map((r) => r.top))
  const bottom = Math.max(...rects.map((r) => r.bottom))
  const lines = Math.max(1, Math.round((bottom - top) / lineH))
  const height = lines * lineH
  return { top: (top + bottom) / 2 - height / 2, height }
}

// 렌더러가 그린 글 칸(data-slot)을 잰다: 화면 위 사각형(영상 px, 배치가 적용된 모습)과 글자 모양 (영상 px)
function measureSlots(host, layer) {
  const base = layer.getBoundingClientRect()
  const k = base.width / W
  if (!k) return {}
  const out = {}
  for (const el of host.querySelectorAll('[data-slot]')) {
    const cs = getComputedStyle(el)
    const r = el.getBoundingClientRect()
    // 글이 줄을 나누는 폭: 렌더러가 폭을 정해 둔 칸(인라인 style width)은 그 칸의 글 영역, 아니면(글 길이만큼 줄어든 칸, 글머리 뒤 span)
    // 부모의 글 영역 오른쪽 끝까지 (입력칸이 실제 영상과 같은 곳에서 줄을 나누게)
    const sc = r.width / (el.offsetWidth || r.width || 1) // 상자 배율·플레이어 축소 (화면 px / CSS px)
    const pl = (parseFloat(cs.paddingLeft) || 0) * sc
    const pr = (parseFloat(cs.paddingRight) || 0) * sc
    const left = r.left + pl
    let right = r.right - pr
    if (!el.style.width && el.parentElement) {
      const pcs = getComputedStyle(el.parentElement)
      const prr = el.parentElement.getBoundingClientRect()
      right = Math.max(right, prr.right - (parseFloat(pcs.paddingRight) || 0) * sc)
    }
    const lh = parseFloat(cs.lineHeight)
    const lineH = Number.isFinite(lh) ? lh : (parseFloat(cs.fontSize) || 40) * 1.3
    const v = textBand(el, lineH * sc) || { top: r.top, height: r.height } // 칸이 글보다 크면(표 칸·세로 가운데 정렬) 글이 그려진 줄에만
    out[el.dataset.slot] = {
      x: (left - base.left) / k, y: (v.top - base.top) / k, w: (right - left) / k, h: v.height / k,
      font: parseFloat(cs.fontSize) || 40, lineH,
      weight: cs.fontWeight, align: cs.textAlign === 'center' ? 'center' : 'left',
    }
  }
  return out
}

const sameGeoms = (a, b) => JSON.stringify(a, (_, v) => (typeof v === 'number' ? Math.round(v) : v)) === JSON.stringify(b, (_, v) => (typeof v === 'number' ? Math.round(v) : v))
const fullDraft = (ids, placement) => Object.fromEntries(ids.map((id) => [id, valueOf(placement, id)]))

// scene: GET .../scenes 의 장면 (placeable). initial: 지금 배치 (적용해 둔 것 또는 저장된 것). pick: 처음부터 고를 상자 ('image' 등)
// initialText: 적용해 두고 아직 만들지 않은 화면 글 (바뀐 칸만, 없으면 null)
// subtitleSize: 자막 칸에서 고른 크기 {scale %, lift} (자막 띠를 그 모양으로 보여 준다). onApply(배치|null, 화면 글|null), onClose(버린 게 있는지), onToast(글)
export default function LayoutEditor({ jobId, scene, initial, initialText = null, pick, subtitleSize, onApply, onClose, onToast }) {
  const ids = scene.placeable || []
  const [stage, setStage] = useState(null)
  const [error, setError] = useState('')
  const [opened] = useState(() => normalize(initial)) // 편집 화면을 연 때의 모습 ([원래대로]는 배치와 화면 글 모두 여기로)
  const [fromDraft] = useState(() => !samePlacement(initial, scene.placement) || Boolean(initialText)) // 연 때가 이미 [적용]해 둔 모습이다 (지금 영상과 다르다)
  const [draft, setDraft] = useState(() => fullDraft(ids, initial))
  const [sel, setSel] = useState(() => (pick && ids.includes(pick) ? pick : null))
  const [geoms, setGeoms] = useState({})
  const [guides, setGuides] = useState({ x: null, y: null })
  const [k, setK] = useState(0) // 화면 px / 영상 px
  const [lineW, setLineW] = useState(0)
  // 화면 글: base = 서버에 저장된 것(마지막 렌더 props), screen = 지금 고치는 것, openedText = 편집 화면을 연 때 ([원래대로]는 여기로)
  const [screen, setScreen] = useState(null)
  const [openedText, setOpenedText] = useState(null)
  const [textBox, setTextBox] = useState(null) // 글을 고치는 상자 ('title' | 'body')
  const [slots, setSlots] = useState({})
  const fieldRefs = useRef({})
  const hostRef = useRef(null)
  const layerRef = useRef(null)
  const playerRef = useRef(null)
  const drag = useRef(null)

  useEffect(() => {
    let alive = true
    getStage(jobId, scene.n)
      .then((s) => {
        if (!alive) return
        const start = { ...screenOf(s.props), ...initialText }
        setStage(s)
        setScreen(start)
        setOpenedText(start)
      })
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
    const p = { ...applyScreen(stage.props, screen), audioSrc: abs(SILENCE), cues: [], placement: draft } // 고치는 글을 바로 그린다 (줄바꿈도 실제와 같다)
    if (p.image && p.image.src) p.image = { ...p.image, src: abs(p.image.src) }
    if (line) p.subtitles = [{ start: 0, end: stage.props.durationInSeconds, lines: [line] }]
    if (style) p.subtitleStyle = style
    else delete p.subtitleStyle
    return p
  }, [stage, draft, line, style, screen])

  // 상자 위치 재기: 그림이 바뀔 때마다 (글꼴이 늦게 들어와 글 폭이 바뀌어도 맞게), 화면 크기가 바뀔 때
  const remeasure = useCallback(() => {
    const host = hostRef.current
    const layer = layerRef.current
    if (!host || !layer || drag.current) return // 끄는 동안은 재지 않는다 (상자 기준 사각형은 배치와 상관없이 같다)
    const kk = layer.getBoundingClientRect().width / W
    setK((old) => (Math.abs(old - kk) > 1e-6 ? kk : old))
    const g = measure(host, layer, draft, ids)
    if (g) setGeoms((old) => (sameGeoms(old, g) ? old : g))
    const sl = measureSlots(host, layer)
    setSlots((old) => (sameGeoms(old, sl) ? old : sl))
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
  const base = stage ? screenOf(stage.props) : null
  const template = stage ? String(stage.props.template || 'title_bullets') : ''
  const check = stage && screen ? checkScreen(template, screen, stage.text_rules || {}) : { ok: true, bad: [] }
  const badKeys = new Set(check.bad.map((b) => b.key))
  const slotKeys = Object.keys(slots).filter((key) => ids.includes(slotBox(key))) // 렌더러가 그린 순서 (Enter 로 다음 칸)
  const boxSlots = (id) => slotKeys.filter((key) => slotBox(key) === id)
  const textChanged = Boolean(screen && openedText && JSON.stringify(screen) !== JSON.stringify(openedText))
  const changed = !samePlacement(draft, opened) || textChanged

  // 글 고치기 시작: 그 상자의 글 칸마다 겹친 입력칸 (처음 칸에 커서)
  function startText(id) {
    if (!boxSlots(id).length) return
    setSel(id)
    setTextBox(id)
  }
  function endText() {
    setTextBox(null)
    if (layerRef.current) layerRef.current.focus({ preventScroll: true })
  }
  useEffect(() => { // 입력칸이 생기면 첫 칸 끝에 커서
    if (!textBox) return
    const first = fieldRefs.current[boxSlots(textBox)[0]]
    if (!first) return
    first.focus({ preventScroll: true })
    const range = document.createRange()
    range.selectNodeContents(first)
    range.collapse(false)
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
  }, [textBox]) // eslint-disable-line react-hooks/exhaustive-deps -- 시작할 때만
  function onFieldInput(key, el) {
    setScreen((now) => withSlot(now, key, el.textContent))
  }
  function onFieldKey(e, key) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); endText(); return }
    if (e.key === 'Enter' && e.shiftKey) { // 줄바꿈은 넣지 않는다: 고치기는 그대로 두고 안내만 (줄은 칸 폭에 맞춰 나뉜다)
      e.preventDefault()
      e.stopPropagation()
      onToast('줄은 칸 너비에 맞춰 자동으로 나뉘어요')
      return
    }
    if (e.key === 'Enter') { // 줄바꿈 대신 다음 칸, 마지막 칸이면 끝
      e.preventDefault()
      e.stopPropagation()
      const list = boxSlots(textBox)
      const next = fieldRefs.current[list[list.indexOf(key) + 1]]
      if (next) next.focus()
      else endText()
    }
  }
  function onFieldPaste(e) { // 붙여넣기는 글자만, 줄바꿈은 빈칸으로
    e.preventDefault()
    const text = (e.clipboardData.getData('text/plain') || '').replace(/\s+/g, ' ')
    document.execCommand('insertText', false, text)
  }

  function setBox(id, v) {
    setDraft((d) => ({ ...d, [id]: v }))
  }

  function onPointerDown(e) {
    if (e.button !== 0) return
    if (e.target.closest('.layout-edit-tx') || e.target.closest('.layout-edit-float')) return // 글 고치는 중의 입력칸·도구 막대
    const layer = layerRef.current
    if (textBox) endText() // 다른 곳을 누르면 글 고치기 끝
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
  // 상자를 두 번 누르면 바로 글 고치기. 상자를 누르면 끌기 때문에 조작층이 포인터를 붙잡아(setPointerCapture) 두 번 누르기 신호가
  // 상자가 아니라 조작층으로 온다: 누른 자리에 있는 상자를 찾아서 연다 (입력칸 안에서 두 번 누르면 낱말 고르기 그대로)
  function onDoubleClick(e) {
    if (e.target.closest && e.target.closest('.layout-edit-tx')) return
    const at = document.elementFromPoint(e.clientX, e.clientY)
    const box = at && at.closest('[data-box]')
    if (box && !textBox) startText(box.dataset.box)
  }
  function onKeyDown(e) {
    if (e.target.closest && e.target.closest('.layout-edit-tx')) return
    if (e.key === 'Escape') { setSel(null); return }
    if (!sel || !geoms[sel] || !e.key.startsWith('Arrow')) return
    e.preventDefault()
    setBox(sel, nudge(geoms[sel], draft[sel], e.key, e.shiftKey))
  }

  const px = (r) => ({ left: r.x * k, top: r.y * k, width: r.w * k, height: r.h * k })
  const selValue = sel ? sliderValue(draft[sel]) : 100
  // 고른 상자 위 가운데 도구 막대 (연필): 글이 있는 상자만. 위에 자리가 없으면 상자 아래로
  const floatAt = sel && rects[sel] && boxSlots(sel).length ? (() => {
    const r = rects[sel]
    const top = r.y * k - 48
    return { left: (r.x + r.w / 2) * k, top: top < 6 ? (r.y + r.h) * k + 14 : top }
  })() : null
  const fieldStyle = (sl, id) => {
    const s = (draft[id] && draft[id].s) || 1
    return {
      left: sl.x * k, top: sl.y * k, width: Math.max(sl.w, 40) * k, minHeight: Math.max(sl.h, sl.lineH * s) * k,
      fontSize: sl.font * s * k, lineHeight: `${sl.lineH * s * k}px`, fontWeight: sl.weight, textAlign: sl.align,
    }
  }
  // 글 칸이 하나면(제목 등) Enter 가 바로 끝, 여러 칸이면 다음 칸 (마지막 칸에서는 끝)
  const hint = !textBox ? HINT : boxSlots(textBox).length > 1
    ? `${BOX_LABEL[textBox]}의 글을 고치는 중이에요. Enter는 다음 칸(마지막 칸에서는 끝), Esc나 빈 곳을 눌러도 끝나요. 줄은 칸 너비에 맞춰 자동으로 나뉘어요.`
    : `${BOX_LABEL[textBox]}의 글을 고치는 중이에요. 다 고쳤으면 Enter나 Esc, 빈 곳을 눌러요. 줄은 칸 너비에 맞춰 자동으로 나뉘어요.`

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
          onDoubleClick={onDoubleClick}
        >
          {band && (
            <div data-band className={`layout-edit-band${hits.length ? ' is-hit' : ''}`} style={px(band)} title="자막은 재생바의 자막 버튼에서 바꿔요" />
          )}
          {ids.filter((id) => rects[id]).map((id) => (
            <div
              key={id} data-box={id} className={`layout-edit-box${sel === id ? ' is-sel' : ''}${textBox === id ? ' is-text' : ''}${rects[id].y * k < 32 ? ' is-label-in' : ''}`}
              style={px(rects[id])}
            >
              <span className="layout-edit-label">{BOX_LABEL[id]}</span>
              {sel === id && textBox !== id && CORNERS.map((c) => <i key={c} data-corner={c} className={`layout-edit-handle is-${c}`} />)}
            </div>
          ))}
          {/* 칸에 들어가지 않는 글: 빨간 테두리 (글 고치는 중이 아니어도) */}
          {slotKeys.filter((key) => badKeys.has(key) && slotBox(key) !== textBox).map((key) => (
            <div key={`bad-${key}`} className="layout-edit-bad" style={px(slots[key])} />
          ))}
          {textBox && boxSlots(textBox).map((key) => (
            <div
              key={`${textBox}-${key}`} ref={(el) => {
                if (el && fieldRefs.current[key] !== el) { el.textContent = slotText(screen, key); fieldRefs.current[key] = el }
              }}
              className={`layout-edit-tx${badKeys.has(key) ? ' is-over' : ''}`} style={fieldStyle(slots[key], textBox)}
              contentEditable suppressContentEditableWarning spellCheck={false} role="textbox" aria-label={`${BOX_LABEL[textBox]} 글`}
              onInput={(e) => onFieldInput(key, e.currentTarget)} onKeyDown={(e) => onFieldKey(e, key)} onPaste={onFieldPaste}
            />
          ))}
          {floatAt && (
            <div className="layout-edit-float" style={floatAt}>
              <button
                type="button" className={`layout-edit-fbtn${textBox ? ' is-on' : ''}`} aria-label={textBox ? '텍스트 수정 끝' : '텍스트 수정'} title={textBox ? '텍스트 수정 끝' : '텍스트 수정'}
                onClick={() => (textBox ? endText() : startText(sel))}
              >
                {textBox ? (
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
                ) : (
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z" /><path d="M14.5 5.5l3 3" /></svg>
                )}
              </button>
            </div>
          )}
          {guides.x !== null && <div className="layout-edit-guide is-v" style={{ left: guides.x * k }} />}
          {guides.y !== null && <div className="layout-edit-guide is-h" style={{ top: guides.y * k }} />}
        </div>
      </div>

      <div className="layout-edit-bar">
        <div className="layout-edit-row">
          <span className="layout-edit-title">화면 배치 · 장면 {scene.n}</span>
          <span className="layout-edit-hint">{hint}</span>
          <span className="layout-edit-spacer" />
          <button type="button" className="layout-edit-x" aria-label="닫기 (적용하지 않은 것은 버려요)" title="닫기" onClick={() => onClose(changed)}>×</button>
        </div>
        <div className="layout-edit-row">
          <label className="layout-edit-size">
            크기
            <input
              type="range" min={40} max={160} step={5} value={selValue} disabled={!sel || !geoms[sel] || Boolean(textBox)}
              onChange={(e) => sel && geoms[sel] && setBox(sel, sliderTo(geoms[sel], draft[sel], Number(e.target.value)))}
            />
            <output>{sel ? `${selValue}%` : '–'}</output>
          </label>
          <span className="layout-edit-spacer" />
          <span className="layout-edit-btns">
            {/* [원래대로]: 배치와 화면 글 모두 이번에 편집 화면을 연 때의 모습으로 (전에 [적용]해 둔 것이 있으면 그 모습) */}
            <button type="button" className="layout-edit-btn" title="이번에 화면 배치를 연 때의 모습으로 되돌려요 (전에 적용해 둔 것 포함)"
              onClick={() => { endText(); setDraft(fullDraft(ids, opened)); setScreen(openedText) }}>원래대로</button>
            {/* [지금 영상대로]: 적용해 두고 아직 만들지 않은 것까지 버리고, 마지막으로 만든 영상의 배치·화면 글로. 연 때와 영상이 다를 때만 */}
            {fromDraft && (
              <button type="button" className="layout-edit-btn" title="적용해 두고 아직 만들지 않은 것을 버리고, 지금 영상의 모습으로 되돌려요"
                onClick={() => { endText(); setDraft(fullDraft(ids, normalize(scene.placement))); if (base) setScreen(base) }}>지금 영상대로</button>
            )}
            <button
              type="button" className="layout-edit-btn is-primary" disabled={!stage || !check.ok}
              onClick={() => { endText(); onApply(normalize(draft), base && screen ? changedScreen(base, screen) : null) }}
            >
              적용
            </button>
          </span>
        </div>
        {!check.ok && <p className="layout-edit-err" role="alert">{screenMessage(check)}</p>}
        {hits.length > 0 && (
          <p className="layout-edit-warn" role="status">
            자막과 겹쳐요 ({hits.map((id) => BOX_LABEL[id]).join(', ')}). 글이 가려질 수 있으니 상자를 조금 위로 올려 주세요. 적용은 할 수 있어요.
          </p>
        )}
      </div>
    </div>
  )
}
