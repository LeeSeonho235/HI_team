import test from 'node:test'
import assert from 'node:assert/strict'
import { blockedSeek, dueQuestion, gateActive, grow, percentOf, reportRows, scoreOf, shouldReport, statusLine } from './learning.js'

test('필수 강의: 처음 볼 때만, 편집자는 미리보기일 때만 막는다', () => {
  assert.equal(gateActive({ required: true, completed: false, editor: false }), true)
  assert.equal(gateActive({ required: true, completed: true, editor: false }), false)
  assert.equal(gateActive({ required: true, completed: false, editor: true }), false)
  assert.equal(gateActive({ required: true, completed: false, editor: true, preview: true }), true)
  assert.equal(gateActive({ required: false, completed: false, editor: false }), false)
})

test('본 곳보다 앞으로는 못 가고 뒤로는 간다', () => {
  assert.equal(blockedSeek(80, 30, true), 30)
  assert.equal(blockedSeek(30.5, 30, true), null) // 1초 오차는 둔다
  assert.equal(blockedSeek(10, 30, true), null)
  assert.equal(blockedSeek(80, 30, false), null)
})

test('재생으로만 본 곳이 늘어난다', () => {
  assert.equal(grow(10, 10, 10.25), 10.25)
  assert.equal(grow(10, 10, 60), 10) // 크게 뛰면 건너뛰기
  assert.equal(grow(30, 5, 5.25), 30) // 뒤에서 다시 보기는 그대로
  assert.equal(grow(10, 11, 10.5), 10) // 뒤로 감기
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
