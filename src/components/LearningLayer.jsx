import { useCallback, useEffect, useRef, useState } from 'react'
import { answerQuiz, getLearn, getLearningReport, reportWatch, setLearning } from '../api'
import { errorText } from '../lib/format'
import { blockedSeek, dueQuestion, gateActive, grow, reportRows, shouldReport, statusLine } from '../lib/learning'
import './Learning.css'

// 수강 기능 (LG CNS 요청): 결과 화면의 영상(VideoPlayer)을 감싸서
// - 필수 강의: 처음 볼 때는 본 곳보다 앞으로 못 간다 (진행바·건너뛰기·단축키 모두. <video> 의 seeking 을 되돌린다)
// - 확인 문제: 장면이 끝나면 멈추고 문제를 띄운다. 답은 서버가 채점하고 첫 답만 점수에 남는다
// - 수강 기록: 본 곳을 10초마다(멈춤·끝은 바로) 서버에 보낸다
// - 만든 사람·관리자: 영상 아래에 수강 설정 [필수 강의] [확인 문제] [학습자 화면으로 보기] [수강 현황]
// <video> 이벤트는 거품이 일지 않지만 감싸는 칸에서 capture 로 받으면 영상이 새로 만들어져도(videoKey) 그대로 받는다.
// 문제가 떠 있는 동안 영상 위를 덮어 재생바를 누를 수 없고, 전체 화면이면 빠져나온다 (문제 칸은 전체 화면 밖에 있다).
const NOTICE_MS = 2500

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
  const maxRef = useRef(0)
  const prevRef = useRef(null)
  const sentRef = useRef({ at: 0, sent: 0 })
  const fromRef = useRef(0)
  const noticeTimer = useRef(null)

  const load = useCallback(() => {
    getLearn(jobId, n).then((b) => {
      setData(b)
      maxRef.current = Math.max(maxRef.current, b.record.max_sec || 0)
      sentRef.current.sent = Math.max(sentRef.current.sent, b.record.max_sec || 0)
      setLoadError('')
    }).catch((e) => setLoadError(errorText(e.code)))
  }, [jobId, n])
  useEffect(() => { load() }, [load])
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
    if (!live.current.learner || !shouldReport({ lastAt: s.at, now, lastSent: s.sent, maxSec: maxRef.current, force })) return
    s.at = now
    s.sent = maxRef.current
    reportWatch(jobId, n, Math.round(maxRef.current * 100) / 100)
      .then((b) => setData((d) => (d ? { ...d, record: b.record } : d)))
      .catch(() => { s.sent = 0 }) // 다음 기회에 다시
  }, [jobId, n])

  const flash = (text) => {
    setNotice(text)
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setNotice(''), NOTICE_MS)
  }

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
      if (!v.seeking) maxRef.current = grow(maxRef.current, prevRef.current, t)
      prevRef.current = t
      send(false)
      const L = live.current
      if (L.quizOn && !L.question) {
        const q = dueQuestion(L.questions, L.answers, t, false, fromRef.current)
        if (q) ask(v, q)
      }
    }
    const onSeeking = (e) => {
      if (!isVideo(e)) return
      const v = e.target
      const back = blockedSeek(v.currentTime, maxRef.current, live.current.gate)
      if (back !== null) {
        v.currentTime = back
        flash('필수 강의는 처음 볼 때 앞으로 건너뛸 수 없어요')
      }
    }
    const onSeeked = (e) => { if (isVideo(e)) prevRef.current = e.target.currentTime }
    const onPlay = (e) => { if (isVideo(e) && live.current.question) e.target.pause() } // 문제를 풀기 전에는 재생하지 않는다
    const onPause = (e) => { if (isVideo(e)) send(true) }
    const onEnded = (e) => {
      if (!isVideo(e)) return
      maxRef.current = Math.max(maxRef.current, e.target.duration || 0)
      send(true)
      const L = live.current
      if (L.quizOn && !L.question) {
        const q = dueQuestion(L.questions, L.answers, e.target.currentTime, true, fromRef.current)
        if (q) ask(e.target, q)
      }
    }
    const onEmptied = (e) => { if (isVideo(e)) prevRef.current = null }
    const pairs = [['timeupdate', onTime], ['seeking', onSeeking], ['seeked', onSeeked], ['play', onPlay], ['pause', onPause], ['ended', onEnded], ['emptied', onEmptied]]
    for (const [k, f] of pairs) el.addEventListener(k, f, true)
    const onHide = () => { if (document.visibilityState === 'hidden') send(true) }
    document.addEventListener('visibilitychange', onHide)
    return () => {
      for (const [k, f] of pairs) el.removeEventListener(k, f, true)
      document.removeEventListener('visibilitychange', onHide)
      send(true)
    }
  }, [send, ask])

  const video = () => (wrap.current ? wrap.current.querySelector('video') : null)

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
    fromRef.current = !preview && v ? v.currentTime : 0 // 지금 위치부터 학습자처럼 (지나온 문제는 띄우지 않는다)
    if (!preview && v) maxRef.current = Math.max(maxRef.current, v.currentTime)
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

  const total = questions.length
  const status = learner && (conf.required || conf.quiz) ? statusLine(conf, record, total) : ''
  const idx = question ? questions.findIndex((q) => q.id === question.id) + 1 : 0
  const reportLecture = reportData && reportData.lectures.find((l) => l.n === n)
  const rows = reportRows(reportLecture)

  return (
    <div className="learning">
      <div className="learning-stage" ref={wrap}>
        {children}
        {notice && <div className="learning-notice" role="status">{notice}</div>}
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
