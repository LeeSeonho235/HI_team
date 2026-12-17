// 실행: node --test src/lib/playerPreview.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  HOLD_CLICK_MS, HOLD_MS, barVisible, PREVIEW_SIZE, PREVIEW_SIZE_NARROW, chapterSegments, holdRate, makeHold, previewLeft, previewSize, segmentAt, segmentFill, segmentStyle, spriteStyle, previewPending,
} from './playerPreview.js'

const CH = [{ title: '도입', start: 0 }, { title: '본론', start: 30 }, { title: '정리', start: 90 }]

test('chapterSegments: 장면 길이에 맞춰 칸을 나눈다', () => {
  const s = chapterSegments(CH, 120)
  assert.deepEqual(s.map((x) => [x.title, x.start, x.end]), [['도입', 0, 30], ['본론', 30, 90], ['정리', 90, 120]])
  assert.deepEqual(s.map((x) => x.width), [25, 50, 25])
  assert.deepEqual(s.map((x) => x.left), [0, 25, 75])
})

test('chapterSegments: 길이를 모르거나 장면이 하나면 칸 하나 (예전 진행바)', () => {
  assert.equal(chapterSegments(CH, 0).length, 1)
  assert.equal(chapterSegments(CH, NaN).length, 1)
  assert.deepEqual(chapterSegments([{ title: '하나', start: 0 }], 60), [{ index: 0, title: '하나', start: 0, end: 60, left: 0, width: 100 }])
  assert.equal(chapterSegments(undefined, 60).length, 1)
})

test('chapterSegments: 이상한 시작(영상 밖·거꾸로·같은 시각)은 버리고, 첫 장면이 0초가 아니면 앞을 채운다', () => {
  const s = chapterSegments([{ title: 'a', start: 10 }, { title: 'b', start: 10 }, { title: 'c', start: 5 }, { title: 'd', start: 40 }, { title: 'e', start: 99 }, null], 50)
  assert.deepEqual(s.map((x) => [x.title, x.start, x.end]), [['', 0, 10], ['a', 10, 40], ['d', 40, 50]])
})

test('segmentAt · segmentFill: 지금 시각의 칸과 칸마다 찬 정도', () => {
  const s = chapterSegments(CH, 120)
  assert.equal(segmentAt(s, 0), 0)
  assert.equal(segmentAt(s, 29.9), 0)
  assert.equal(segmentAt(s, 30), 1)
  assert.equal(segmentAt(s, 120), 2)
  assert.deepEqual(s.map((x) => segmentFill(x, 60)), [100, 50, 0])
  assert.equal(segmentFill(s[0], NaN), 0)
})

test('segmentStyle: 칸 사이 3px 틈 (양 끝 칸의 바깥쪽은 덜지 않는다), 짧아도 2px', () => {
  const s = chapterSegments(CH, 120)
  assert.deepEqual(segmentStyle(s[0], 3), { left: 'calc(0% + 0px)', width: 'max(2px, calc(25% - 1.5px))' })
  assert.deepEqual(segmentStyle(s[1], 3), { left: 'calc(25% + 1.5px)', width: 'max(2px, calc(50% - 3px))' })
  assert.deepEqual(segmentStyle(s[2], 3), { left: 'calc(75% + 1.5px)', width: 'max(2px, calc(25% - 1.5px))' })
  assert.deepEqual(segmentStyle(chapterSegments([], 60)[0], 1), { left: '0%', width: '100%' })
})

test('previewLeft: 커서 가운데, 플레이어 양 끝에서 멈춘다', () => {
  // 진행바가 플레이어 왼쪽에서 20px 안쪽, 플레이어 폭 640 → 진행바 기준 -20 ~ 620
  assert.equal(previewLeft(300, 192, -20, 620), 204) // 가운데
  assert.equal(previewLeft(5, 192, -20, 620), -20) // 왼쪽 끝에서 멈춤
  assert.equal(previewLeft(600, 192, -20, 620), 428) // 오른쪽 끝에서 멈춤 (428 + 192 = 620)
  assert.equal(previewLeft(50, 192, -20, 150), -20) // 플레이어가 상자보다 좁으면 왼쪽에 붙인다
})

test('previewSize: 좁은 플레이어는 144×81', () => {
  assert.deepEqual(previewSize(800), PREVIEW_SIZE)
  assert.deepEqual(previewSize(360), PREVIEW_SIZE_NARROW)
  assert.deepEqual(previewSize(0), PREVIEW_SIZE)
})

test('spriteStyle: t 초의 칸을 보여 줄 크기에 맞춰 고른다', () => {
  const p = { interval: 2, count: 25, cols: 10, width: 256, height: 144 }
  assert.deepEqual(spriteStyle(p, 0, PREVIEW_SIZE), { backgroundSize: '1920px 324px', backgroundPosition: '-0px -0px' })
  assert.deepEqual(spriteStyle(p, 25, PREVIEW_SIZE), { backgroundSize: '1920px 324px', backgroundPosition: '-384px -108px' }) // 12번째 칸: 2줄 3번째
  assert.deepEqual(spriteStyle(p, 999, PREVIEW_SIZE).backgroundPosition, '-768px -216px') // 끝을 넘으면 마지막 칸
  assert.equal(spriteStyle(null, 3, PREVIEW_SIZE), null)
  assert.equal(spriteStyle({ ...p, interval: 0 }, 3, PREVIEW_SIZE), null)
})

function fakeTimers() {
  let next = 1
  const timers = new Map()
  return {
    setT: (fn) => { const id = next++; timers.set(id, fn); return id },
    clearT: (id) => timers.delete(id),
    fire: () => { const all = [...timers.values()]; timers.clear(); all.forEach((f) => f()) },
    get count() { return timers.size },
  }
}

test('makeHold: 꾹 누르면 2배속, 떼면 원래 속도로', () => {
  const t = fakeTimers()
  const video = { playbackRate: 1.25 }
  const chosen = 1.25
  const hold = makeHold({ setT: t.setT, clearT: t.clearT, onStart: () => { video.playbackRate = holdRate(chosen) }, onEnd: () => { video.playbackRate = chosen } })
  hold.down()
  assert.equal(video.playbackRate, 1.25) // 아직 0.5초 전
  t.fire()
  assert.equal(hold.holding, true)
  assert.equal(video.playbackRate, 2)
  hold.up()
  assert.equal(hold.holding, false)
  assert.equal(video.playbackRate, 1.25)
})

test('makeHold: 꾹 누른 뒤의 클릭은 한 번 무시하고, 짧게 누른 클릭은 그대로', () => {
  const t = fakeTimers()
  const hold = makeHold({ setT: t.setT, clearT: t.clearT, onStart: () => {}, onEnd: () => {} })
  hold.down()
  t.fire()
  hold.up()
  assert.equal(hold.takeClick(), false) // 꾹 누른 뒤 손을 뗄 때 오는 클릭: 재생·멈춤이 바뀌지 않는다
  assert.equal(hold.takeClick(), true) // 그다음 클릭은 그대로
  hold.down()
  hold.up() // 0.5초 전에 뗐다: 보통 클릭
  assert.equal(t.count, 0)
  assert.equal(hold.takeClick(), true)
})

test('makeHold: 끌다 나가면(cancel) 속도를 되돌리고, 다시 누르면 앞선 꾹 누르기는 끝낸다', () => {
  const t = fakeTimers()
  const log = []
  const hold = makeHold({ setT: t.setT, clearT: t.clearT, onStart: () => log.push('start'), onEnd: () => log.push('end') })
  hold.down()
  t.fire()
  hold.cancel()
  hold.cancel() // 두 번 불려도 한 번만
  assert.deepEqual(log, ['start', 'end'])
  hold.down()
  t.fire()
  hold.down() // 떼는 이벤트를 놓친 채 다시 눌렀다
  assert.deepEqual(log, ['start', 'end', 'start', 'end'])
  assert.equal(HOLD_MS, 500)
})

test('makeHold: 뗀 뒤 한참 지나 온 클릭은 그대로 (휴대폰은 꾹 누른 뒤 클릭이 안 오기도 한다)', () => {
  const t = fakeTimers()
  let clock = 0
  const hold = makeHold({ setT: t.setT, clearT: t.clearT, now: () => clock, onStart: () => {}, onEnd: () => {} })
  hold.down()
  t.fire()
  assert.equal(hold.takeClick(), false) // 누르고 있는 동안
  hold.up()
  clock += HOLD_CLICK_MS + 1
  assert.equal(hold.takeClick(), true) // 다음 탭은 먹지 않는다
})

test('holdRate: 이미 2배보다 빠르면 그대로', () => {
  assert.equal(holdRate(1), 2)
  assert.equal(holdRate(0.5), 2)
  assert.equal(holdRate(2), 2)
  assert.equal(holdRate(NaN), 2)
})

test('barVisible: 재생 중 가만히 있거나 밖으로 나가면 숨고, 멈춤·메뉴·끄기·열린 칸이면 보인다', () => {
  const playing = { paused: false, tapHidden: false, active: false, menu: false, dragging: false, panelOpen: false }
  assert.equal(barVisible(playing), false) // 2.5초 가만히 또는 마우스가 영상 밖 (active 꺼짐)
  assert.equal(barVisible({ ...playing, active: true }), true) // 마우스를 움직였다
  assert.equal(barVisible({ ...playing, paused: true }), true)
  assert.equal(barVisible({ ...playing, paused: true, tapHidden: true }), false) // 휴대폰: 탭으로 숨겼다
  assert.equal(barVisible({ ...playing, menu: true }), true)
  assert.equal(barVisible({ ...playing, dragging: true }), true)
  assert.equal(barVisible({ ...playing, panelOpen: true }), true) // 자막 크기 칸·화면 배치
})

test('previewPending: 그림을 만드는 중인 강의가 하나라도 있으면 다시 묻는다', () => {
  assert.equal(previewPending([{ n: 1, preview_url: '/p.jpg' }, { n: 2, preview_pending: true }]), true)
  assert.equal(previewPending([{ n: 1, preview_url: '/p.jpg' }]), false)
  assert.equal(previewPending(null), false)
  assert.equal(previewPending([null]), false)
})
