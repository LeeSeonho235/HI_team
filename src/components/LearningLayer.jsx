import { useCallback, useEffect, useRef, useState } from 'react'
import { answerQuiz, getLearn, getLearningReport, reportWatch, setLearning } from '../api'
import { errorText } from '../lib/format'
import {
  LOAD_RETRY_MS, SEEK_TOLERANCE, blockedSeek, dueQuestion, gateActive, makeWatch, reportRows, shouldReport, shouldRetryLoad, statusLine,
} from '../lib/learning'
import './Learning.css'

// 수강 기능 (LG CNS 요청): 결과 화면의 영상(VideoPlayer)을 감싸서
// - 필수 강의: 처음 볼 때는 본 곳보다 앞으로 못 간다. <video> 의 seeking·timeupdate 에서 되돌리므로 어떤 방법으로 옮겨도 막힌다
//   본 곳은 실제로 재생한 만큼만 는다 (lib/learning.makeWatch). [10초 앞으로]와 1배속보다 빠른 재생도 막는다 (ratechange, VideoPlayer 의 locked)
// - 확인 문제: 장면이 끝나면 멈추고 문제를 띄운다. 답은 서버가 채점하고 첫 답만 점수에 남는다
// - 수강 기록: 본 곳을 10초마다(멈춤·끝은 바로) 서버에 보낸다
// - 만든 사람·관리자: 영상 아래에 수강 설정 [필수 강의] [확인 문제] [학습자 화면으로 보기] [수강 현황]
// <video> 이벤트는 거품이 일지 않지만 감싸는 칸에서 capture 로 받으면 영상이 새로 만들어져도(videoKey) 그대로 받는다.
// children 은 함수: 재생바에 넘길 값 {locked, onBlocked, closeFull, overlay} 을 받아 VideoPlayer 를 돌려준다 (안내는 전체 화면에서도 보이게 영상 안에 띄운다).
// 문제가 떠 있는 동안 영상 위를 덮어 재생바를 누를 수 없고, 전체 화면이면 빠져나온다 (문제 칸은 전체 화면 밖에 있다).
const NOTICE_MS = 2500
const SKIP_TEXT = '필수 강의는 처음 볼 때 앞으로 건너뛸 수 없어요'
const RATE_TEXT = '필수 강의는 처음 볼 때 보통 속도까지만 볼 수 있어요'

export default function LearningLayer({ jobId, lecture, chapters, children }) {
  const n = lecture.n
  const wrap = useRef(null)
  const [data, setData] = useState(null) // GET .../learn: {learning, questions, record, can_edit}
  const [loadError, setLoadError] = useState('')
  const [preview, setPreview] = useState(false) // 만든 사람이 학습자 화면으로 볼 때
  const [question, setQuestion] = useState(null) // 지금 띄운 문제
  const [feedback, setFeedback] = useState(null) // {correct, answer, explain}
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const [panelError, setPanelError] = useState('')
  const [reportData, setReportData] = useState(null)
  const [reportOpen, setReportOpen] = useState(false)
  const watchRef = useRef(null) // 어디까지 봤는지
  if (!watchRef.current) watchRef.current = makeWatch()
  const watch = watchRef.current
  const sentRef = useRef({ at: 0, sent: 0 })
  const fromRef = useRef(0)
  const noticeTimer = useRef(null)

  const loadTimer = useRef(null)
  const load = useCallback((tries = 0) => {
    clearTimeout(loadTimer.current)
    getLearn(jobId, n).then((b) => {
      watch.atLeast(b.record.max_sec)
      sentRef.current.sent = Math.max(sentRef.current.sent, b.record.max_sec || 0)
      setData(b)
      setLoadError('')
    }).catch((e) => {
      setLoadError(errorText(e.code))
      if (shouldRetryLoad(e.status, tries)) loadTimer.current = setTimeout(() => load(tries + 1), LOAD_RETRY_MS[tries]) // 필수 강의인지 모르는 동안은 막을 수 없다
    })
  }, [jobId, n, watch])
  useEffect(() => {
    load()
    return () => clearTimeout(loadTimer.current)
  }, [load])
  useEffect(() => () => clearTimeout(noticeTimer.current), [])

  const conf = data ? data.learning : { required: false, quiz: false }
  const editor = Boolean(data && data.can_edit)
  const learner = !editor || preview // 학습자처럼 동작 (문제를 띄우고 기록을 보낸다)
  const record = data ? data.record : null
  const answers = (record && record.answers) || {}
  const questions = (data && data.questions) || []
  const gate = gateActive({ required: conf.required, completed: Boolean(record && record.completed_at), editor, preview })
  const quizOn = conf.quiz && learner && questions.length > 0

  // 이벤트 처리기는 최신 값을 ref 로 읽는다 (리스너를 다시 달지 않게)
  const live = useRef({})
  live.current = { gate, quizOn, learner, questions, answers, question }

  const send = useCallback((force) => {
    const s = sentRef.current
    const now = Date.now()
    if (!live.current.learner || !shouldReport({ lastAt: s.at, now, lastSent: s.sent, maxSec: watch.max, force })) return
    s.at = now
    s.sent = watch.max
    reportWatch(jobId, n, Math.round(watch.max * 100) / 100)
      .then((b) => setData((d) => (d ? { ...d, record: b.record } : d)))
      .catch(() => { s.sent = 0 }) // 다음 기회에 다시
  }, [jobId, n, watch])

  const flash = useCallback((text) => {
    setNotice(text)
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setNotice(''), NOTICE_MS)
  }, [])

  // 본 곳보다 앞이면 되돌린다. slack 만큼은 두고, 많이 앞섰을 때만 안내를 띄운다. 되돌렸으면 true
  const hold = useCallback((v, slack) => {
    const t = v.currentTime
    const back = blockedSeek(t, watch.max, live.current.gate, slack)
    if (back === null) return false
    watch.reset()
    v.currentTime = back
    if (t > back + SEEK_TOLERANCE) flash(SKIP_TEXT)
    return true
  }, [watch, flash])

  const ask = useCallback((video, q) => {
    video.pause()
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {})
    setFeedback(null)
    setQuestion(q)
  }, [])

  useEffect(() => {
    const el = wrap.current
    if (!el) return undefined
    const isVideo = (e) => e.target instanceof HTMLMediaElement
    const onTime = (e) => {
      if (!isVideo(e)) return
      const v = e.target
      const t = v.currentTime
      if (v.seeking) watch.reset()
      else {
        watch.time(t, performance.now(), v.playbackRate)
        if (hold(v, SEEK_TOLERANCE)) return // seeking 을 거치지 않고 앞에 와 있던 경우 (수강 정보를 받기 전에 옮긴 것 등)
      }
      send(false)
      const L = live.current
      if (L.quizOn && !L.question) {
        const q = dueQuestion(L.questions, L.answers, t, false, fromRef.current)
        if (q) ask(v, q)
      }
    }
    const onSeeking = (e) => {
      if (!isVideo(e)) return
      watch.reset()
      hold(e.target)
    }
    // 배속 메뉴·단축키 말고 브라우저 메뉴로 바꿔도
    const onRate = (e) => {
      if (!isVideo(e) || !live.current.gate || e.target.playbackRate <= 1) return
      e.target.playbackRate = 1
      flash(RATE_TEXT)
    }
    const onPlay = (e) => { if (isVideo(e) && live.current.question) e.target.pause() } // 문제를 풀기 전에는 재생하지 않는다
    const onPause = (e) => { if (isVideo(e)) send(true) }
    const onEnded = (e) => {
      if (!isVideo(e)) return
      watch.ended(e.target.duration)
      if (hold(e.target, SEEK_TOLERANCE)) return
      send(true)
      const L = live.current
      if (L.quizOn && !L.question) {
        const q = dueQuestion(L.questions, L.answers, e.target.currentTime, true, fromRef.current)
        if (q) ask(e.target, q)
      }
    }
    const onEmptied = (e) => { if (isVideo(e)) watch.reset() }
    const pairs = [['timeupdate', onTime], ['seeking', onSeeking], ['ratechange', onRate], ['play', onPlay], ['pause', onPause], ['ended', onEnded], ['emptied', onEmptied]]
    for (const [k, f] of pairs) el.addEventListener(k, f, true)
    const onHide = () => { if (document.visibilityState === 'hidden') send(true) }
    document.addEventListener('visibilitychange', onHide)
    return () => {
      for (const [k, f] of pairs) el.removeEventListener(k, f, true)
      document.removeEventListener('visibilitychange', onHide)
      send(true)
    }
  }, [send, ask, hold, flash, watch])

  const video = () => (wrap.current ? wrap.current.querySelector('video') : null)

  // 막기가 켜지는 순간(수강 정보를 받음, [학습자 화면으로 보기], [필수 강의] 켜기) 이미 본 곳보다 앞에 있으면 되돌린다
  useEffect(() => {
    const v = gate && wrap.current ? wrap.current.querySelector('video') : null
    if (v) hold(v, SEEK_TOLERANCE)
  }, [gate, hold])

  async function choose(i) {
    if (!question || busy || feedback) return
    setBusy(true)
    try {
      const r = await answerQuiz(jobId, n, question.id, i)
      setFeedback({ ...r, choice: i })
      setData((d) => (d ? { ...d, record: r.record } : d))
    } catch (e) {
      flash(errorText(e.code))
    } finally {
      setBusy(false)
    }
  }

  function close(rewatch) {
    const v = video()
    const q = question
    setQuestion(null)
    setFeedback(null)
    if (!v) return
    if (rewatch && chapters && chapters[q.scene - 1]) {
      v.currentTime = chapters[q.scene - 1].start // 본 곳보다 뒤라 필수 강의여도 막히지 않는다
    }
    v.play().catch(() => {})
  }

  async function change(key) {
    setSaving(true)
    setPanelError('')
    try {
      const r = await setLearning(jobId, { [key]: !conf[key] })
      setData((d) => (d ? { ...d, learning: r.learning } : d))
      if (key === 'quiz' && r.learning.quiz) load() // 새로 만든 문제를 받는다
    } catch (e) {
      setPanelError(errorText(e.code))
    } finally {
      setSaving(false)
    }
  }

  function togglePreview() {
    const v = video()
    // 지금 위치부터 학습자처럼 (지나온 문제는 띄우지 않는다). 필수 강의를 아직 다 안 봤으면 학습자와 똑같이 실제로 본 곳까지만 (위 효과가 되돌린다)
    const willGate = gateActive({ required: conf.required, completed: Boolean(record && record.completed_at), editor, preview: true })
    const at = v ? v.currentTime : 0
    fromRef.current = preview ? 0 : willGate ? Math.min(at, watch.max) : at
    if (!preview && !willGate) watch.atLeast(at)
    setPreview(!preview)
    setQuestion(null)
    setFeedback(null)
  }

  async function openReport() {
    if (reportOpen) { setReportOpen(false); return }
    setReportOpen(true)
    setPanelError('')
    try {
      setReportData(await getLearningReport(jobId))
    } catch (e) {
      setPanelError(errorText(e.code))
    }
  }

  const blocked = (what) => flash(what === 'rate' ? RATE_TEXT : SKIP_TEXT)
  const total = questions.length
  const status = learner && (conf.required || conf.quiz) ? statusLine(conf, record, total) : ''
  const idx = question ? questions.findIndex((q) => q.id === question.id) + 1 : 0
  const reportLecture = reportData && reportData.lectures.find((l) => l.n === n)
  const rows = reportRows(reportLecture)

  return (
    <div className="learning">
      <div className="learning-stage" ref={wrap}>
        {children({
          locked: gate, onBlocked: blocked, closeFull: Boolean(question),
          overlay: notice ? <div className="learning-notice" role="status">{notice}</div> : null,
        })}
        {question && (
          <div className="learning-quiz" role="dialog" aria-modal="true" aria-labelledby="learning-quiz-q">
            <div className="learning-quiz-card">
              <p className="learning-quiz-head">확인 문제 {idx}/{total}</p>
              <h3 id="learning-quiz-q" className="learning-quiz-q">{question.question}</h3>
              <div className="learning-quiz-choices">
                {question.choices.map((c, i) => {
                  const mark = feedback ? (i === feedback.answer ? 'is-right' : i === feedback.choice ? 'is-wrong' : '') : ''
                  return (
                    <button key={c} type="button" className={`learning-choice ${mark}`} disabled={busy || Boolean(feedback)} onClick={() => choose(i)}>
                      <span className="learning-choice-n" aria-hidden="true">{i + 1}</span>{c}
                    </button>
                  )
                })}
              </div>
              {feedback && (
                <div className="learning-quiz-result" role="status" ref={(el) => el && el.scrollIntoView({ block: 'nearest' })}>
                  <p className={feedback.correct ? 'learning-ok' : 'learning-ng'}>{feedback.correct ? '맞았어요' : `아쉬워요. 정답은 ‘${question.choices[feedback.answer]}’예요`}</p>
                  {feedback.explain && <p className="muted">{feedback.explain}</p>}
                  <div className="row learning-quiz-actions">
                    {!feedback.correct && <button type="button" onClick={() => close(true)}>장면 다시 보기</button>}
                    <button type="button" className="primary" onClick={() => close(false)}>계속 보기</button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      {status && <p className="learning-status muted">{preview ? '학습자 화면 · ' : ''}{status}</p>}
      {loadError && editor && <p className="error-text" role="alert">수강 정보를 받지 못했어요. {loadError}</p>}
      {editor && (
        <div className="learning-panel" role="group" aria-label="수강 설정">
          <span className="learning-panel-title">수강 설정</span>
          <button type="button" className="chip" aria-pressed={conf.required} disabled={saving} onClick={() => change('required')}
            title="켜면 수강자가 처음 볼 때 앞으로 건너뛸 수 없어요">
            {conf.required && <span aria-hidden="true">✓ </span>}필수 강의
          </button>
          <button type="button" className="chip" aria-pressed={conf.quiz} disabled={saving} onClick={() => change('quiz')}
            title="켜면 장면이 끝날 때 영상을 멈추고 확인 문제를 내요">
            {conf.quiz && <span aria-hidden="true">✓ </span>}확인 문제
          </button>
          <button type="button" className="chip" aria-pressed={preview} onClick={togglePreview} disabled={!conf.required && !conf.quiz}
            title="수강자에게 보이는 대로 봐요 (내 기록도 남아요)">
            학습자 화면으로 보기
          </button>
          <button type="button" className="chip" aria-pressed={reportOpen} onClick={openReport}>수강 현황</button>
          {conf.quiz && <span className="muted learning-panel-note">확인 문제 {total}개</span>}
        </div>
      )}
      {editor && panelError && <p className="error-text" role="alert">{panelError}</p>}
      {editor && reportOpen && reportData && (
        <div className="learning-report">
          {rows.length === 0 ? <p className="muted">아직 이 강의를 본 사람이 없어요</p> : (
            <table>
              <thead><tr><th scope="col">수강자</th><th scope="col">본 곳</th><th scope="col">확인 문제</th><th scope="col">수강 완료</th><th scope="col">마지막</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.user}><td>{r.user}</td><td>{r.progress}</td><td>{r.score}</td><td>{r.done ? '완료' : '-'}</td><td>{r.updated}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}
