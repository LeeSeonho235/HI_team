// 화면 미리 보기용 가짜 수강 응답 (가짜 모드 VITE_SCENE_EDIT_FAKE=1 의 src/main.jsx #viewer-list-demo, #viewer-list-private-demo, #viewer-list-empty-demo).
// api.js 가 작업 번호가 demo-viewers 로 시작할 때만 부른다. 진짜 규칙은 server/api/learning.py (명단 200명, 틀린 이메일은 bad_viewers + invalid)
// 값은 이 브라우저 탭 안에서만 바뀐다 (새로고침하면 처음으로). 이메일은 모두 example.com 가짜 값이다
import { ApiError } from '../api.js'
import { VIEWERS_MAX, normalizeEmail } from './learning.js'

const DURATION = 232
const QUESTIONS = [55, 110, 160, 215].map((at, i) => ({
  id: `s${i + 2}`, scene: i + 2, at, title: `장면 ${i + 2}`, question: `‘장면 ${i + 2}’에서 설명한 것은 무엇일까요?`, choices: ['보기 하나', '보기 둘', '보기 셋', '보기 넷'],
}))
const DONE = ['kim.minji', 'lee.jiho', 'park.seoyeon', 'choi.yuna', 'jung.hyunwoo', 'kang.doyun', 'yoon.harin', 'jang.siwoo', 'lim.chaewon', 'han.jiwoo',
  'oh.sumin', 'seo.junho']
const WATCHING = [['shin.yerin', 0.63, 2], ['kwon.taeyang', 0.35, 1], ['hwang.dahyun', 0.12, 0]]
const NOT_YET = ['song.minseo', 'jeon.woojin', 'ko.eunji', 'moon.gayeon', 'kim.seoyeon.marketing.planning.team.lead.2026']
const at = (day, hm) => `2026-12-${day}T${hm}:00+09:00`
const mail = (name) => `${name}@${name.length > 30 ? 'subsidiary-company-department.example.co.kr' : 'example.com'}`

function seed(jobId) {
  const users = [
    ...DONE.map((name, i) => ({ user: mail(name), progress: 1, max_sec: DURATION, answered: 4, correct: 2 + (i % 3), completed_at: at(20 + (i % 4), '10:11'), updated_at: at(20 + (i % 4), '10:11') })),
    ...WATCHING.map(([name, p, a]) => ({ user: mail(name), progress: p, max_sec: Math.round(DURATION * p), answered: a, correct: a, completed_at: null, updated_at: at(24, '15:04') })),
    // 명단 외: 아주 긴 이메일 한 명과 보통 한 명, 만든 사람의 [학습자 화면으로 보기] 기록
    { user: 'erin.park@example.com', progress: 0.2, max_sec: 46, answered: 0, correct: 0, completed_at: null, updated_at: at(24, '09:00') },
    { user: 'external.partner.contractor.security.audit@very-long-partner-company-name.example.com', progress: 1, max_sec: DURATION, answered: 4, correct: 4, completed_at: at(23, '18:30'), updated_at: at(23, '18:30') },
    { user: 'me@example.com', progress: 1, max_sec: DURATION, answered: 4, correct: 3, completed_at: at(19, '09:40'), updated_at: at(19, '09:40') },
  ]
  const listed = jobId.endsWith('-empty') ? [] : [...DONE, ...WATCHING.map((w) => w[0]), ...NOT_YET].map(mail)
  return { learning: { required: true, quiz: true }, viewers: [...listed].sort(), users: jobId.endsWith('-empty') ? users.slice(0, 4) : users }
}

const jobs = new Map()
const stateOf = (jobId) => {
  if (!jobs.has(jobId)) jobs.set(jobId, seed(jobId))
  return jobs.get(jobId)
}
const later = (value) => new Promise((ok) => setTimeout(() => ok(value), 300))
const record = () => ({ max_sec: 0, duration: DURATION, answers: {}, completed_at: null })

export const getLearn = (jobId) => later({ learning: stateOf(jobId).learning, questions: QUESTIONS, record: record(), can_edit: true })

export function setLearning(jobId, body) {
  const s = stateOf(jobId)
  s.learning = { ...s.learning, ...body }
  return later({ job_id: jobId, learning: s.learning })
}

export const reportWatch = (jobId, n, position) => later({ record: { ...record(), max_sec: position } })

export function getReport(jobId) {
  const s = stateOf(jobId)
  return later({ learning: s.learning, viewers: [...s.viewers], lectures: [{ n: 1, duration: DURATION, questions: QUESTIONS.length, users: s.users }] })
}

// 서버(change_viewers)와 같은 결과 모양. 틀린 이메일·200명 넘음은 서버와 같은 오류
export function changeViewers(jobId, op) {
  const s = stateOf(jobId)
  if (op.add) {
    const emails = op.add.map(normalizeEmail)
    const invalid = op.add.filter((_, i) => !emails[i])
    if (invalid.length) {
      const err = new ApiError('bad_viewers', 400)
      err.invalid = invalid
      return Promise.reject(err)
    }
    const have = new Set(s.viewers)
    const fresh = [...new Set(emails)].filter((e) => !have.has(e))
    if (have.size + fresh.length > VIEWERS_MAX) return Promise.reject(new ApiError('viewers_too_many', 400))
    s.viewers = [...have, ...fresh].sort()
    return later({ viewers: [...s.viewers], added: fresh.length, existing: new Set(emails).size - fresh.length })
  }
  const email = normalizeEmail(op.remove)
  const removed = s.viewers.includes(email)
  s.viewers = s.viewers.filter((e) => e !== email)
  return later({ viewers: [...s.viewers], removed })
}
