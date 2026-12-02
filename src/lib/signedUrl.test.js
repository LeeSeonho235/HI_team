// 실행: node --test src/lib/signedUrl.test.js
import assert from 'node:assert/strict'
import test from 'node:test'
import { expiresSoon, urlExpiry, withFreshLectures } from './signedUrl.js'

const SIG = 'a'.repeat(64)

test('urlExpiry: 서명 주소의 exp, 서명이 없으면 null', () => {
  assert.equal(urlExpiry(`/api/jobs/x/lectures/1/video?exp=1700000000&sig=${SIG}`), 1700000000)
  assert.equal(urlExpiry('/api/jobs/x/lectures/1/video?v=abc-12'), null)
  assert.equal(urlExpiry('/api/jobs/x/lectures/1/video'), null)
  assert.equal(urlExpiry(undefined), null)
})

test('expiresSoon: 만료됐거나 5분 안에 만료되면 새로 받는다', () => {
  const url = `/v?exp=1000&sig=${SIG}`
  assert.equal(expiresSoon(url, 2000), true) // 이미 만료
  assert.equal(expiresSoon(url, 800), true) // 200초 남음
  assert.equal(expiresSoon(url, 100), false) // 900초 남음
  assert.equal(expiresSoon('/v?v=1', 9e9), false) // 서명 없는 주소는 만료가 없다
})

test('withFreshLectures: 강의 목록만 바꾸고 장면은 그대로', () => {
  const scenes = [{ n: 1 }]
  const data = { scenes, lectures: [{ n: 1, video_url: '/old' }], edits: { history: [] } }
  const out = withFreshLectures(data, { scenes: [{ n: 9 }], lectures: [{ n: 1, video_url: '/new' }] })
  assert.equal(out.scenes, scenes)
  assert.equal(out.lectures[0].video_url, '/new')
  assert.equal(out.edits, data.edits)
  assert.equal(withFreshLectures(data, null), data)
  assert.equal(withFreshLectures(data, { editable: false }), data)
})
