import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  H, W, ZERO, changedLayouts, dragCorner, draftLayout, layoutBlockedReason, mergeLayouts, moveTo, normalize, nudge, overlaps, resizeTo,
  samePlacement, sliderTo, sliderValue, stillFrame, subtitleBand, subtitleStyleOf, valueOf, visualRect,
} from './sceneLayout.js'

// 흐름 안 상자 (기준점 = 상자 왼쪽 위): 제목 160, 110 에서 1600x120
const TITLE = { rect: { x: 160, y: 110, w: 1600, h: 120 }, origin: { x: 160, y: 110 } }
// 화면 전체 틀 상자 (기준점이 상자 왼쪽 위와 다를 수 있다): 본문 묶음 400, 400 에서 800x300, 기준점 160, 316
const BODY = { rect: { x: 400, y: 400, w: 800, h: 300 }, origin: { x: 160, y: 316 } }

test('visualRect: 흐름 상자는 옮긴 만큼, 틀 상자는 기준점에서 배율', () => {
  assert.deepEqual(visualRect(TITLE, ZERO), TITLE.rect)
  assert.deepEqual(visualRect(TITLE, { dx: 10, dy: -5, s: 0.5 }), { x: 170, y: 105, w: 800, h: 60 })
  assert.deepEqual(visualRect(BODY, { dx: 0, dy: 0, s: 0.5 }), { x: 280, y: 358, w: 400, h: 150 })
})

test('moveTo: 화면 밖으로 못 나간다', () => {
  const left = moveTo(BODY, ZERO, -5000, 0).value
  assert.equal(visualRect(BODY, left).x, 0)
  const down = moveTo(BODY, ZERO, 0, 5000).value
  const r = visualRect(BODY, down)
  assert.equal(r.y + r.h, H)
  const v = { dx: 0, dy: 0, s: 0.5 }
  const right = moveTo(BODY, v, 5000, 0).value
  const rr = visualRect(BODY, right)
  assert.equal(rr.x + rr.w, W)
  assert.equal(right.s, 0.5)
})

test('moveTo: 가운데선과 양쪽 여백에 가까우면 붙고 맞춤선', () => {
  // 가운데: 800 폭 → x 560 이면 가운데. 565 로 끌면 560 에 붙는다
  const c = moveTo(BODY, ZERO, 165, 0)
  assert.equal(visualRect(BODY, c.value).x, 560)
  assert.equal(c.guides.x, W / 2)
  // 왼쪽 여백 160: x 170 으로 끌면 160
  const l = moveTo(BODY, ZERO, -230, 0)
  assert.equal(visualRect(BODY, l.value).x, 160)
  assert.equal(l.guides.x, 160)
  // 오른쪽 여백 1760: 오른쪽 끝 1750 → 1760
  const r = moveTo(BODY, ZERO, 550, 0)
  const rr = visualRect(BODY, r.value)
  assert.equal(rr.x + rr.w, W - 160)
  assert.equal(r.guides.x, W - 160)
  // 세로 가운데 540: 300 높이 → y 390
  const m = moveTo(BODY, ZERO, 0, -5)
  assert.equal(visualRect(BODY, m.value).y, 390)
  assert.equal(m.guides.y, H / 2)
  // 멀면 붙지 않는다
  const far = moveTo(BODY, ZERO, 60, 100)
  assert.deepEqual(far.guides, { x: null, y: null })
  assert.deepEqual(far.value, { dx: 60, dy: 100, s: 1 })
  // snap 끄기
  assert.equal(moveTo(BODY, ZERO, 165, 0, false).guides.x, null)
})

test('nudge: 방향키 10px, Shift 40px, 화면 안에서', () => {
  assert.deepEqual(nudge(BODY, ZERO, 'ArrowLeft'), { dx: -10, dy: 0, s: 1 })
  assert.deepEqual(nudge(BODY, ZERO, 'ArrowDown', true), { dx: 0, dy: 40, s: 1 })
  assert.deepEqual(nudge(TITLE, { dx: 0, dy: -100, s: 1 }, 'ArrowUp'), { dx: 0, dy: -110, s: 1 }) // 맨 위(0)에서 멈춘다
  assert.deepEqual(nudge(TITLE, { dx: 0, dy: -110, s: 1 }, 'ArrowUp'), { dx: 0, dy: -110, s: 1 })
  assert.deepEqual(nudge(BODY, ZERO, 'Enter'), ZERO)
})

test('resizeTo: 반대쪽 모서리가 그대로, 40~160%', () => {
  const se = resizeTo(BODY, ZERO, 0.5, 'nw') // 왼쪽 위 고정
  assert.deepEqual(visualRect(BODY, se), { x: 400, y: 400, w: 400, h: 150 })
  const nw = resizeTo(BODY, ZERO, 0.5, 'se') // 오른쪽 아래 고정
  const r = visualRect(BODY, nw)
  assert.equal(r.x + r.w, 1200)
  assert.equal(r.y + r.h, 700)
  assert.equal(resizeTo(BODY, ZERO, 0.1, 'nw').s, 0.4)
  assert.equal(resizeTo(BODY, ZERO, 9, 'nw').s, 1.6)
  // 화면보다 커지지 않는다: 1600 폭 제목은 1.2배(1920)까지
  assert.equal(resizeTo(TITLE, ZERO, 1.6, 'nw').s, 1.2)
  const big = visualRect(TITLE, resizeTo(TITLE, ZERO, 1.6, 'nw'))
  assert.ok(big.x >= 0 && big.x + big.w <= W)
})

test('dragCorner: 모서리를 끈 만큼 비율을 지키며', () => {
  const v = dragCorner(BODY, ZERO, 'se', -400) // 오른쪽 아래를 왼쪽으로 400: 폭 800 → 400
  assert.equal(v.s, 0.5)
  assert.deepEqual(visualRect(BODY, v), { x: 400, y: 400, w: 400, h: 150 })
  const w = dragCorner(BODY, ZERO, 'nw', -200) // 왼쪽 위를 왼쪽으로 200: 폭 1000, 오른쪽 아래 고정
  assert.equal(w.s, 1.25)
  const r = visualRect(BODY, w)
  assert.equal(r.x + r.w, 1200)
  assert.equal(r.y + r.h, 700)
})

test('sliderTo: 5% 단위, 왼쪽 위 고정', () => {
  const v = sliderTo(BODY, ZERO, 83)
  assert.equal(v.s, 0.85)
  assert.equal(visualRect(BODY, v).x, 400)
  assert.equal(sliderValue(v), 85)
  assert.equal(sliderValue(null), 100)
  assert.equal(sliderTo(BODY, ZERO, 10).s, 0.4)
})

test('overlaps 와 자막 띠', () => {
  const band = subtitleBand(600, { scale: 1 })
  assert.deepEqual(band, { x: (W - 664) / 2, y: 968, w: 664, h: 84 })
  const lifted = subtitleBand(600, { scale: 1.2, lift: 35 })
  assert.deepEqual(subtitleBand(600, undefined), band)
  assert.deepEqual(subtitleStyleOf({ scale: 120, lift: 35 }), { scale: 1.2, lift: 35 })
  assert.equal(subtitleStyleOf({ scale: 100, lift: 0 }), undefined)
  assert.deepEqual(subtitleStyleOf({ scale: 80, lift: 0 }), { scale: 0.8 })
  assert.equal(Math.round(lifted.y * 10) / 10, 1080 - 28 - 35 - 100.8)
  assert.equal(overlaps(band, { x: 0, y: 900, w: 1920, h: 100 }), true)
  assert.equal(overlaps(band, { x: 0, y: 800, w: 1920, h: 100 }), false)
  assert.equal(overlaps(band, null), false)
})

test('normalize: 기본값 상자는 빼고, 다 빠지면 null', () => {
  assert.equal(normalize(null), null)
  assert.equal(normalize({ title: { dx: 0, dy: 0, s: 1 } }), null)
  assert.deepEqual(normalize({ body: { dx: 1.4, dy: -2.6, s: 0.8549 }, title: ZERO }), { body: { dx: 1, dy: -3, s: 0.85 } })
  assert.equal(samePlacement({ title: ZERO }, null), true)
  assert.equal(samePlacement({ body: { dx: 1, dy: 0, s: 1 } }, null), false)
  assert.deepEqual(valueOf({ body: { dx: 5 } }, 'body'), { dx: 5, dy: 0, s: 1 })
})

test('changedLayouts·draftLayout: 서버 값과 다른 것만, 기본 자리로는 null', () => {
  const scenes = [{ n: 1 }, { n: 2, placement: { title: { dx: 10, dy: 0, s: 1 } } }, { n: 3 }]
  const drafts = { 1: { body: { dx: 5, dy: 0, s: 1 } }, 2: null, 3: { title: ZERO } }
  assert.deepEqual(changedLayouts(scenes, drafts), { 1: { body: { dx: 5, dy: 0, s: 1 } }, 2: null })
  assert.deepEqual(draftLayout(scenes[1], {}), { title: { dx: 10, dy: 0, s: 1 } })
  assert.equal(draftLayout(scenes[1], drafts), null)
})

test('mergeLayouts: 대본·자막 목록에 배치를 더한다', () => {
  const queue = [{ n: 3, script: '대본' }, { n: 1, subtitle: { scale: 120, lift: 0 } }]
  assert.deepEqual(mergeLayouts(queue, { 1: { title: { dx: 1, dy: 0, s: 1 } }, 2: null }), [
    { n: 1, subtitle: { scale: 120, lift: 0 }, placement: { title: { dx: 1, dy: 0, s: 1 } } },
    { n: 2, placement: {} },
    { n: 3, script: '대본' },
  ])
})

test('stillFrame: 들어오기 끝, 나가기 전', () => {
  assert.equal(stillFrame(300), 110)
  assert.equal(stillFrame(300, true), 110)
  assert.equal(stillFrame(100), 90) // 마지막 8프레임 페이드 전
  assert.equal(stillFrame(100, true), 80) // 마지막 18프레임 밀려 나가기 전
  assert.equal(stillFrame(5, true), 1)
  assert.equal(stillFrame(1), 0)
})

test('layoutBlockedReason: v4 장면은 준비 중이라 꺼짐 (버튼은 숨기지 않고 이유를 보여 준다)', () => {
  assert.match(layoutBlockedReason({ template: 'explain_lines', placeable: [], placeable_reason: 'v4_pending' }), /준비 중/)
  assert.equal(layoutBlockedReason({ template: 'explain_lines', placeable: ['title', 'body'] }), null)
})

test('layoutBlockedReason: 원본 슬라이드 그림 장면은 꺼짐', () => {
  assert.match(layoutBlockedReason({ template: 'slide_image', placeable: [] }), /원본 슬라이드 그림/)
  assert.equal(layoutBlockedReason({ template: 'cards', placeable: ['title', 'body'] }), null)
  assert.ok(layoutBlockedReason({ template: 'cards' }))
})
