import { test } from 'node:test'
import assert from 'node:assert/strict'
import { browseJobs, cardMeta, madeJobs } from './galleryView.js'

const mine = { job_id: 'a', scope: 'mine', visibility: 'public', owner: 'me@x.com', state: 'done' }
const mineSecret = { job_id: 'b', scope: 'mine', visibility: 'private', owner: 'me@x.com', state: 'done' }
const theirs = { job_id: 'c', scope: 'public', visibility: 'public', owner: 'you@x.com', state: 'done' }
const other = { job_id: 'd', scope: 'other', visibility: 'private', owner: 'z@x.com', state: 'done' }
const example = { job_id: 'e', scope: 'public', visibility: 'private', kind: 'example', state: 'done' }

test('둘러보기: 남의 공개 영상과 예시만, 내 영상은 뺀다', () => {
  const ids = browseJobs([mine, mineSecret, theirs, other, example], true).map((j) => j.job_id)
  assert.deepEqual(ids, ['c', 'e'])
})
test('둘러보기: 남의 공개도 예시도 없으면 빈 목록', () => {
  assert.deepEqual(browseJobs([mine, mineSecret, other], true), [])
  assert.deepEqual(madeJobs(browseJobs([mine], true), 'browse'), [])
})
test('로그인이 꺼진 서버는 그대로', () => {
  const jobs = [{ job_id: 'x' }, mine]
  assert.equal(browseJobs(jobs, false), jobs)
})
test('둘러보기 카드: 공개 배지와 이메일, 예시는 예시 배지', () => {
  assert.deepEqual(cardMeta(theirs, 'browse'), { badge: { text: '🌐 공개', tone: 'public' }, owner: 'you@x.com' })
  assert.deepEqual(cardMeta(example, 'browse'), { badge: { text: '예시', tone: 'example' }, owner: null })
})
test('마이페이지 카드: 공개/나만 보기 배지, 내 이메일은 안 붙인다', () => {
  assert.deepEqual(cardMeta(mine, 'mine'), { badge: { text: '🌐 공개', tone: 'public' }, owner: null })
  assert.deepEqual(cardMeta(mineSecret, 'mine'), { badge: { text: '나만 보기', tone: 'private' }, owner: null })
  assert.equal(cardMeta(other, 'mine').owner, 'z@x.com') // 관리자가 보는 남의 작업
})
test('mode 없음: 예전 동작', () => {
  assert.equal(cardMeta(mineSecret).badge, null)
  assert.equal(cardMeta(mineSecret).owner, null)
  assert.equal(cardMeta(theirs).owner, 'you@x.com')
})
test('madeJobs: 다 만든 것만, 예시는 둘러보기에서만', () => {
  const running = { job_id: 'r', state: 'running' }
  assert.deepEqual(madeJobs([theirs, example, running], 'browse').map((j) => j.job_id), ['c', 'e'])
  assert.deepEqual(madeJobs([theirs, example, running], 'mine').map((j) => j.job_id), ['c'])
})
