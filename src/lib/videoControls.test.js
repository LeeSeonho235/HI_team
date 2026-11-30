// 실행: node --test src/lib/videoControls.test.js  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import { RATES, formatTime, parseRate, percent, rateLabel, shortcutFor, skipTo, sourceAction, stepRate, swapSource, timeAtX } from './videoControls.js'
import { videoKeyOf } from './format.js'

test('skipTo: 0 ~ 영상 길이 안에서 옮긴다', () => {
  assert.equal(skipTo(30, -10, { duration: 100 }), 20)
  assert.equal(skipTo(30, 10, { duration: 100 }), 40)
  assert.equal(skipTo(4, -10, { duration: 100 }), 0)
  assert.equal(skipTo(95, 10, { duration: 100 }), 100)
})

test('skipTo: 길이를 아직 모르면(NaN) 앞으로는 막지 않는다', () => {
  assert.equal(skipTo(5, 10, { duration: NaN }), 15)
  assert.equal(skipTo(NaN, 10), 10)
})

test('skipTo: min·max 를 주면 그 안에서만 (대본 수정 화면의 지금 씬)', () => {
  assert.equal(skipTo(25, -10, { duration: 100, min: 20, max: 40 }), 20)
  assert.equal(skipTo(35, 10, { duration: 100, min: 20, max: 40 }), 40)
  assert.equal(skipTo(30, 5, { duration: 100, min: 20, max: 40 }), 35)
  assert.equal(skipTo(30, 5, { duration: 100, min: 50, max: 40 }), 50) // 씬이 너무 짧아 max < min 이면 씬 처음
})

test('stepRate: 한 칸씩, 끝에서는 그대로', () => {
  assert.equal(stepRate(1, 1), 1.25)
  assert.equal(stepRate(1, -1), 0.75)
  assert.equal(stepRate(2, 1), 2)
  assert.equal(stepRate(0.5, -1), 0.5)
  assert.equal(stepRate(1.1, 1), 1.25) // 목록에 없는 값(브라우저 메뉴로 바꾼 값)은 가까운 1배부터
})

test('parseRate: 목록에 있는 값만, 아니면 1배', () => {
  assert.equal(parseRate('1.5'), 1.5)
  assert.equal(parseRate(null), 1)
  assert.equal(parseRate('3'), 1)
  assert.equal(parseRate('abc'), 1)
  for (const r of RATES) assert.equal(parseRate(String(r)), r)
})

test('rateLabel', () => {
  assert.equal(rateLabel(1), '보통')
  assert.equal(rateLabel(1.5), '1.5배')
})

const key = (k, target = { tagName: 'DIV' }, extra = {}) => ({ key: k, target, ...extra })

test('shortcutFor: 유튜브와 같은 키', () => {
  assert.deepEqual(shortcutFor(key('ArrowLeft')), { type: 'skip', delta: -5 })
  assert.deepEqual(shortcutFor(key('ArrowRight')), { type: 'skip', delta: 5 })
  assert.deepEqual(shortcutFor(key('j')), { type: 'skip', delta: -10 })
  assert.deepEqual(shortcutFor(key('L')), { type: 'skip', delta: 10 })
  assert.deepEqual(shortcutFor(key('ㅓ')), { type: 'skip', delta: -10 })
  assert.deepEqual(shortcutFor(key('ㅣ')), { type: 'skip', delta: 10 })
  assert.deepEqual(shortcutFor(key('Process', undefined, { code: 'KeyJ' })), { type: 'skip', delta: -10 }) // 한글 자판
  assert.deepEqual(shortcutFor(key('<')), { type: 'rate', dir: -1 })
  assert.deepEqual(shortcutFor(key('>')), { type: 'rate', dir: 1 })
  assert.deepEqual(shortcutFor(key('k')), { type: 'play' })
  assert.deepEqual(shortcutFor(key('m')), { type: 'mute' })
  assert.deepEqual(shortcutFor(key('f')), { type: 'fullscreen' })
  assert.deepEqual(shortcutFor(key('Process', undefined, { code: 'KeyK' })), { type: 'play' })
  assert.equal(shortcutFor(key('x')), null)
  assert.equal(shortcutFor(key(' ')), null)
})

test('shortcutFor: 글 쓰는 칸·브라우저 단축키에서는 아무것도 안 한다', () => {
  assert.equal(shortcutFor(key('j', { tagName: 'TEXTAREA' })), null)
  assert.equal(shortcutFor(key('l', { tagName: 'INPUT' })), null)
  assert.equal(shortcutFor(key('ArrowLeft', { tagName: 'SELECT' })), null)
  assert.equal(shortcutFor(key('j', { tagName: 'DIV', isContentEditable: true })), null)
  assert.equal(shortcutFor(key('l', undefined, { ctrlKey: true })), null)
  assert.equal(shortcutFor(key('ArrowLeft', undefined, { metaKey: true })), null)
  assert.equal(shortcutFor(key('j', undefined, { isComposing: true })), null)
})

test('shortcutFor: 영상·버튼에 포커스가 있어도 동작한다 (브라우저 재생바를 껐으므로)', () => {
  assert.deepEqual(shortcutFor(key('ArrowLeft', { tagName: 'VIDEO' })), { type: 'skip', delta: -5 })
  assert.deepEqual(shortcutFor(key('j', { tagName: 'BUTTON' })), { type: 'skip', delta: -10 })
})

test('formatTime: 유튜브 같은 시간 글자', () => {
  assert.equal(formatTime(0), '0:00')
  assert.equal(formatTime(64.9), '1:04')
  assert.equal(formatTime(177), '2:57')
  assert.equal(formatTime(3723), '1:02:03')
  assert.equal(formatTime(NaN), '0:00')
  assert.equal(formatTime(-3), '0:00')
})

test('timeAtX: 진행바 누른 자리 → 시각', () => {
  assert.equal(timeAtX(150, 100, 200, 60), 15)
  assert.equal(timeAtX(50, 100, 200, 60), 0) // 막대 왼쪽 밖
  assert.equal(timeAtX(400, 100, 200, 60), 60) // 막대 오른쪽 밖
  assert.equal(timeAtX(150, 100, 0, 60), 0)
  assert.equal(timeAtX(150, 100, 200, NaN), 0)
})

test('percent', () => {
  assert.equal(percent(30, 120), 25)
  assert.equal(percent(200, 120), 100)
  assert.equal(percent(5, 0), 0)
})

// ---- 진행바를 끄는 동안 영상 위치 옮기기 쓰로틀
import { makeSeekThrottle, SEEK_THROTTLE_MS } from './videoControls.js'

function fakeClock() {
  let t = 1000
  const timers = []
  return {
    now: () => t,
    setT: (fn, ms) => { const id = timers.length; timers.push({ at: t + ms, fn, live: true }); return id },
    clearT: (id) => { if (timers[id]) timers[id].live = false },
    advance(ms) {
      t += ms
      timers.filter((x) => x.live && x.at <= t).forEach((x) => { x.live = false; x.fn() })
    },
  }
}

test('끄는 동안 100ms 안에는 한 번만 옮기고 마지막 값을 남겼다가 옮긴다', () => {
  const clock = fakeClock()
  const seen = []
  const s = makeSeekThrottle((t) => seen.push(t), SEEK_THROTTLE_MS, clock)
  s.push(1) // 처음은 바로
  s.push(2)
  s.push(3) // 같은 100ms 안: 3 만 남는다
  assert.deepEqual(seen, [1])
  clock.advance(60)
  assert.deepEqual(seen, [1])
  clock.advance(60)
  assert.deepEqual(seen, [1, 3])
})

test('놓을 때 flush 는 기다리지 않고 마지막 위치로 옮기고 남은 예약은 지운다', () => {
  const clock = fakeClock()
  const seen = []
  const s = makeSeekThrottle((t) => seen.push(t), SEEK_THROTTLE_MS, clock)
  s.push(1)
  s.push(2)
  s.flush(5)
  assert.deepEqual(seen, [1, 5])
  clock.advance(500)
  assert.deepEqual(seen, [1, 5]) // 예약된 2 는 다시 오지 않는다
})

test('cancel 하면 예약한 옮기기가 사라진다', () => {
  const clock = fakeClock()
  const seen = []
  const s = makeSeekThrottle((t) => seen.push(t), SEEK_THROTTLE_MS, clock)
  s.push(1)
  s.push(2)
  s.cancel()
  clock.advance(500)
  assert.deepEqual(seen, [1])
})

// ---- 진행바: hover 만으로는 옮기지 않고, 누르고 끌 때만 옮긴다
import { barDragStarts, barMoveAction } from './videoControls.js'

test('hover(누르지 않음)는 어떤 포인터든 미리보기만: 옮기지 않는다', () => {
  assert.equal(barMoveAction(false, { pointerType: 'mouse', buttons: 0 }), 'hover')
  assert.equal(barMoveAction(false, { pointerType: 'mouse', buttons: 1 }), 'hover') // 끌기를 시작하지 않은 채 버튼만 눌린 움직임도 옮기지 않는다
  assert.equal(barMoveAction(false, { pointerType: 'touch', buttons: 0 }), 'hover')
})

test('누르고 끄는 중에는 옮긴다 (마우스·손가락·펜)', () => {
  assert.equal(barMoveAction(true, { pointerType: 'mouse', buttons: 1 }), 'drag')
  assert.equal(barMoveAction(true, { pointerType: 'touch', buttons: 1 }), 'drag')
  assert.equal(barMoveAction(true, { pointerType: 'touch', buttons: 0 }), 'drag') // 손가락은 buttons 가 0 으로 올 수 있어 끝내지 않는다
  assert.equal(barMoveAction(true, { pointerType: 'pen', buttons: 1 }), 'drag')
})

test('끄는 중인데 마우스 버튼이 이미 떼어져 있으면 끌기를 끝낸다 (놓는 이벤트를 놓친 뒤 hover 로 옮겨 가지 않게)', () => {
  assert.equal(barMoveAction(true, { pointerType: 'mouse', buttons: 0 }), 'end')
})

test('끌기는 마우스 왼쪽 버튼으로만 시작한다 (오른쪽 버튼은 놓는 이벤트가 안 와서 끌기가 풀리지 않는다)', () => {
  assert.equal(barDragStarts({ pointerType: 'mouse', button: 0 }), true)
  assert.equal(barDragStarts({ pointerType: 'mouse', button: 2 }), false)
  assert.equal(barDragStarts({ pointerType: 'touch', button: 0 }), true)
  assert.equal(barDragStarts({ pointerType: 'pen', button: 0 }), true)
})

// VideoPlayer 의 onBarDown/Move/Up 과 같은 순서로 쓰로틀과 함께 돌려 본다
function drive(events) {
  const clock = fakeClock()
  const seen = []
  const s = makeSeekThrottle((t) => seen.push(t), SEEK_THROTTLE_MS, clock)
  let dragging = false
  let last = 0
  for (const ev of events) {
    if (ev.wait) { clock.advance(ev.wait); continue }
    if (ev.type === 'down') { if (!barDragStarts(ev)) continue; dragging = true; last = ev.t; s.flush(ev.t) } else if (ev.type === 'move') {
      const a = barMoveAction(dragging, ev)
      if (a === 'drag') { last = ev.t; s.push(ev.t) } else if (a === 'end') { s.flush(last); dragging = false }
    } else if (ev.type === 'up') { if (dragging) s.flush(last); dragging = false }
  }
  clock.advance(1000)
  return seen
}
const mv = (t, buttons = 0, pointerType = 'mouse') => ({ type: 'move', t, buttons, pointerType })

test('hover 만 하면 영상은 한 번도 옮기지 않는다', () => {
  assert.deepEqual(drive([mv(10), mv(20), { wait: 150 }, mv(30)]), [])
})

test('누르고 끌면 옮기고, 놓으면 마지막 위치로 정확히 옮긴다 (쓰로틀이 중간 값을 남겨도)', () => {
  const seen = drive([
    { type: 'down', pointerType: 'mouse', button: 0, t: 5 },
    mv(6, 1), mv(7, 1), mv(8, 1), // 100ms 안: 쓰로틀이 8 을 예약
    { type: 'up', pointerType: 'mouse' },
  ])
  assert.deepEqual(seen, [5, 8]) // 누를 때 5, 놓을 때 마지막 8. 예약이 한 번 더 오지 않는다
})

test('놓은 뒤의 hover 는 옮기지 않는다', () => {
  const seen = drive([
    { type: 'down', pointerType: 'mouse', button: 0, t: 5 }, mv(9, 1), { type: 'up', pointerType: 'mouse' },
    { wait: 200 }, mv(40), mv(50),
  ])
  assert.deepEqual(seen, [5, 9])
})

test('놓는 이벤트를 놓쳐도 다음 움직임에서 마지막 위치로 끝내고 더 옮기지 않는다', () => {
  const seen = drive([
    { type: 'down', pointerType: 'mouse', button: 0, t: 5 }, mv(9, 1),
    mv(70, 0), mv(80, 0), // 버튼이 이미 떼어짐
  ])
  assert.deepEqual(seen, [5, 9])
})

// 가짜 <video>: 주소를 바꾸면 브라우저처럼 0초·멈춤·기본 배속으로 돌아가고, fire('loadedmetadata') 로 메타데이터가 온 것처럼 한다
function fakeVideo({ t = 0, paused = true, rate = 1, duration = 300 } = {}) {
  const listeners = {}
  const v = {
    currentTime: t, paused, ended: false, playbackRate: rate, defaultPlaybackRate: 1, duration, plays: 0, _src: 'a',
    get src() { return this._src },
    set src(x) { this._src = x; this.currentTime = 0; this.paused = true; this.playbackRate = this.defaultPlaybackRate; this.duration = NaN },
    addEventListener(e, f) { (listeners[e] ||= []).push(f) },
    removeEventListener(e, f) { listeners[e] = (listeners[e] || []).filter((g) => g !== f) },
    play() { this.paused = false; this.plays += 1; return Promise.resolve() },
    fire(e) { [...(listeners[e] || [])].forEach((f) => f()) },
    count: (e) => (listeners[e] || []).length,
  }
  return v
}

test('sourceAction: 서명만 바뀌면 swap(다시 마운트하지 않음), 버전·강의가 바뀌면 remount, 같으면 none', () => {
  const path = '/api/jobs/abc/lectures/1/video'
  const a = `${path}?exp=1&sig=${'a'.repeat(64)}`
  const b = `${path}?exp=2&sig=${'b'.repeat(64)}`
  const prev = { key: videoKeyOf(a, 'v1'), src: a }
  assert.equal(sourceAction(prev, { key: videoKeyOf(b, 'v1'), src: b }), 'swap') // 45분마다 서명 주소를 다시 받음
  assert.equal(sourceAction(prev, { key: videoKeyOf(a, 'v1'), src: a }), 'none')
  assert.equal(sourceAction(prev, { key: videoKeyOf(b, 'v2'), src: b }), 'remount') // 다시 만들어 덮어씀: 새 서명 주소로 새로 불러온다
  assert.equal(sourceAction(prev, { key: videoKeyOf('/api/jobs/abc/lectures/2/video', 'v1'), src: 'x' }), 'remount')
  assert.equal(sourceAction(null, { key: 'k', src: a }), 'remount')
})

test('swapSource: 주소를 바꾼 뒤 재생 위치·재생 상태·배속을 되돌린다', async () => {
  const v = fakeVideo({ t: 125.4, paused: false, rate: 1.5 })
  const keep = swapSource(v, 'b')
  assert.deepEqual(keep, { t: 125.4, playing: true, rate: 1.5 })
  assert.equal(v.src, 'b')
  assert.equal(v.currentTime, 0) // 메타데이터 전에는 브라우저가 0초로 돌려 둔 상태
  v.duration = 300
  v.fire('loadedmetadata')
  assert.equal(v.currentTime, 125.4)
  assert.equal(v.playbackRate, 1.5)
  assert.equal(v.defaultPlaybackRate, 1.5)
  assert.equal(v.paused, false)
  assert.equal(v.plays, 1)
  assert.equal(v.count('loadedmetadata'), 0) // 한 번만 되돌린다
})

test('swapSource: 멈춰 있던 영상은 멈춘 채로, 메타데이터 전에 또 바뀌면 처음 위치를 쓴다', () => {
  const v = fakeVideo({ t: 42, paused: true, rate: 2 })
  swapSource(v, 'b')
  swapSource(v, 'c') // 되돌리기 전에 또 바뀜 (이때 currentTime 은 0)
  assert.equal(v.count('loadedmetadata'), 1)
  v.duration = 300
  v.fire('loadedmetadata')
  assert.equal(v.src, 'c')
  assert.equal(v.currentTime, 42)
  assert.equal(v.playbackRate, 2)
  assert.equal(v.paused, true)
  assert.equal(v.plays, 0)
})

test('swapSource: 0초면 위치를 건드리지 않고, 영상 길이를 넘지 않는다', () => {
  const v = fakeVideo({ t: 0 })
  swapSource(v, 'b')
  v.duration = 300
  v.fire('loadedmetadata')
  assert.equal(v.currentTime, 0)
  const w = fakeVideo({ t: 500 })
  swapSource(w, 'b')
  w.duration = 300
  w.fire('loadedmetadata')
  assert.equal(w.currentTime, 300)
})
