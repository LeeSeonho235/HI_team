// 실행: node --test src/lib/subtitleSize.test.js  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  applyToAll, bandStyle, burnedBand, changedSizes, clampSize, coverRect, cssRgb, draftSize, findBand, maxLineChars, mergeEdits, previewText, rgbAt, savedSize,
  sizeEdited, sizeLabel, sizeRange, videoBox,
} from './subtitleSize.js'

const sub = (scale, max = 140) => ({ scale, min: 80, max, step: 5, default: 100 })
const scene = (n, scale = 100, max = 140, extra = {}) => ({ n, template: max === 100 ? 'image_focus' : 'cards', subtitle: sub(scale, max), ...extra })

test('sizeRange: 서버 값 그대로, 없거나 틀리면 null (컨트롤 없음)', () => {
  assert.deepEqual(sizeRange(scene(1)), { min: 80, max: 140, step: 5, default: 100 })
  assert.deepEqual(sizeRange(scene(1, 100, 100)), { min: 80, max: 100, step: 5, default: 100 })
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

test('draftSize·changedSizes: 저장된 값과 다른 장면만', () => {
  const scenes = [scene(1), scene(2, 120), scene(3, 100, 100), { n: 4 }]
  assert.equal(savedSize(scenes[1]), 120)
  assert.equal(savedSize(scenes[3]), null)
  assert.equal(draftSize(scenes[0], {}), 100)
  assert.equal(draftSize(scenes[0], { 1: 133 }), 135)
  assert.equal(draftSize(scenes[3], { 4: 120 }), null)
  assert.deepEqual(changedSizes(scenes, { 1: 120, 2: 120, 3: 130, 4: 120 }), { 1: 120 }) // 3 은 100 으로 잘려 그대로, 4 는 컨트롤 없음
  assert.deepEqual(changedSizes(scenes, {}), {})
})

test('sizeEdited: 저장된 크기가 기본과 다르거나 고르는 중인 값이 다르면', () => {
  assert.equal(sizeEdited(scene(1), {}), false)
  assert.equal(sizeEdited(scene(1, 120), {}), true)
  assert.equal(sizeEdited(scene(1), { 1: 110 }), true)
  assert.equal(sizeEdited(scene(1, 120), { 1: 100 }), true) // 기본으로 돌리는 중
  assert.equal(sizeEdited({ n: 1 }, { 1: 120 }), false)
})

test('applyToAll: 장면마다 범위로 자른다 (그림 화면은 100 까지)', () => {
  const scenes = [scene(1), scene(2, 100, 100), { n: 3 }]
  assert.deepEqual(applyToAll(scenes, { 9: 90 }, 130), { 9: 90, 1: 130, 2: 100 })
})

test('mergeEdits: 대본만 / 크기만 / 둘 다, 씬 번호 순', () => {
  assert.deepEqual(mergeEdits([{ n: 3, script: 'a' }], {}), [{ n: 3, script: 'a' }]) // 대본만이면 지금과 같은 항목
  assert.deepEqual(mergeEdits([], { 2: 120 }), [{ n: 2, subtitle: { scale: 120 } }])
  assert.deepEqual(mergeEdits([{ n: 3, script: 'a' }, { n: 1, script: 'b' }], { 3: 90, 2: 120 }), [
    { n: 1, script: 'b' }, { n: 2, subtitle: { scale: 120 } }, { n: 3, script: 'a', subtitle: { scale: 90 } },
  ])
  assert.deepEqual(mergeEdits(undefined, undefined), [])
})

// RGBA 한 줄: 기본은 배경색, [a, b) 구간만 다른 색
function rowOf(width, bg, part = null) {
  const d = new Uint8ClampedArray(width * 4)
  for (let x = 0; x < width; x++) {
    const c = part && x >= part[0] && x < part[1] ? part[2] : bg
    d.set([c[0], c[1], c[2], 255], x * 4)
  }
  return d
}

test('findBand·burnedBand: 가운데를 지나는 어두운 띠의 가로 범위와 색', () => {
  const white = [250, 250, 250]
  const band = [100, 100, 100] // 흰 배경을 40% 로 덮은 색
  const row = rowOf(1920, white, [600, 1320, band])
  const below = rowOf(1920, white)
  assert.deepEqual(findBand(row, below, 1920), { left: 600, right: 1319 })
  const b = burnedBand(row, below, 1920)
  assert.equal(b.left, 600)
  assert.equal(b.right, 1320)
  assert.deepEqual(b.band, band)
  assert.deepEqual(b.bg, white)
  assert.equal(findBand(below, below, 1920), null) // 지금 자막이 없다
  assert.equal(findBand(rowOf(1920, white, [0, 300, band]), below, 1920), null) // 가운데를 지나지 않으면 자막 띠가 아니다
  const half = burnedBand(rowOf(960, white, [300, 660, band]), rowOf(960, white), 960) // 960 폭 영상: 1920 기준으로 바꾼다
  assert.equal(half.left, 600)
  assert.equal(half.right, 1320)
})

test('coverRect: 저장된 크기의 띠 사각형 + 2px 여유', () => {
  const r = coverRect({ left: 600, right: 1320 }, 100)
  assert.deepEqual(r, { left: 598, top: 966, width: 724, height: 88 })
  assert.equal(coverRect({ left: 600, right: 1320 }, 120).top, 1080 - 28 - 84 * 1.2 - 2)
  assert.equal(cssRgb([1, 2, 3]), 'rgb(1, 2, 3)')
  assert.deepEqual(rgbAt(rowOf(4, [9, 8, 7]), 2), [9, 8, 7])
})
