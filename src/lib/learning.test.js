import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  SEEK_TOLERANCE, blockedSeek, dueQuestion, gateActive, makeWatch, percentOf, reportRows, scoreOf, shouldReport, shouldRetryLoad, statusLine,
  PRIVATE_NOTICE, VIEWERS_MAX, addPreviewText, addedText, invalidListText, invalidText, normalizeEmail, notYetText, overText, parseViewerText, planAdd, removedText,
  viewerNotice, viewerReport, viewerSummary, MSG_MS, UNDO_MS, PREVIEW_ONLY_TITLE, makeAutoHide, othersTitle, restoredText,
} from './learning.js'

// 서버(server/tests/test_learning_viewers.py)와 같은 예시 파일
const EMAIL_CASES = JSON.parse(readFileSync(new URL('../../shared/viewer_email_cases.json', import.meta.url), 'utf8'))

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

// ---------------------------------------------------------------- 시청자 명단

test('이메일 정리 규칙은 서버와 같은 예시 파일을 따른다', () => {
  assert.ok(EMAIL_CASES.normalize.length > 20)
  for (const [raw, want] of EMAIL_CASES.normalize) assert.equal(normalizeEmail(raw), want, JSON.stringify(raw))
  assert.equal(normalizeEmail(null), null)
  assert.equal(normalizeEmail(3), null)
})

test('붙여 넣은 글: 줄바꿈·쉼표·세미콜론·공백, 이름 <이메일>, 틀린 것은 붙여 넣은 글 그대로', () => {
  for (const c of EMAIL_CASES.parse) assert.deepEqual(parseViewerText(c.text), { emails: c.emails, invalid: c.invalid }, JSON.stringify(c.text))
  assert.deepEqual(parseViewerText(undefined), { emails: [], invalid: [] })
  assert.deepEqual(parseViewerText('"Kim"\nkim@example.com'), { emails: ['kim@example.com'], invalid: ['"Kim"'] }) // 이름만 있는 줄도 알려 준다
  assert.deepEqual(parseViewerText('"abc, a@example.com, b@example.com'), { emails: ['a@example.com', 'b@example.com'], invalid: [] }) // 닫히지 않은 따옴표
})

test('명단에 넣기 전: 새로·이미·틀림, 200명이 넘으면 하나도 넣지 않는다', () => {
  const plan = planAdd(['a@example.com'], parseViewerText('a@example.com, b@example.com, 홍길동'))
  assert.deepEqual(plan, { fresh: ['b@example.com'], already: 1, invalid: ['홍길동'], room: VIEWERS_MAX - 1, over: false })
  assert.equal(addPreviewText(plan), '새로 넣을 이메일 1개 · 이미 명단에 있음 1개 · 이메일이 아닌 것 1개')
  assert.equal(addPreviewText(planAdd([], parseViewerText(''))), '')
  const full = Array.from({ length: 190 }, (_, i) => `u${i}@example.com`)
  const many = planAdd(full, parseViewerText(Array.from({ length: 11 }, (_, i) => `n${i}@example.com`).join('\n')))
  assert.equal(many.over, true)
  assert.equal(many.room, 10)
  assert.equal(overText(many, 190), '명단은 200명까지예요. 지금 190명이라 10명까지 더 넣을 수 있어요')
  assert.equal(planAdd(full, parseViewerText(full.slice(0, 5).join(','))).over, false) // 이미 있는 사람은 자리를 쓰지 않는다
  const fullList = Array.from({ length: 200 }, (_, i) => `u${i}@example.com`)
  assert.equal(overText(planAdd(fullList, parseViewerText('x@example.com')), 200), '명단은 200명까지예요. 지금 꽉 차서 더 넣을 수 없어요')
})

test('넣기·빼기 안내 글', () => {
  assert.equal(invalidText([]), '')
  assert.equal(invalidText(['홍길동']), '이메일이 아닌 1개는 넣지 않았어요: 홍길동')
  const twelve = Array.from({ length: 12 }, (_, i) => `x${i}`)
  assert.equal(invalidText(twelve), `이메일이 아닌 12개는 넣지 않았어요: ${twelve.slice(0, 10).join(', ')} 외 2개`)
  assert.equal(invalidListText([]), '')
  assert.equal(invalidListText(['홍길동', 'a@b']), '이메일이 아닌 것: 홍길동, a@b')
  assert.equal(invalidListText(twelve), `이메일이 아닌 것: ${twelve.slice(0, 10).join(', ')} 외 2개`)
  assert.equal(addedText({ added: 3, existing: 2 }), '3명을 명단에 넣었어요 (이미 있던 2명은 그대로예요)')
  assert.equal(addedText({ added: 0, existing: 1 }), '새로 넣은 사람이 없어요 (이미 있던 1명은 그대로예요)')
  assert.equal(addedText({ added: 1, existing: 0 }), '1명을 명단에 넣었어요')
  assert.equal(removedText('bob@example.com'), '명단에서 뺐어요: bob@example.com. 수강 기록은 그대로예요')
})

const LECTURE = {
  n: 1, questions: 4,
  users: [
    { user: 'bob@example.com', progress: 0.63, correct: 2, completed_at: null, updated_at: null },
    { user: 'carol@example.com', progress: 1, correct: 4, completed_at: '2026-12-23T01:11:00+00:00', updated_at: null },
    { user: 'erin@example.com', progress: 0.2, correct: 0, completed_at: null, updated_at: null },
    { user: 'me@example.com', progress: 1, correct: 4, completed_at: 't', updated_at: null },
    { user: 'admin@example.com', progress: 0.1, correct: 0, completed_at: null, updated_at: null },
    { user: 'zed@example.com', progress: 0.5, correct: 1, completed_at: null, updated_at: null },
  ],
}

test('수강 현황: 명단 기준 상태와 순서 (아직 안 봄 → 보는 중 → 완료), 명단 외와 미리 보기 표시', () => {
  const v = viewerReport(['carol@example.com', 'dave@example.com', 'BOB@example.com', 'amy@example.com', 'zed@example.com'], LECTURE,
    { owner: 'me@example.com', me: 'admin@example.com' })
  assert.deepEqual(v.listed.map((r) => [r.user, r.status]), [
    ['amy@example.com', 'not_yet'], ['dave@example.com', 'not_yet'], ['bob@example.com', 'watching'], ['zed@example.com', 'watching'], ['carol@example.com', 'done'],
  ])
  assert.deepEqual(v.listed[0], { user: 'amy@example.com', status: 'not_yet', progress: '-', score: '-', updated: '-' })
  assert.deepEqual([v.listed[2].progress, v.listed[2].score], ['63%', '2/4'])
  assert.deepEqual(v.summary, { total: 5, done: 1, watching: 2, notYet: 2 })
  assert.deepEqual(v.others.map((r) => [r.user, r.tag]), [['erin@example.com', ''], ['admin@example.com', 'me'], ['me@example.com', 'owner']])
  assert.equal(viewerSummary(v.summary), '전체 5명 · 완료 1명 · 보는 중 2명 · 아직 안 봄 2명')
  assert.equal(viewerSummary(v.summary, 2, 3), '전체 5명 · 완료 1명 · 보는 중 2명 · 아직 안 봄 2명 · 2강 기준')
  assert.equal(notYetText(v.listed), 'amy@example.com; dave@example.com')
  assert.equal(notYetText(viewerReport(['carol@example.com'], LECTURE).listed), '')
})

test('수강 현황: 만든 사람이 명단에 있으면 다른 사람과 똑같이 세고, 강의 기록이 없으면 모두 아직 안 봄', () => {
  const v = viewerReport(['me@example.com'], LECTURE, { owner: 'me@example.com' })
  assert.deepEqual(v.listed.map((r) => [r.user, r.status]), [['me@example.com', 'done']])
  assert.ok(!v.others.some((r) => r.user === 'me@example.com'))
  const none = viewerReport(['a@example.com', 'b@example.com'], undefined)
  assert.deepEqual(none.summary, { total: 2, done: 0, watching: 0, notYet: 2 })
  assert.deepEqual(none.others, [])
  assert.deepEqual(viewerReport([], LECTURE).summary, { total: 0, done: 0, watching: 0, notYet: 0 })
})

test('완료는 서버의 completed_at 만 본다 (끝까지 봤어도 문제가 남았으면 보는 중)', () => {
  const v = viewerReport(['a@example.com'], { questions: 2, users: [{ user: 'a@example.com', progress: 1, correct: 1, completed_at: null, updated_at: null }] })
  assert.equal(v.listed[0].status, 'watching')
})

test('나만 보기인데 명단이 있을 때만 경고', () => {
  assert.equal(viewerNotice('private', 3), PRIVATE_NOTICE)
  assert.equal(viewerNotice('private', 0), '')
  assert.equal(viewerNotice('link', 3), '')
  assert.equal(viewerNotice('public', 3), '')
  assert.equal(viewerNotice(undefined, 3), '')
})

test('명단 외 제목: 만든 사람·나의 미리 보기 기록은 세지 않고, 미리 보기 기록만 있으면 "미리 보기 기록"', () => {
  const v = viewerReport(['bob@example.com'], LECTURE, { owner: 'me@example.com', me: 'admin@example.com' })
  // 명단 외: carol, erin, zed (세 명) + admin(나)·me(만든 사람) 미리 보기 기록. 줄은 그대로 다섯 줄이고 미리 보기 기록이 맨 아래
  assert.deepEqual(v.others.map((r) => r.user), ['carol@example.com', 'erin@example.com', 'zed@example.com', 'admin@example.com', 'me@example.com'])
  assert.equal(othersTitle(v.others), '명단 외 3명')
  const previewOnly = viewerReport(['bob@example.com', 'carol@example.com', 'erin@example.com', 'zed@example.com'], LECTURE,
    { owner: 'me@example.com', me: 'admin@example.com' })
  assert.deepEqual(previewOnly.others.map((r) => r.tag), ['me', 'owner'])
  assert.equal(othersTitle(previewOnly.others), PREVIEW_ONLY_TITLE)
  assert.equal(PREVIEW_ONLY_TITLE, '미리 보기 기록')
  // 다른 관리자의 미리 보기 기록은 표시가 없으므로 다른 사람처럼 센다
  assert.equal(othersTitle(viewerReport(['bob@example.com', 'carol@example.com', 'erin@example.com', 'zed@example.com'], LECTURE, { owner: 'me@example.com' }).others), '명단 외 1명')
  assert.equal(othersTitle([]), '')
  assert.equal(othersTitle(undefined), '')
})

test('되돌리기 안내 글', () => {
  assert.equal(restoredText('bob@example.com'), '명단에 다시 넣었어요: bob@example.com')
})

// 가짜 타이머: setTimeout 을 부르면 기록만 하고, tick 으로 시간을 보낸다
function fakeTimers() {
  let now = 0
  let seq = 0
  const jobs = new Map()
  return {
    setTimeout(fn, ms) { seq += 1; jobs.set(seq, { fn, at: now + ms }); return seq },
    clearTimeout(id) { jobs.delete(id) },
    tick(ms) {
      now += ms
      for (const [id, j] of jobs) if (j.at <= now) { jobs.delete(id); j.fn() }
    },
    pending: () => jobs.size,
  }
}

test('넣기·빼기 결과 안내는 몇 초 뒤 사라지고, [되돌리기] 안내는 8초', () => {
  assert.equal(MSG_MS, 5000)
  assert.equal(UNDO_MS, 8000)
  const t = fakeTimers()
  let hidden = 0
  const h = makeAutoHide(() => { hidden += 1 }, t)
  h.show(MSG_MS)
  t.tick(MSG_MS - 1)
  assert.equal(hidden, 0)
  t.tick(1)
  assert.equal(hidden, 1)
  h.show(UNDO_MS)
  t.tick(MSG_MS)
  assert.equal(hidden, 1) // 5초로는 사라지지 않는다
  t.tick(UNDO_MS - MSG_MS)
  assert.equal(hidden, 2)
  // 새 안내는 앞 안내의 남은 시간을 이어 쓰지 않는다
  h.show(UNDO_MS)
  t.tick(7000)
  h.show(UNDO_MS)
  t.tick(7000)
  assert.equal(hidden, 2)
  t.tick(1000)
  assert.equal(hidden, 3)
  assert.equal(t.pending(), 0)
})

test('마우스를 올렸거나 [되돌리기]에 초점이 있는 동안은 사라지지 않고, 떠나면 처음부터 다시 센다', () => {
  const t = fakeTimers()
  let hidden = 0
  const h = makeAutoHide(() => { hidden += 1 }, t)
  h.show(UNDO_MS)
  t.tick(7000)
  h.hold('hover', true)
  t.tick(60000)
  assert.equal(hidden, 0)
  h.hold('focus', true)
  h.hold('hover', false) // 초점이 아직 있다
  t.tick(60000)
  assert.equal(hidden, 0)
  h.hold('focus', false)
  t.tick(UNDO_MS - 1)
  assert.equal(hidden, 0)
  t.tick(1)
  assert.equal(hidden, 1)
  // 붙잡지 않은 것을 놓아도 타이머를 다시 만들지 않는다 (사라진 안내가 다시 닫히지 않게)
  h.hold('hover', false)
  assert.equal(t.pending(), 0)
})

test('새 안내는 앞 안내의 마우스·초점을 넘겨받지 않고, stop 은 안내를 닫지 않고 타이머만 멈춘다', () => {
  const t = fakeTimers()
  let hidden = 0
  const h = makeAutoHide(() => { hidden += 1 }, t)
  h.show(UNDO_MS)
  h.hold('hover', true) // 이 안내 칸은 곧 바뀐다 (mouseleave 가 오지 않을 수 있다)
  h.show(MSG_MS)
  t.tick(MSG_MS)
  assert.equal(hidden, 1)
  h.show(MSG_MS)
  h.stop()
  t.tick(60000)
  assert.equal(hidden, 1)
  assert.equal(t.pending(), 0)
  h.hold('focus', true)
  h.hold('focus', false) // stop 뒤에는 시간이 0 이라 다시 세지 않는다
  assert.equal(t.pending(), 0)
})
