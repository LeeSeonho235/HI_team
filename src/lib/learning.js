// 수강 기능의 순수 함수 (React 없음). 서버 규칙: server/api/learning.py, 화면: components/LearningLayer.jsx
// - 필수 강의: 처음 볼 때는 본 곳(maxSec)보다 앞으로 건너뛸 수 없다 (뒤로 돌아가 다시 보기는 된다)
// - 퀴즈: 장면이 끝나는 순간(question.at)에 멈추고 문제를 띄운다. 이미 답한 문제는 다시 띄우지 않는다

export const SEEK_TOLERANCE = 1 // 본 곳보다 이만큼은 앞으로 가도 둔다 (재생 중 시간 오차)
export const PLAY_STEP_MAX = 2 // 재생으로 늘어났다고 볼 한 번의 시간 차 (이보다 크게 뛰면 건너뛰기라 본 곳을 늘리지 않는다)
export const REPORT_EVERY_MS = 10000

// 건너뛰기를 막을지: 필수 강의이고, 아직 끝까지 보지 않았고, 편집자의 일반 화면이 아닐 때
export const gateActive = ({ required, completed, editor, preview }) => Boolean(required && !completed && (!editor || preview))

// 옮기려는 시각 t 가 허용되는지. 막아야 하면 되돌릴 시각(본 곳), 아니면 null
export function blockedSeek(t, maxSec, active) {
  if (!active || !Number.isFinite(t)) return null
  const limit = Math.max(0, Number(maxSec) || 0)
  return t > limit + SEEK_TOLERANCE ? limit : null
}

// 재생으로 본 곳을 늘린다: 직전 시각에서 조금씩 늘어난 경우만 (건너뛴 시각은 본 것으로 치지 않는다)
export function grow(maxSec, prevT, t) {
  const m = Math.max(0, Number(maxSec) || 0)
  if (!Number.isFinite(t) || !Number.isFinite(prevT)) return m
  if (t >= prevT && t - prevT <= PLAY_STEP_MAX && prevT <= m + SEEK_TOLERANCE) return Math.max(m, t)
  return m
}

// 지금 띄울 문제: 아직 답하지 않았고 시각이 지난 첫 문제. 끝났으면(ended) 남은 문제 중 첫 문제
// fromT: 이 시각 전에 있던 문제는 건너뛴다 (편집자가 진행바로 뒤쪽에서 시작했을 때 지나온 문제를 모두 띄우지 않게). 기본 0
export function dueQuestion(questions, answers, t, ended = false, fromT = 0) {
  const done = answers || {}
  for (const q of questions || []) {
    if (done[q.id]) continue
    if (q.at < fromT - 0.5) continue
    if (ended || t >= q.at) return q
  }
  return null
}

// 진행률 0~100 (정수)
export const percentOf = (maxSec, duration) => (duration > 0 ? Math.min(100, Math.max(0, Math.round((maxSec / duration) * 100))) : 0)

// 점수: 답한 수, 맞힌 수
export function scoreOf(answers) {
  const vals = Object.values(answers || {})
  return { answered: vals.length, correct: vals.filter((v) => v && v.correct).length }
}

// 수강자 한 줄 요약 (재생 화면 아래): "필수 강의 · 63% 봤어요 · 확인 문제 2/5"
export function statusLine({ required, quiz }, record, total) {
  const parts = []
  if (required) parts.push('필수 강의')
  if (record) {
    parts.push(record.completed_at ? '다 들었어요' : `${percentOf(record.max_sec, record.duration)}% 봤어요`)
    if (quiz && total > 0) parts.push(`확인 문제 ${scoreOf(record.answers).answered}/${total}`)
  }
  return parts.join(' · ')
}

// 수강 현황 표의 줄 (서버 report.lectures[i].users)
export function reportRows(lecture) {
  return (lecture && lecture.users ? lecture.users : []).map((u) => ({
    user: u.user === 'local' ? '이 브라우저(로그인 없음)' : u.user,
    progress: `${Math.round((u.progress || 0) * 100)}%`,
    score: lecture.questions > 0 ? `${u.correct}/${lecture.questions}` : '-',
    done: Boolean(u.completed_at),
    updated: u.updated_at ? shortTime(u.updated_at) : '-',
  }))
}

// ISO 시각 → "12/21 15:04" (브라우저 시간대)
export function shortTime(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '-'
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

// 보고를 보낼지: 마지막 보고에서 REPORT_EVERY_MS 가 지났고 본 곳이 늘었을 때 (멈춤·끝·화면 떠남은 force)
export const shouldReport = ({ lastAt, now, lastSent, maxSec, force = false }) => maxSec > lastSent && (force || now - lastAt >= REPORT_EVERY_MS)
