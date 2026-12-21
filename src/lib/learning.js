// 수강 기능의 순수 함수 (React 없음). 서버 규칙: server/api/learning.py, 화면: components/LearningLayer.jsx
// - 필수 강의: 처음 볼 때는 본 곳(maxSec)보다 앞으로 건너뛸 수 없다 (뒤로 돌아가 다시 보기는 된다)
// - 퀴즈: 장면이 끝나는 순간(question.at)에 멈추고 문제를 띄운다. 이미 답한 문제는 다시 띄우지 않는다

export const SEEK_TOLERANCE = 0.5 // 재생 중에는 본 곳보다 이만큼 앞서도 둔다 (시간 오차). 넘으면 되돌리고 안내한다
export const SEEK_SNAP = 0.05 // 사용자가 옮길 때는 이만큼만 둔다 (조금씩 여러 번 옮겨 앞으로 가지 못하게)
export const PLAY_SLACK = 1 // 실제로 흐른 시간 x 배속보다 이만큼 더 나아가도 재생으로 본다
export const LOAD_RETRY_MS = [1000, 3000, 8000] // 수강 정보를 받지 못했을 때 다시 물어보는 간격
export const REPORT_EVERY_MS = 10000

// 건너뛰기를 막을지: 필수 강의이고, 아직 끝까지 보지 않았고, 편집자의 일반 화면이 아닐 때
export const gateActive = ({ required, completed, editor, preview }) => Boolean(required && !completed && (!editor || preview))

// 시각 t 에 있어도 되는지. 막아야 하면 되돌릴 시각(본 곳), 아니면 null. slack: 옮길 때는 SEEK_SNAP, 재생 중에는 SEEK_TOLERANCE
export function blockedSeek(t, maxSec, active, slack = SEEK_SNAP) {
  if (!active || !Number.isFinite(t)) return null
  const limit = Math.max(0, Number(maxSec) || 0)
  return t > limit + slack ? limit : null
}

// 본 곳(max)을 재생으로만 늘린다. 기준점(prev)에서 실제로 흐른 시간 x 배속만큼 나아간 경우만 본 것으로 친다.
// 옮기면(seeking) 기준점을 버리므로 진행바를 천천히 끌어도 본 곳이 따라가지 않고, 화면이 잠깐 멈춰도(흐른 시간이 길다) 본 시간은 그대로 센다.
// at: 밀리초 시계 (performance.now). 이벤트를 받는 곳: components/LearningLayer.jsx
export function makeWatch() {
  let max = 0
  let prev = null
  return {
    get max() { return max },
    // 서버 기록처럼 이미 본 것으로 아는 곳까지
    atLeast(sec) { max = Math.max(max, Number(sec) || 0) },
    // 위치를 옮겼다·영상을 다시 불러온다
    reset() { prev = null },
    time(t, at, rate = 1) {
      if (!Number.isFinite(t)) return
      if (prev && t >= prev.t && prev.t <= max + SEEK_TOLERANCE) {
        const played = (Math.max(0, at - prev.at) / 1000) * Math.max(rate, prev.rate)
        if (t - prev.t <= played + PLAY_SLACK) max = Math.max(max, t)
      }
      prev = { t, at, rate }
    },
    // 끝났다: 끝까지 이어서 본 때만 길이에 맞춘다 (끝으로 옮겨서 끝난 것은 치지 않는다)
    ended(duration) { if (duration > 0 && max >= duration - PLAY_SLACK) max = Math.max(max, duration) },
  }
}

// 수강 정보를 다시 물어볼 만한 실패인가 (연결 끊김, 서버 오류, 잠깐 몰림). 권한 없음·없는 강의는 다시 묻지 않는다
export const shouldRetryLoad = (status, tries) => tries < LOAD_RETRY_MS.length && (!status || status >= 500 || status === 429)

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
