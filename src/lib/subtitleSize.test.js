// 실행: node --test src/lib/subtitleSize.test.js  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  FILL_MARGIN, LIVE_MAX_LINES, SAFE_TOP, TWEEN_MS, applyToAll, coverArea, frameSchedule, bandEdges, bandRect, bandStyle, canvasSize, changedSizes, clampLift, clampSize, clampStyle, draftSize, easeOut,
  fillArea, lerpStyle, liftLabel, liftMaxFor, maxLineChars, mergeEdits, previewText, sameStyle, savedSize, sizeEdited, sizeLabel, sizeRange, subtitleLines, videoBox,
} from './subtitleSize.js'

// 서버 GET /scenes 와 같은 표: 크기별 위치 최대 floor(138 - 84 x 배율)를 5 단위로 내림. 그림 화면은 모두 0
const LIFT = { 80: 70, 85: 65, 90: 60, 95: 55, 100: 50, 105: 45, 110: 45, 115: 40, 120: 35, 125: 30, 130: 25, 135: 20, 140: 20 }
const liftTable = (max) => Object.fromEntries(Object.entries(LIFT).filter(([k]) => Number(k) <= max).map(([k, v]) => [k, max === 100 ? 0 : v]))
const sub = (scale, max = 140, lift = 0) => ({ scale, min: 80, max, step: 5, default: 100, lift, lift_max: liftTable(max), lift_step: 5 })
const scene = (n, scale = 100, max = 140, lift = 0) => ({ n, template: max === 100 ? 'image_focus' : 'cards', subtitle: sub(scale, max, lift) })
const st = (scale, lift = 0) => ({ scale, lift })

test('sizeRange: 서버 값 그대로, 없거나 틀리면 null (컨트롤 없음)', () => {
  assert.deepEqual(sizeRange(scene(1)), { min: 80, max: 140, step: 5, default: 100, liftMax: liftTable(140), liftStep: 5 })
  assert.deepEqual(sizeRange(scene(1, 100, 100)), { min: 80, max: 100, step: 5, default: 100, liftMax: liftTable(100), liftStep: 5 })
  const old = { n: 1, subtitle: { scale: 100, min: 80, max: 140, step: 5, default: 100 } } // 위치를 모르는 예전 서버
  assert.deepEqual(sizeRange(old), { min: 80, max: 140, step: 5, default: 100, liftMax: null, liftStep: 5 })
  assert.deepEqual(savedSize(old), st(100, 0))
  assert.equal(sizeRange({ n: 1 }), null)
  assert.equal(sizeRange(null), null)
  assert.equal(sizeRange({ n: 1, subtitle: { ...sub(100), step: 0 } }), null)
  assert.equal(sizeRange({ n: 1, subtitle: { ...sub(100), max: '140' } }), null)
})

test('clampSize: 단계에 맞추고 범위로 자른다', () => {
  const r = sizeRange(scene(1))
  assert.equal(clampSize(120, r), 120)
  assert.equal(clampSize(122, r), 120)
  assert.equal(clampSize(123, r), 125)
  assert.equal(clampSize(200, r), 140)
  assert.equal(clampSize(10, r), 80)
  assert.equal(clampSize('130', r), 130)
  assert.equal(clampSize('x', r), 100)
  assert.equal(clampSize(120, sizeRange(scene(1, 100, 100))), 100)
  assert.equal(clampSize(120, null), null)
  assert.equal(sizeLabel(115), '115%')
})

test('maxLineChars: 100 이하 34, 넘으면 floor(34 / 배율)', () => {
  assert.deepEqual([80, 100, 105, 120, 135, 140].map(maxLineChars), [34, 34, 32, 28, 25, 24])
})

test('videoBox·bandStyle: 표시 폭 ÷ 1920 비율, 기본 띠 윗변 968', () => {
  const box = videoBox(960, 540)
  assert.deepEqual(box, { r: 0.5, left: 0, top: 0, width: 960, height: 540 })
  const b = bandStyle(100, box)
  assert.equal(b.fontSize, 24)
  assert.equal(b.bottom, 14)
  assert.equal(b.top, 484) // 968 / 2
  assert.equal(bandStyle(140, videoBox(1920, 1080)).top, 1080 - 28 - 84 * 1.4)
  assert.equal(bandStyle(80, videoBox(1920, 1080)).bottom, 28) // 아래 여백은 배율과 상관없다
  assert.equal(bandStyle(100, videoBox(1920, 1080), 50).top, 918) // 위치: 띠를 50 올린다
  assert.equal(bandStyle(100, box, 50).bottom, 39) // (28 + 50) / 2
  const tall = videoBox(960, 600) // 위아래 검은 띠
  assert.equal(tall.r, 0.5)
  assert.equal(tall.top, 30)
  assert.equal(videoBox(0, 540), null)
})

test('previewText: 한 줄 글자 수 안에서 공백 기준으로 자른다', () => {
  const s = '머신러닝은 데이터에서 규칙을 스스로 찾아내는 방법이에요'
  assert.equal(previewText(s, 100), s) // 30자
  assert.equal(previewText(s, 140), '머신러닝은 데이터에서 규칙을 스스로 찾아내는') // 딱 24자
  assert.ok(previewText(s, 140).length <= 24)
  assert.equal(previewText('가'.repeat(40), 120), '가'.repeat(28))
  assert.equal(previewText('  여러   공백\n줄바꿈 ', 100), '여러 공백 줄바꿈')
  assert.equal(previewText(undefined, 100), '')
})

test('draftSize·changedSizes: 저장된 값과 다른 장면만 ({scale, lift}, 예전처럼 크기 숫자도 받는다)', () => {
  const scenes = [scene(1), scene(2, 120, 140, 35), scene(3, 100, 100), { n: 4 }]
  assert.deepEqual(savedSize(scenes[1]), st(120, 35))
  assert.equal(savedSize(scenes[3]), null)
  assert.deepEqual(draftSize(scenes[0], {}), st(100))
  assert.deepEqual(draftSize(scenes[0], { 1: 133 }), st(135)) // 숫자 = 크기
  assert.deepEqual(draftSize(scenes[0], { 1: st(100, 52) }), st(100, 50)) // 5 단위로 내림
  assert.equal(draftSize(scenes[3], { 4: st(120) }), null)
  assert.deepEqual(changedSizes(scenes, { 1: st(100, 20), 2: st(120, 35), 3: st(130, 10), 4: st(120) }), { 1: st(100, 20) }) // 3 은 (100, 0) 으로 잘려 그대로
  assert.deepEqual(changedSizes(scenes, {}), {})
})

test('clampStyle: 크기를 키워 위치가 새 최대를 넘으면 최대로 맞춘다', () => {
  const r = sizeRange(scene(1))
  assert.deepEqual(clampStyle(st(100, 50), r), st(100, 50))
  assert.deepEqual(clampStyle(st(140, 50), r), st(140, 20))
  assert.deepEqual(clampStyle(st(120, 50), r), st(120, 35))
  assert.deepEqual(clampStyle(st(80, 100), r), st(80, 70))
  assert.deepEqual(clampStyle(st(100, -10), r), st(100, 0))
  assert.deepEqual(clampStyle(st(100, 'x'), r), st(100, 0))
  assert.deepEqual(clampStyle(120, r), st(120, 0))
  assert.deepEqual(clampStyle(st(120, 30), sizeRange(scene(2, 100, 100))), st(100, 0)) // 그림 화면: 100% 까지, 위치 0
  assert.equal(clampStyle(st(100), null), null)
  assert.equal(liftMaxFor(r, 140), 20)
  assert.equal(liftMaxFor(sizeRange({ n: 1, subtitle: { scale: 100, min: 80, max: 140, step: 5, default: 100 } }), 100), 0)
  assert.equal(clampLift(33, r, 100), 30)
  assert.ok(sameStyle(st(100, 5), st(100, 5)) && !sameStyle(st(100, 5), st(100, 0)) && !sameStyle(null, st(100)))
  assert.equal(liftLabel(0), '맨 아래')
  assert.equal(liftLabel(20), '위로 20px')
})

test('sizeEdited: 저장된 모양이 기본과 다르거나 고르는 중인 값이 다르면', () => {
  assert.equal(sizeEdited(scene(1), {}), false)
  assert.equal(sizeEdited(scene(1, 120), {}), true)
  assert.equal(sizeEdited(scene(1, 100, 140, 20), {}), true) // 위치만 올린 장면
  assert.equal(sizeEdited(scene(1), { 1: st(110) }), true)
  assert.equal(sizeEdited(scene(1), { 1: st(100, 10) }), true)
  assert.equal(sizeEdited(scene(1, 120), { 1: st(100) }), true) // 기본으로 돌리는 중
  assert.equal(sizeEdited({ n: 1 }, { 1: st(120) }), false)
})

test('applyToAll: 크기·위치를 장면마다 범위로 자른다 (그림 화면은 100%, 위치 0)', () => {
  const scenes = [scene(1), scene(2, 100, 100), { n: 3 }]
  assert.deepEqual(applyToAll(scenes, { 9: st(90) }, st(130, 25)), { 9: st(90), 1: st(130, 25), 2: st(100, 0) })
  assert.deepEqual(applyToAll(scenes, {}, st(100, 50)), { 1: st(100, 50), 2: st(100, 0) })
})

test('mergeEdits: 대본만 / 모양만 / 둘 다, 씬 번호 순 (subtitle 은 {scale, lift})', () => {
  assert.deepEqual(mergeEdits([{ n: 3, script: 'a' }], {}), [{ n: 3, script: 'a' }]) // 대본만이면 지금과 같은 항목
  assert.deepEqual(mergeEdits([], { 2: st(120, 35) }), [{ n: 2, subtitle: st(120, 35) }])
  assert.deepEqual(mergeEdits([{ n: 3, script: 'a' }, { n: 1, script: 'b' }], { 3: st(90), 2: 120 }), [
    { n: 1, script: 'b' }, { n: 2, subtitle: st(120, 0) }, { n: 3, script: 'a', subtitle: st(90, 0) },
  ])
  assert.deepEqual(mergeEdits(undefined, undefined), [])
})

test('bandEdges·fillArea: 원래 띠와 새 띠를 모두 품는 아래쪽, 바로 위 8px 줄을 늘려 덮는다', () => {
  assert.deepEqual(bandEdges(100, 0), { top: 968, bottom: 1052 })
  assert.deepEqual(bandEdges(100, 50), { top: 918, bottom: 1002 })
  assert.equal(bandEdges(140, 20).top, 1080 - 28 - 20 - 84 * 1.4)
  assert.deepEqual(fillArea(st(100), st(120)), { y: 947, srcY: 939, srcH: 8 }) // 새 띠가 더 높다: 951.2 - 4
  assert.deepEqual(fillArea(st(120), st(80)), { y: 947, srcY: 939, srcH: 8 }) // 작게 줄여도 원래 띠(951.2)까지 덮는다
  assert.deepEqual(fillArea(st(100), st(100, 50)), { y: 914, srcY: 906, srcH: 8 })
  assert.equal(fillArea(st(140, 20), st(80, 70)).y, SAFE_TOP - FILL_MARGIN) // 914.4 / 914.8 -> 910
  assert.ok(fillArea(st(140, 20), st(140, 20)).y >= SAFE_TOP - FILL_MARGIN) // 내용(898) 위로는 덮지 않는다
})

test('bandRect: 글 폭 + 양옆 여백, 가운데, 아래 끝 28 + lift (표시 px)', () => {
  const box = videoBox(960, 540)
  const r = bandRect(100, 0, 400, box)
  assert.deepEqual(r, { x: (960 - 432) / 2, y: 540 - 14 - 42, w: 432, h: 42, radius: 4, fontSize: 24 })
  const up = bandRect(140, 20, 500, videoBox(1920, 1080))
  assert.equal(up.y + up.h, 1080 - 28 - 20)
  assert.equal(up.h, 84 * 1.4)
  assert.equal(up.fontSize, 48 * 1.4)
})

test('canvasSize·easeOut·lerpStyle', () => {
  assert.deepEqual(canvasSize({ width: 960.4, height: 540.2 }, 2), { width: 1921, height: 1080 })
  assert.deepEqual(canvasSize({ width: 0, height: 0 }), { width: 1, height: 1 })
  assert.equal(easeOut(0), 0)
  assert.equal(easeOut(1), 1)
  assert.equal(easeOut(2), 1)
  assert.ok(easeOut(0.5) > 0.5) // 앞에서 빠르고 끝에서 느리다
  assert.deepEqual(lerpStyle(st(100, 0), st(140, 20), 0.5), { scale: 120, lift: 10 })
  assert.deepEqual(lerpStyle(st(100), st(80), 1), { scale: 80, lift: 0 })
  assert.equal(TWEEN_MS, 150)
})

test('frameSchedule: 옮겨 가는 중이면 rAF, 재생 중이면 영상 프레임마다, 멈춤이면 한 장', () => {
  assert.equal(frameSchedule({ tweening: true, paused: true, hasVideoFrameCallback: true }), 'raf')
  assert.equal(frameSchedule({ tweening: false, paused: false, hasVideoFrameCallback: true }), 'vfc')
  assert.equal(frameSchedule({ tweening: false, paused: false, hasVideoFrameCallback: false }), 'raf')
  assert.equal(frameSchedule({ tweening: false, paused: true, hasVideoFrameCallback: true }), null)
})

test('subtitleLines: 한 줄 글자 수로 나눠 최대 2줄, 넘치면 overflow', () => {
  const s = '머신러닝은 데이터에서 규칙을 스스로 찾아내는 방법이에요'
  assert.deepEqual(subtitleLines(s, 100), { lines: [s], overflow: false }) // 30자: 한 줄
  const two = subtitleLines(`${s} 그래서 사람이 규칙을 일일이 적지 않아도 돼요`, 100)
  assert.equal(two.lines.length, 2)
  assert.equal(two.overflow, false)
  assert.ok(two.lines.every((l) => l.length <= 34))
  assert.equal(two.lines.join(' '), `${s} 그래서 사람이 규칙을 일일이 적지 않아도 돼요`) // 공백에서만 나눈다
  const long = subtitleLines(`${s} ${s} ${s}`, 100)
  assert.equal(long.lines.length, LIVE_MAX_LINES)
  assert.equal(long.overflow, true)
  assert.deepEqual(subtitleLines('가'.repeat(40), 100).lines, ['가'.repeat(34), '가'.repeat(6)]) // 한 줄보다 긴 낱말은 글자 수에서
  assert.equal(subtitleLines('가'.repeat(30), 140).lines.length, 2) // 크게 하면 한 줄 24자
  assert.deepEqual(subtitleLines('', 100), { lines: [], overflow: false })
  assert.deepEqual(subtitleLines(undefined), { lines: [], overflow: false })
})

test('bandRect: 줄 수만큼 위로 커진다 / coverArea: 화면 아래쪽을 덮는다', () => {
  const box = videoBox(1920, 1080)
  const one = bandRect(100, 0, 500, box)
  const two = bandRect(100, 0, 500, box, 2)
  assert.equal(two.h - one.h, 60) // 줄 높이 60
  assert.equal(two.y + two.h, one.y + one.h) // 아래 끝은 같다
  const c = coverArea(videoBox(960, 600))
  assert.equal(c.y, 30 + (SAFE_TOP - FILL_MARGIN) * 0.5) // 위 검은 띠 30 + 910 x 0.5
  assert.equal(c.y + c.h, 30 + 540) // 화면 아래 끝까지
  assert.equal(c.w, 960)
})
