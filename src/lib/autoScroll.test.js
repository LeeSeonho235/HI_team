// 실행: node --test src/lib/autoScroll.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { EDGE_ZONE, MAX_SPEED, autoScrollSpeed } from './autoScroll.js'

test('가운데는 스크롤하지 않는다', () => {
  assert.equal(autoScrollSpeed(300, 0, 600), 0)
  assert.equal(autoScrollSpeed(EDGE_ZONE, 0, 600), 0)
  assert.equal(autoScrollSpeed(600 - EDGE_ZONE, 0, 600), 0)
})

test('위 가장자리: 음수, 가까울수록 빠르다', () => {
  const far = autoScrollSpeed(50, 0, 600)
  const near = autoScrollSpeed(10, 0, 600)
  assert.ok(far < 0 && near < far)
})

test('아래 가장자리: 양수, 가까울수록 빠르다', () => {
  const far = autoScrollSpeed(550, 0, 600)
  const near = autoScrollSpeed(590, 0, 600)
  assert.ok(far > 0 && near > far)
})

test('가장자리 밖이면 최대 속도, 구역 안이면 최소 1', () => {
  assert.equal(autoScrollSpeed(-100, 0, 600), -MAX_SPEED)
  assert.equal(autoScrollSpeed(900, 0, 600), MAX_SPEED)
  assert.equal(autoScrollSpeed(0, 0, 600), -MAX_SPEED)
  assert.equal(autoScrollSpeed(59.9, 0, 600), -1)
})

test('영역이 좁아 구역이 겹치면 가까운 쪽', () => {
  assert.equal(autoScrollSpeed(10, 0, 100) < 0, true)
  assert.equal(autoScrollSpeed(90, 0, 100) > 0, true)
})

test('옵션과 잘못된 값', () => {
  assert.equal(autoScrollSpeed(0, 0, 600, { zone: 100, max: 10 }), -10)
  assert.equal(autoScrollSpeed(NaN, 0, 600), 0)
  assert.equal(autoScrollSpeed(5, 600, 0), 0)
  assert.equal(autoScrollSpeed(5, 0, 600, { zone: 0 }), 0)
})

test('top 이 0 이 아닌 영역(안쪽 스크롤 칸)에서도 같다', () => {
  assert.equal(autoScrollSpeed(200, 200, 700), -MAX_SPEED)
  assert.equal(autoScrollSpeed(450, 200, 700), 0)
})
