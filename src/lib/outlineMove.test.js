import test from 'node:test'
import assert from 'node:assert/strict'
import { move, moveTo, dropSlot, slotToIndex } from './outlineEdit.js'

const L = ['a', 'b', 'c', 'd']

test('맨 앞 → 맨 뒤', () => assert.deepEqual(moveTo(L, 0, 3), ['b', 'c', 'd', 'a']))
test('맨 뒤 → 맨 앞', () => assert.deepEqual(moveTo(L, 3, 0), ['d', 'a', 'b', 'c']))
test('같은 자리면 그대로', () => assert.equal(moveTo(L, 2, 2), L))
test('범위 밖이면 그대로', () => {
  assert.equal(moveTo(L, -1, 2), L)
  assert.equal(moveTo(L, 1, 4), L)
  assert.equal(moveTo(L, 9, 0), L)
  assert.equal(moveTo(L, 1.5, 0), L)
})
test('원래 목록은 바뀌지 않는다', () => {
  moveTo(L, 0, 3)
  assert.deepEqual(L, ['a', 'b', 'c', 'd'])
})
test('화살표 move 는 바로 옆과 바꾼다 (moveTo 와 같은 결과)', () => {
  assert.deepEqual(move(L, 1, -1), ['b', 'a', 'c', 'd'])
  assert.deepEqual(move(L, 1, 1), ['a', 'c', 'b', 'd'])
  assert.equal(move(L, 0, -1), L)
  assert.equal(move(L, 3, 1), L)
})
test('dropSlot / slotToIndex', () => {
  const mids = [10, 30, 50]
  assert.equal(dropSlot(mids, 0), 0)
  assert.equal(dropSlot(mids, 40), 2)
  assert.equal(dropSlot(mids, 99), 3)
  assert.equal(slotToIndex(0, 3), 2) // 맨 앞 카드를 맨 끝 틈에 → 마지막 자리
  assert.equal(slotToIndex(2, 0), 0)
  assert.equal(slotToIndex(1, 1), 1) // 바로 앞 틈 = 같은 자리
  assert.equal(slotToIndex(1, 2), 1) // 바로 뒤 틈 = 같은 자리
})
