import test from 'node:test'
import assert from 'node:assert/strict'
import {
  SEEK_TOLERANCE, blockedSeek, dueQuestion, gateActive, makeWatch, percentOf, reportRows, scoreOf, shouldReport, shouldRetryLoad, statusLine,
} from './learning.js'

test('필수 강의: 처음 볼 때만, 편집자는 미리보기일 때만 막는다', () => {
  assert.equal(gateActive({ required: true, completed: false, editor: false }), true)
  assert.equal(gateActive({ required: true, completed: true, editor: false }), false)
  assert.equal(gateActive({ required: true, completed: false, editor: true }), false)
  assert.equal(gateActive({ required: true, completed: false, editor: true, preview: true }), true)
  assert.equal(gateActive({ required: false, completed: false, editor: false }), false)
})

test('본 곳보다 앞으로는 못 가고 뒤로는 간다', () => {
  assert.equal(blockedSeek(80, 30, true), 30)
  assert.equal(blockedSeek(30.5, 30, true), 30) // 옮길 때는 조금 앞도 되돌린다 (여러 번 나눠 가지 못하게)
  assert.equal(blockedSeek(30.02, 30, true), null) // 되돌린 시각의 아주 작은 오차는 둔다
  assert.equal(blockedSeek(30.4, 30, true, SEEK_TOLERANCE), null) // 재생 중의 시간 오차는 둔다
  assert.equal(blockedSeek(10, 30, true), null)
  assert.equal(blockedSeek(80, 30, false), null)
})

// 재생 화면과 같은 순서로 이벤트를 넣는다 (LearningLayer): 옮기면 seeking → 되돌리기 → timeupdate, 재생은 0.25초마다 timeupdate
function viewer({ gate = true, max = 0 } = {}) {
  const w = makeWatch()
  w.atLeast(max)
  const s = { w, t: 0, now: 0 }
  s.tick = () => {
    w.time(s.t, s.now)
    const back = blockedSeek(s.t, w.max, gate, SEEK_TOLERANCE)
    if (back !== null) { w.reset(); s.t = back }
  }
  s.play = (sec, step = 0.25) => { for (let i = 0; i < Math.round(sec / step); i++) { s.t += step; s.now += step * 1000; s.tick() } }
  s.seek = (t) => {
    s.t = t
    w.reset()
    const back = blockedSeek(t, w.max, gate)
    if (back !== null) s.t = back
    s.tick()
  }
  return s
}

test('재생으로만 본 곳이 늘어난다', () => {
  const s = viewer()
  s.play(10)
  assert.equal(s.w.max, 10)
  s.seek(3)
  s.play(2)
  assert.equal(s.w.max, 10) // 뒤에서 다시 보기는 그대로
  s.seek(80)
  assert.deepEqual([s.t, s.w.max], [10, 10])
  s.play(5)
  assert.equal(s.w.max, 15) // 되돌린 뒤 이어서 보면 다시 는다
})

test('진행바를 천천히 끌거나 조금씩 여러 번 옮겨도 본 곳이 따라가지 않는다', () => {
  const s = viewer()
  s.play(5)
  for (let t = 5; t <= 45; t += 0.6) { s.now += 100; s.seek(t) } // 멈춘 채 0.1초마다 0.6초씩
  assert.deepEqual([s.t, s.w.max], [5, 5])
  for (let i = 0; i < 60; i++) { s.now += 100; s.seek(s.t + 0.4) }
  assert.ok(s.w.max < 5.1)
  const p = viewer()
  for (let i = 0; i < 60; i++) { p.play(0.1, 0.05); p.seek(p.t + 0.6) } // 재생하면서 6초 동안 끌기: 재생한 만큼만
  assert.ok(p.w.max <= 6.1, String(p.w.max))
})

test('화면이 잠깐 멈췄다 와도 재생한 시간은 본 것으로 센다', () => {
  const s = viewer()
  s.play(2)
  s.t += 8; s.now += 8000; s.tick() // 8초 동안 이벤트가 오지 않았다
  assert.deepEqual([s.t, s.w.max], [10, 10])
  s.play(3)
  assert.equal(s.w.max, 13)
})

test('배속: 흐른 시간 x 배속까지 본 것으로, 시계보다 크게 앞서면 아니다', () => {
  const w = makeWatch()
  w.time(0, 0, 2)
  w.time(10, 5000, 2)
  assert.equal(w.max, 10)
  w.time(60, 6000, 2)
  assert.equal(w.max, 10)
})

test('수강 정보를 늦게 받아도 본 곳으로 되돌리고, 막지 않는 강의는 그대로 둔다', () => {
  const s = viewer({ max: 12 })
  s.t = 80 // 막기 전에 옮겨 둔 곳
  s.tick()
  assert.deepEqual([s.t, s.w.max], [12, 12])
  const free = viewer({ gate: false })
  free.seek(80)
  free.play(1)
  assert.deepEqual([free.t, free.w.max], [81, 0]) // 자유롭게 옮기지만 본 것으로 치지는 않는다
})

test('끝: 이어서 본 때만 끝까지 본 것으로', () => {
  const w = makeWatch()
  w.atLeast(5)
  w.ended(120)
  assert.equal(w.max, 5)
  w.atLeast(119.6)
  w.ended(120)
  assert.equal(w.max, 120)
  w.ended(NaN)
  assert.equal(w.max, 120)
})

test('수강 정보는 연결·서버 오류일 때만 세 번까지 다시 묻는다', () => {
  assert.deepEqual([0, 500, 503, 429, 403, 404].map((c) => shouldRetryLoad(c, 0)), [true, true, true, true, false, false])
  assert.deepEqual([shouldRetryLoad(500, 2), shouldRetryLoad(500, 3)], [true, false])
})

test('문제는 시각이 지난, 아직 답하지 않은 첫 문제', () => {
  const qs = [{ id: 's2', at: 20 }, { id: 's3', at: 50 }]
  assert.equal(dueQuestion(qs, {}, 10), null)
  assert.equal(dueQuestion(qs, {}, 20).id, 's2')
  assert.equal(dueQuestion(qs, { s2: { correct: true } }, 60).id, 's3')
  assert.equal(dueQuestion(qs, { s2: {}, s3: {} }, 60), null)
  assert.equal(dueQuestion(qs, { s2: {} }, 40, true).id, 's3') // 끝나면 남은 문제
  assert.equal(dueQuestion(qs, {}, 60, false, 45).id, 's3') // 45초에서 시작했으면 앞 문제는 건너뛴다
})

test('진행률·점수·한 줄 요약', () => {
  assert.equal(percentOf(50, 200), 25)
  assert.equal(percentOf(300, 200), 100)
  assert.deepEqual(scoreOf({ a: { correct: true }, b: { correct: false } }), { answered: 2, correct: 1 })
  const rec = { max_sec: 63, duration: 100, answers: { s2: { correct: true } }, completed_at: null }
  assert.equal(statusLine({ required: true, quiz: true }, rec, 5), '필수 강의 · 63% 봤어요 · 확인 문제 1/5')
  assert.equal(statusLine({ required: false, quiz: false }, { ...rec, completed_at: 'x' }, 0), '다 들었어요')
})

test('수강 현황 줄', () => {
  const rows = reportRows({ questions: 4, users: [{ user: 'a@x.com', progress: 0.5, correct: 3, completed_at: null, updated_at: null }, { user: 'local', progress: 1, correct: 4, completed_at: 't', updated_at: null }] })
  assert.deepEqual(rows.map((r) => [r.user, r.progress, r.score, r.done]), [['a@x.com', '50%', '3/4', false], ['이 브라우저(로그인 없음)', '100%', '4/4', true]])
})

test('보고는 10초마다, 멈춤·끝은 바로 (늘었을 때만)', () => {
  assert.equal(shouldReport({ lastAt: 0, now: 5000, lastSent: 0, maxSec: 5 }), false)
  assert.equal(shouldReport({ lastAt: 0, now: 10000, lastSent: 0, maxSec: 10 }), true)
  assert.equal(shouldReport({ lastAt: 0, now: 1000, lastSent: 0, maxSec: 1, force: true }), true)
  assert.equal(shouldReport({ lastAt: 0, now: 20000, lastSent: 10, maxSec: 10, force: true }), false)
})
