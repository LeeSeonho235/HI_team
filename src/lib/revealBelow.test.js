// 실행: node --test src/lib/revealBelow.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { REVEAL_MARGIN, easeInOutCubic, scrollNeeded } from './revealBelow.js'

test('scrollNeeded: 화면 안이면 0, 넘치면 넘친 만큼 + 여백', () => {
  assert.equal(scrollNeeded(500, 800), 0)
  assert.equal(scrollNeeded(800 - REVEAL_MARGIN, 800), 0)
  assert.equal(scrollNeeded(850, 800), 50 + REVEAL_MARGIN)
  assert.equal(scrollNeeded(800.4, 800, 0), 1)
  assert.equal(scrollNeeded(NaN, 800), 0)
})

test('easeInOutCubic: 0 에서 출발해 1 에 멈추고, 가운데는 절반', () => {
  assert.equal(easeInOutCubic(0), 0)
  assert.equal(easeInOutCubic(1), 1)
  assert.equal(easeInOutCubic(0.5), 0.5)
  assert.ok(easeInOutCubic(0.1) < 0.1) // 천천히 출발
  assert.ok(easeInOutCubic(0.9) > 0.9) // 천천히 멈춤
})
