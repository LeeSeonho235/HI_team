import { useEffect, useRef, useState } from 'react'
import { autoScrollSpeed } from '../lib/autoScroll'
import { dropSlot, slotToIndex } from '../lib/outlineEdit'

// 목차 확인 화면에서 섹션 카드를 마우스로 끌어 순서 바꾸기 (연필을 누르기 전 보기 화면).
// 카드 어디를 잡아도 되고, 5px 넘게 움직여야 끌기가 시작된다 (그냥 누르기·글 고르기와 구별). 버튼·링크 위에서는 시작하지 않는다.
// 마우스만: 터치로 카드를 잡으면 화면 스크롤이 막히므로 터치는 그대로 스크롤 (순서는 연필 화면의 위·아래 버튼으로 바꾼다).
// 끄는 동안 화면 위·아래 가장자리 근처면 자동 스크롤, Esc 로 취소. 놓으면 onMove(from, to) (같은 자리면 부르지 않는다).
// 카드에는 data-outline-card 를 붙인다 (놓일 자리를 셀 때 카드 위치를 읽는다).
const START_PX = 5

const slotAt = (y) => {
  const cards = [...document.querySelectorAll('[data-outline-card]')]
  return dropSlot(cards.map((c) => { const r = c.getBoundingClientRect(); return r.top + r.height / 2 }), y)
}

export default function useSectionDrag({ enabled, onMove }) {
  const [drag, setDrag] = useState(null) // { from, slot } — 끄는 중일 때만
  const dragRef = useRef(null)
  const pending = useRef(null) // 눌렀지만 아직 5px 안 움직임: { from, x, y }
  const [pressed, setPressed] = useState(null) // 마우스로 누르고 있는 카드 번호 (누른 순간부터 놓을 때까지 테두리를 뺀다)
  const pointerY = useRef(0)

  const set = (next) => { dragRef.current = next; setDrag(next) }
  const stop = () => {
    pending.current = null
    setPressed(null)
    set(null)
    document.body.style.userSelect = ''
  }

  function onPointerDown(e, from) {
    if (!enabled || e.pointerType !== 'mouse' || e.button !== 0) return
    if (e.target.closest('button, a, input, textarea, select')) return
    pending.current = { from, x: e.clientX, y: e.clientY }
    setPressed(from)
  }
  function onPointerMove(e) {
    pointerY.current = e.clientY
    const p = pending.current
    if (p) {
      if (!(e.buttons & 1)) { pending.current = null; setPressed(null); return } // 카드 밖에서 버튼을 뗐다
      if (Math.hypot(e.clientX - p.x, e.clientY - p.y) < START_PX) return
      pending.current = null
      e.currentTarget.setPointerCapture?.(e.pointerId)
      window.getSelection?.().removeAllRanges()
      document.body.style.userSelect = 'none'
      set({ from: p.from, slot: p.from })
    }
    const cur = dragRef.current
    if (!cur) return
    const slot = slotAt(e.clientY)
    if (slot !== cur.slot) set({ ...cur, slot })
  }
  function onPointerUp(e) {
    const cur = dragRef.current
    stop()
    if (!cur) return
    const to = slotToIndex(cur.from, slotAt(e.clientY))
    if (to !== cur.from) onMove(cur.from, to)
  }

  const active = drag !== null
  useEffect(() => {
    if (!active) return undefined
    const esc = (e) => { if (e.key === 'Escape') stop() }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [active]) // eslint-disable-line react-hooks/exhaustive-deps
  // 화면을 벗어나거나 바뀌어 끌기가 끝나지 않은 채 사라질 때 글 고르기 막은 것을 풀어 둔다
  useEffect(() => () => { document.body.style.userSelect = '' }, [])

  // 끄는 동안 포인터가 스크롤 영역 위·아래 가장자리(60px) 근처면 그쪽으로 자동 스크롤. 스크롤한 만큼 놓일 자리를 다시 센다.
  useEffect(() => {
    if (!active) return undefined
    const holder = document.querySelector('[data-outline-card]')
    let box = holder?.parentElement
    while (box && box !== document.body) {
      const oy = getComputedStyle(box).overflowY
      if ((oy === 'auto' || oy === 'scroll') && box.scrollHeight > box.clientHeight) break
      box = box.parentElement
    }
    const inner = box && box !== document.body ? box : null
    let raf = 0
    const tick = () => {
      const r = inner?.getBoundingClientRect()
      const top = Math.max(0, r ? r.top : 0)
      const bottom = Math.min(window.innerHeight, r ? r.bottom : window.innerHeight)
      const speed = autoScrollSpeed(pointerY.current, top, bottom)
      if (speed !== 0) {
        if (inner) inner.scrollTop += speed
        else window.scrollBy(0, speed)
        const cur = dragRef.current
        if (cur) {
          const slot = slotAt(pointerY.current)
          if (slot !== cur.slot) set({ ...cur, slot })
        }
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [active]) // eslint-disable-line react-hooks/exhaustive-deps

  // 카드에 붙일 것: 이벤트 + 클래스 (끌 수 있음 / 끄는 중 / 놓일 자리 위·아래 선. 제자리면 선 없음)
  const cardProps = (si) => {
    let cls = enabled ? ' is-draggable' : ''
    if (pressed === si) cls += ' is-pressed'
    if (drag) {
      if (drag.from === si) cls += ' is-dragging'
      // 아래로 옮길 때는 지나간 카드의 아래쪽에, 위로 옮길 때는 들어갈 자리 카드의 위쪽에 선
      if (slotToIndex(drag.from, drag.slot) !== drag.from) {
        if (drag.slot > drag.from) { if (si === drag.slot - 1) cls += ' is-drop-after' }
        else if (si === drag.slot) cls += ' is-drop-before'
      }
    }
    return {
      'data-outline-card': true,
      className: cls,
      onPointerDown: (e) => onPointerDown(e, si),
      onPointerMove,
      onPointerUp,
      onPointerCancel: stop,
    }
  }

  return { dragging: active, cardProps }
}
