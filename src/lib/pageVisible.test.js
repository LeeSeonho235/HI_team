// 실행: node --test src/lib/pageVisible.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { onPageVisible } from './pageVisible.js'

function fakeDoc() {
  const doc = new EventTarget()
  doc.visibilityState = 'visible'
  doc.flip = (state) => { doc.visibilityState = state; doc.dispatchEvent(new Event('visibilitychange')) }
  return doc
}

test('onPageVisible: 다시 보일 때만 부르고, 끄면 더 부르지 않는다', () => {
  const doc = fakeDoc()
  let n = 0
  const off = onPageVisible(() => { n += 1 }, doc)
  doc.flip('hidden')
  assert.equal(n, 0)
  doc.flip('visible')
  assert.equal(n, 1)
  off()
  doc.flip('hidden')
  doc.flip('visible')
  assert.equal(n, 1)
})

test('onPageVisible: document 가 없으면(서버·테스트) 아무것도 하지 않는다', () => {
  const off = onPageVisible(() => { throw new Error('불리면 안 돼요') }, null)
  off()
})
