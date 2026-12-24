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

// ---------------------------------------------------------------- 시청자 명단 (수강 현황 안. 로그인이 켜진 서버만: 수강 현황 응답에 viewers 가 있을 때)
// 서버: server/api/learning.py (normalize_email 과 같은 규칙, 예시는 shared/viewer_email_cases.json 을 두 쪽 테스트가 같이 읽는다)
// 명단은 확인용이다: 명단에 있다고 볼 수 있게 되거나 없다고 막히지 않는다 (볼 수 있는지는 공개 범위로만)
export const VIEWERS_MAX = 200
export const COPY_SEPARATOR = '; ' // 메일 받는 사람 칸에 붙여 넣는다 (예전 Outlook 은 세미콜론으로만 나눈다)
export const SHOWN_INVALID = 10
export const PRIVATE_NOTICE = '지금은 시청자가 볼 수 없어요. 링크 공개로 바꿔 주세요'
export const EMAIL_MATCH_HINT = '명단의 이메일과 로그인한 이메일이 같아야 확인돼요'
export const NO_LIST_HINT = '시청자 명단을 등록하면 아직 안 본 사람을 볼 수 있어요'
export const STATUS_TEXT = { not_yet: '아직 안 봄', watching: '보는 중', done: '완료' }
export const TAG_TEXT = { owner: '만든 사람(미리 보기)', me: '나(미리 보기)' }
const STATUS_RANK = { not_yet: 0, watching: 1, done: 2 }
const EMAIL_LOCAL_RE = /^[a-z0-9_%+-]+(?:\.[a-z0-9_%+-]+)*$/
const EMAIL_DOMAIN_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/
const EDGE_SPACE_RE = /^[ \t\r\n\f\v]+|[ \t\r\n\f\v]+$/g // ASCII 공백만 (서버의 strip 과 같게)
const NOT_PRINTABLE_ASCII = /[^ -~]/

// 이메일 하나를 정리한다 (앞뒤 공백, 소문자). 틀리면 null: ASCII 만, 254자 이하, 앞부분 64자 이하, 도메인에 점 하나 이상
export function normalizeEmail(raw) {
  if (typeof raw !== 'string') return null
  const t = raw.replace(EDGE_SPACE_RE, '')
  if (NOT_PRINTABLE_ASCII.test(t)) return null
  const e = t.toLowerCase()
  const at = e.indexOf('@')
  if (at < 0 || e.length > 254) return null
  const local = e.slice(0, at)
  const domain = e.slice(at + 1)
  if (local.length < 1 || local.length > 64) return null
  return EMAIL_LOCAL_RE.test(local) && EMAIL_DOMAIN_RE.test(domain) ? e : null
}

// 줄바꿈·쉼표·세미콜론으로 조각을 나눈다. 따옴표 안의 쉼표("Hong, Gildong")에서는 나누지 않는다 (따옴표는 줄을 넘지 않는다)
function splitChunks(text) {
  const chunks = []
  let cur = ''
  let quoted = false
  for (const ch of text) {
    if (ch === '\n' || ch === '\r') {
      chunks.push(cur)
      cur = ''
      quoted = false
    } else if (!quoted && (ch === ',' || ch === ';')) {
      chunks.push(cur)
      cur = ''
    } else {
      if (ch === '"') quoted = !quoted
      cur += ch
    }
  }
  chunks.push(cur)
  return chunks
}

const cleanCandidate = (w) => w.trim().replace(/^mailto:/i, '').replace(/^[([{'"<]+/, '').replace(/[)\]}'">.,;]+$/, '')

// 붙여 넣은 글 → {emails: 정리한 이메일 (처음 나온 순서, 중복 없음), invalid: 틀린 것 (붙여 넣은 글 그대로, 중복 없음)}
// "홍길동 <a@b.com>", "Hong" <a@b.com>, mailto:, 괄호를 받는다. 이메일이 있는 조각의 다른 낱말은 이름으로 보고 넘기고,
// 이메일이 하나도 없는 조각(홍길동, abc)과 규칙에 맞지 않는 이메일(a@b)은 invalid 로 알려 준다 (말없이 버리지 않는다)
export function parseViewerText(text) {
  const emails = []
  const invalid = []
  const seen = new Set()
  const bad = new Set()
  const addBad = (t) => { if (t && !bad.has(t)) { bad.add(t); invalid.push(t) } }
  const candidate = (raw) => {
    const e = normalizeEmail(cleanCandidate(raw))
    if (!e) addBad(raw.trim())
    else if (!seen.has(e)) { seen.add(e); emails.push(e) }
  }
  for (const chunk of splitChunks(String(text || ''))) {
    let found = false
    const rest = chunk.replace(/"[^"]*"/g, ' ').replace(/<([^<>]*)>/g, (_, inner) => { found = true; candidate(inner); return ' ' })
    for (const w of rest.split(/\s+/)) {
      if (w.includes('@')) { found = true; candidate(w) }
    }
    if (!found) addBad(chunk.trim())
  }
  return { emails, invalid }
}

// [명단에 넣기] 전에: 새로 넣을 것, 이미 있는 수, 틀린 것, 남은 자리, 넘치는지 (넘치면 하나도 넣지 않는다)
export function planAdd(existing, parsed) {
  const have = new Set(existing || [])
  const fresh = parsed.emails.filter((e) => !have.has(e))
  const room = Math.max(0, VIEWERS_MAX - have.size)
  return { fresh, already: parsed.emails.length - fresh.length, invalid: parsed.invalid, room, over: fresh.length > room }
}

// 붙여 넣는 동안 보이는 한 줄: "새로 넣을 이메일 12개 · 이미 명단에 있음 2개 · 이메일이 아닌 것 1개"
export function addPreviewText(plan) {
  const parts = []
  if (plan.fresh.length) parts.push(`새로 넣을 이메일 ${plan.fresh.length}개`)
  if (plan.already) parts.push(`이미 명단에 있음 ${plan.already}개`)
  if (plan.invalid.length) parts.push(`이메일이 아닌 것 ${plan.invalid.length}개`)
  return parts.join(' · ')
}

export const overText = (plan, count) => (plan.room > 0
  ? `명단은 ${VIEWERS_MAX}명까지예요. 지금 ${count}명이라 ${plan.room}명까지 더 넣을 수 있어요`
  : `명단은 ${VIEWERS_MAX}명까지예요. 지금 꽉 차서 더 넣을 수 없어요`)

const shownInvalid = (invalid) => invalid.slice(0, SHOWN_INVALID).join(', ') + (invalid.length > SHOWN_INVALID ? ` 외 ${invalid.length - SHOWN_INVALID}개` : '')

// [명단에 넣기] 뒤: 넣지 않은 것 (칸에 남겨 둔다)
export const invalidText = (invalid) => (invalid && invalid.length ? `이메일이 아닌 ${invalid.length}개는 넣지 않았어요: ${shownInvalid(invalid)}` : '')

// 붙여 넣는 동안: 어떤 것이 이메일이 아닌지
export const invalidListText = (invalid) => (invalid && invalid.length ? `이메일이 아닌 것: ${shownInvalid(invalid)}` : '')

// 서버 응답 {added, existing} → "3명을 명단에 넣었어요 (이미 있던 2명은 그대로예요)"
export function addedText({ added, existing }) {
  const head = added > 0 ? `${added}명을 명단에 넣었어요` : '새로 넣은 사람이 없어요'
  return existing > 0 ? `${head} (이미 있던 ${existing}명은 그대로예요)` : head
}

export const removedText = (email) => `명단에서 뺐어요: ${email}. 수강 기록은 그대로예요`

// [빼기] 뒤 안내의 [되돌리기]를 눌러 다시 넣었을 때
export const restoredText = (email) => `명단에 다시 넣었어요: ${email}`

// 넣기·빼기 결과 안내 (화면 아래쪽에 붙는다): 보통은 MSG_MS 뒤에, [되돌리기]가 있으면 UNDO_MS 뒤에 사라진다. 오류는 닫거나 다음 동작을 할 때까지 남는다
export const MSG_MS = 5000
export const UNDO_MS = 8000

// 안내를 ms 뒤에 닫는다 (onHide). 마우스를 올렸거나 초점이 안에 있는 동안(hold('hover'|'focus', true))은 닫지 않고,
// 둘 다 떠나면 ms 를 처음부터 다시 센다. show 는 새 안내마다 부른다 (전 안내 칸은 사라졌으므로 붙잡힌 것을 푼다). stop 은 타이머만 멈춘다
export function makeAutoHide(onHide, timers = globalThis) {
  let timer = null
  let ms = 0
  const holds = new Set()
  const cancel = () => {
    if (timer !== null) timers.clearTimeout(timer)
    timer = null
  }
  const start = () => {
    cancel()
    if (ms > 0 && holds.size === 0) timer = timers.setTimeout(() => { timer = null; onHide() }, ms)
  }
  return {
    show(nextMs) {
      ms = nextMs
      holds.clear()
      start()
    },
    hold(kind, on) {
      if (on) {
        holds.add(kind)
        cancel()
      } else if (holds.delete(kind)) start()
    },
    stop() {
      ms = 0
      holds.clear()
      cancel()
    },
  }
}

const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0)

// 명단과 이 강의의 기록(report.lectures[i])을 맞춘다.
// listed: 명단의 사람 (아직 안 봄 → 보는 중 → 완료, 같은 상태는 이메일 순), others: 명단 외에 본 사람 (만든 사람·나의 미리 보기 기록은 맨 아래, tag)
// 상태: 완료 = 서버의 completed_at (끝까지 보고 문제에 모두 답함), 보는 중 = 기록이 있음, 아직 안 봄 = 기록이 없음. summary 는 명단 사람만 센다
export function viewerReport(viewers, lecture, { owner = '', me = '' } = {}) {
  const users = lecture && Array.isArray(lecture.users) ? lecture.users : []
  const recs = new Map(users.map((u) => [String(u.user).toLowerCase(), u]))
  const q = lecture ? lecture.questions : 0
  const cells = (u) => (u
    ? { progress: `${Math.round((u.progress || 0) * 100)}%`, score: q > 0 ? `${u.correct}/${q}` : '-', updated: u.updated_at ? shortTime(u.updated_at) : '-' }
    : { progress: '-', score: '-', updated: '-' })
  const statusOf = (u) => (!u ? 'not_yet' : u.completed_at ? 'done' : 'watching')
  const list = [...new Set((viewers || []).map((v) => String(v).toLowerCase()))]
  const listed = list.map((user) => ({ user, status: statusOf(recs.get(user)), ...cells(recs.get(user)) }))
    .sort((a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status] || cmp(a.user, b.user))
  const inList = new Set(list)
  const ownerKey = String(owner || '').toLowerCase()
  const meKey = String(me || '').toLowerCase()
  const others = [...recs.entries()].filter(([user]) => !inList.has(user))
    .map(([user, u]) => ({ user, status: statusOf(u), ...cells(u), tag: user === ownerKey ? 'owner' : user === meKey ? 'me' : '' }))
    .sort((a, b) => Number(Boolean(a.tag)) - Number(Boolean(b.tag)) || cmp(a.user, b.user))
  const count = (s) => listed.filter((r) => r.status === s).length
  return { listed, others, summary: { total: listed.length, done: count('done'), watching: count('watching'), notYet: count('not_yet') } }
}

// 명단 외 칸의 제목: "명단 외 2명" (만든 사람·나의 미리 보기 기록은 세지 않는다. 그 줄은 그대로 맨 아래에 보인다).
// 미리 보기 기록만 있으면 "미리 보기 기록", 명단 외가 없으면 빈 글
export const PREVIEW_ONLY_TITLE = '미리 보기 기록'
export function othersTitle(others) {
  if (!others || !others.length) return ''
  const n = others.filter((r) => !r.tag).length
  return n > 0 ? `명단 외 ${n}명` : PREVIEW_ONLY_TITLE
}

// "전체 20명 · 완료 12명 · 보는 중 3명 · 아직 안 봄 5명" (강의가 여럿이면 "· 2강 기준")
export function viewerSummary({ total, done, watching, notYet }, n = 1, lectureCount = 1) {
  const head = `전체 ${total}명 · 완료 ${done}명 · 보는 중 ${watching}명 · 아직 안 봄 ${notYet}명`
  return lectureCount > 1 ? `${head} · ${n}강 기준` : head
}

// [안 본 사람 이메일 복사] 에 넣을 글 (안 본 사람이 없으면 빈 글)
export const notYetText = (listed) => (listed || []).filter((r) => r.status === 'not_yet').map((r) => r.user).join(COPY_SEPARATOR)

// 나만 보기인데 명단이 있으면 경고 (전체 공개·링크 공개는 없음. 로그인이 꺼진 서버는 visibility 가 없다)
export const viewerNotice = (visibility, count) => (visibility === 'private' && count > 0 ? PRIVATE_NOTICE : '')
