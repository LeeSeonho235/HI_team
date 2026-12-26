import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { addViewers, answerQuiz, getLearn, getLearningReport, removeViewer, reportWatch, setLearning } from '../api'
import { sessionEmail } from '../auth'
import { errorText } from '../lib/format'
import {
  EMAIL_MATCH_HINT, LOAD_RETRY_MS, MSG_MS, NO_LIST_HINT, SEEK_TOLERANCE, STATUS_TEXT, TAG_TEXT, UNDO_MS, VIEWERS_MAX, addPreviewText, addedText,
  blockedSeek, dueQuestion, gateActive, invalidListText, invalidText, makeAutoHide, makeWatch, notYetText, othersTitle, overText, parseViewerText,
  planAdd, removedText, reportRows, restoredText, shouldReport, shouldRetryLoad, statusLine, viewerNotice, viewerReport, viewerSummary,
} from '../lib/learning'
import CopyLink from './CopyLink'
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
// 시청자 명단 (로그인이 켜진 서버: 수강 현황 응답에 viewers 가 있을 때만, docs/visibility/README.md "시청자 명단"): [수강 현황] 안에서
// 명단 기준 요약·상태(아직 안 봄 → 보는 중 → 완료)·명단 외, 이메일 붙여 넣기·빼기, [안 본 사람 이메일 복사]. 명단은 확인용이다 (볼 수 있는지는 공개 범위로만).
// visibility: 결과 화면이 지금 고른 공개 범위 (나만 보기인데 명단이 있으면 경고), owner: 만든 사람 이메일 (미리 보기 기록 표시)
// 넣기·빼기 결과와 오류는 수강 현황 칸 안에서 화면 아래쪽에 붙는 안내로 띄운다 (긴 목록 어디에서 눌러도 스크롤 없이 보인다. Learning.css .learning-toast-dock).
// 결과는 MSG_MS 뒤에, [빼기] 뒤의 [되돌리기] 안내는 UNDO_MS 뒤에 사라지고 마우스를 올렸거나 초점이 있는 동안은 남는다. 오류는 [닫기]나 다음 동작까지 남는다
const NOTICE_MS = 2500
const SKIP_TEXT = '필수 강의는 처음 볼 때 앞으로 건너뛸 수 없어요'
const RATE_TEXT = '필수 강의는 처음 볼 때 보통 속도까지만 볼 수 있어요'
const COPY_HINT = '이 브라우저에서는 바로 복사할 수 없어요. 아래 이메일을 길게 눌러(컴퓨터는 Ctrl+C) 복사해 주세요.'

// 표의 칸 하나. 휴대폰 폭에서는 칸 이름(data-label)을 앞에 붙이고, 값이 없으면('-') 숨긴다 (Learning.css)
function Cell({ label, value }) {
  return <td data-label={label} className={value === '-' ? 'is-empty' : undefined}>{value}</td>
}

export default function LearningLayer({ jobId, lecture, chapters, visibility, owner, children }) {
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
  const [pasteOpen, setPasteOpen] = useState(false) // 시청자 명단 붙여 넣기 칸
  const [pasteText, setPasteText] = useState('')
  const [listBusy, setListBusy] = useState(false)
  const [listMsg, setListMsg] = useState(null) // 아래쪽 안내 {id, text, undo: 되돌릴 이메일, focus: 키보드로 뺐으면 [되돌리기]에 초점}
  const [listError, setListError] = useState('')
  const msgSeq = useRef(0)
  const autoHide = useRef(null)
  if (!autoHide.current) autoHide.current = makeAutoHide(() => setListMsg(null))
  const undoRef = useRef(null)
  const reportRef = useRef(null)
  const refocus = useRef('') // 키보드로 [되돌리기]를 누른 뒤 초점을 돌려줄 사람 (그 사람의 [빼기])
  const pasteRef = useRef(null)
  const pasteId = useId()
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
  useEffect(() => () => autoHide.current.stop(), [])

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
    hideMsg()
    setListError('')
    try {
      setReportData(await getLearningReport(jobId))
    } catch (e) {
      setPanelError(errorText(e.code))
    }
  }

  useEffect(() => { if (pasteOpen && pasteRef.current) pasteRef.current.focus() }, [pasteOpen])
  // 키보드로 [빼기]를 눌렀으면 그 버튼이 사라지므로 [되돌리기]로 초점을 옮긴다 (초점이 있는 동안 안내가 남는다)
  useEffect(() => { if (listMsg && listMsg.focus && undoRef.current) undoRef.current.focus() }, [listMsg])
  // 키보드로 [되돌리기]를 눌렀으면 다시 넣은 사람의 [빼기]로 초점을 돌려준다
  useEffect(() => {
    const email = refocus.current
    refocus.current = ''
    if (!email || !reportRef.current) return
    const b = [...reportRef.current.querySelectorAll('button[data-remove]')].find((el) => el.dataset.remove === email)
    if (b) b.focus()
  }, [reportData])

  // 아래쪽 안내: 결과는 MSG_MS, [되돌리기]가 있으면 UNDO_MS 뒤에 사라진다
  function say(text, undo = '', focus = false) {
    msgSeq.current += 1
    setListMsg({ id: msgSeq.current, text, undo, focus })
    autoHide.current.show(undo ? UNDO_MS : MSG_MS)
  }
  function hideMsg() {
    autoHide.current.stop()
    setListMsg(null)
  }

  function openPaste() {
    setPasteOpen(true)
    hideMsg()
    setListError('')
  }

  function closePaste() {
    setPasteOpen(false)
    setPasteText('')
    setListError('')
  }

  // 명단 넣기·빼기: 서버가 돌려준 명단으로 바꾸고, 결과는 아래쪽 안내(role=status), 오류는 role=alert 로 알린다
  async function changeList(work, done) {
    setListBusy(true)
    setListError('')
    hideMsg()
    try {
      const r = await work()
      setReportData((d) => (d ? { ...d, viewers: r.viewers } : d))
      done(r)
    } catch (e) {
      setListError([errorText(e.code), invalidListText(e.invalid)].filter(Boolean).join(' '))
    } finally {
      setListBusy(false)
    }
  }

  const blocked = (what) => flash(what === 'rate' ? RATE_TEXT : SKIP_TEXT)
  const total = questions.length
  const status = learner && (conf.required || conf.quiz) ? statusLine(conf, record, total) : ''
  const idx = question ? questions.findIndex((q) => q.id === question.id) + 1 : 0
  const reportLecture = reportData && reportData.lectures.find((l) => l.n === n)
  const rows = reportRows(reportLecture)
  const hasList = Boolean(reportData && Array.isArray(reportData.viewers)) // 로그인이 켜진 서버만 (꺼진 서버의 화면은 예전과 같다)
  const viewers = hasList ? reportData.viewers : []
  const view = viewers.length ? viewerReport(viewers, reportLecture, { owner, me: sessionEmail() }) : null
  const plan = hasList && pasteOpen ? planAdd(viewers, parseViewerText(pasteText)) : null
  const listNotice = viewerNotice(visibility, viewers.length)
  const copyText = view ? notYetText(view.listed) : ''

  function save() {
    if (!plan || plan.over || !plan.fresh.length) return
    const left = plan.invalid // 틀린 것은 칸에 남겨 고칠 수 있게 한다 (말없이 버리지 않는다)
    const already = plan.already // 이미 명단에 있던 사람은 보내지 않으므로 서버의 existing 에 없다
    changeList(() => addViewers(jobId, plan.fresh), (r) => {
      say([addedText({ added: r.added, existing: r.existing + already }), invalidText(left)].filter(Boolean).join('. '))
      if (left.length) setPasteText(left.join('\n'))
      else closePaste()
    })
  }
  // [빼기]: 확인 창 없이 바로 빼고, 안내에 [되돌리기]를 둔다 (실제로 빠졌을 때만). keyboard: 마우스가 아닌 키로 눌렀는지 (click 의 detail 이 0)
  const remove = (email, keyboard) => changeList(() => removeViewer(jobId, email), (r) => say(removedText(email), r.removed ? email : '', keyboard && r.removed))
  // [되돌리기]: 방금 뺀 사람을 넣기 요청(addViewers) 그대로 다시 넣는다
  const undo = (email, keyboard) => changeList(() => addViewers(jobId, [email]), () => {
    if (keyboard) refocus.current = email
    say(restoredText(email))
  })
  const addOne = (email) => changeList(() => addViewers(jobId, [email]), (r) => say(addedText(r)))

  const pastePreview = plan ? addPreviewText(plan) : ''
  const pasteBox = plan && (
    <div className="learning-viewers-paste">
      <label htmlFor={pasteId} className="learning-viewers-label">시청자 이메일 붙여 넣기</label>
      <textarea ref={pasteRef} id={pasteId} rows={4} value={pasteText} readOnly={listBusy} spellCheck={false} autoCapitalize="none" autoComplete="off"
        placeholder="줄바꿈·쉼표·세미콜론으로 나눠요. 예: 홍길동 <hong@example.com>" aria-describedby={`${pasteId}-help`}
        onChange={(e) => setPasteText(e.target.value)} />
      <p id={`${pasteId}-help`} className="muted learning-viewers-help">{pastePreview || '여러 명을 한 번에 붙여 넣을 수 있어요'}</p>
      {plan.invalid.length > 0 && <p className="learning-viewers-invalid">{invalidListText(plan.invalid)}</p>}
      {plan.over && <p className="error-text">{overText(plan, viewers.length)}</p>}
      <div className="row learning-viewers-buttons">
        <button type="button" className="primary" disabled={listBusy || !plan.fresh.length || plan.over} onClick={save}>명단에 넣기</button>
        <button type="button" disabled={listBusy} onClick={closePaste}>닫기</button>
      </div>
    </div>
  )
  const stateCell = (r) => <td className="learning-state-cell"><span className={`learning-state is-${r.status}`}>{STATUS_TEXT[r.status]}</span></td>
  // 아래쪽 안내. role=status·role=alert 칸은 늘 그려 둔다 (화면 낭독기가 새 글을 읽게). 마우스는 pointerType 으로 가린다 (손가락으로 누른 뒤 hover 가 남지 않게)
  const hover = (on) => (e) => { if (e.pointerType === 'mouse') autoHide.current.hold('hover', on) }
  const toast = (
    <div className="learning-toast-dock">
      <div className="learning-toast-slot" role="status">
        {listMsg && (
          <div key={listMsg.id} className="learning-toast" onPointerEnter={hover(true)} onPointerLeave={hover(false)}
            onFocus={() => autoHide.current.hold('focus', true)}
            onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) autoHide.current.hold('focus', false) }}>
            <span className="learning-toast-text">{listMsg.text}</span>
            {listMsg.undo && (
              <button ref={undoRef} type="button" className="learning-toast-button" disabled={listBusy}
                onClick={(e) => undo(listMsg.undo, e.detail === 0)}>되돌리기</button>
            )}
          </div>
        )}
      </div>
      <div className="learning-toast-slot" role="alert">
        {listError && (
          <div className="learning-toast is-error">
            <span className="learning-toast-text">{listError}</span>
            <button type="button" className="learning-toast-button" onClick={() => setListError('')} aria-label="오류 안내 닫기">닫기</button>
          </div>
        )}
      </div>
    </div>
  )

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
        <div className="learning-report-area">
          <div className={hasList ? 'learning-report is-viewers' : 'learning-report'} ref={reportRef}>
            {view ? (
              <div className="learning-viewers">
                {listNotice && <p className="learning-viewers-warn" role="note"><span aria-hidden="true">⚠ </span>{listNotice}</p>}
                <p className="learning-viewers-summary">
                  {/* "전체 20명", "아직 안 봄 5명" 같은 덩어리 안에서는 줄을 바꾸지 않는다 */}
                  {viewerSummary(view.summary, n, reportData.lectures.length).split(' · ').map((part, i) => (
                    <span key={part}>{i > 0 && ' · '}<span className="learning-nowrap">{part}</span></span>
                  ))}
                </p>
                <div className="learning-viewers-actions">
                  {copyText && (
                    <CopyLink url={copyText} label="안 본 사람 이메일 복사" doneText={`안 본 ${view.summary.notYet}명의 이메일을 복사했어요`}
                      hint={COPY_HINT} fieldLabel="복사할 이메일" multiline icon="copy" />
                  )}
                  {!pasteOpen && <button type="button" className="learning-outline-button" disabled={listBusy} onClick={openPaste}>명단에 추가</button>}
                  <span className="muted learning-viewers-count">명단 {viewers.length}/{VIEWERS_MAX}명</span>
                </div>
                <p className="muted learning-viewers-hint">{EMAIL_MATCH_HINT}</p>
                {pasteBox}
                <table className="learning-table learning-viewers-table">
                  <thead>
                    <tr>
                      <th scope="col">수강자</th><th scope="col">상태</th><th scope="col">본 곳</th><th scope="col">확인 문제</th><th scope="col">마지막</th>
                      <th scope="col"><span className="learning-sr">명단</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {view.listed.map((r) => (
                      <tr key={r.user}>
                        <td className="learning-user">{r.user}</td>
                        {stateCell(r)}
                        <Cell label="본 곳" value={r.progress} /><Cell label="확인 문제" value={r.score} /><Cell label="마지막" value={r.updated} />
                        <td className="learning-row-action">
                          <button type="button" className="learning-row-button" disabled={listBusy} data-remove={r.user}
                            onClick={(e) => remove(r.user, e.detail === 0)} aria-label={`${r.user} 명단에서 빼기`}>빼기</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  {view.others.length > 0 && (
                    <tbody>
                      <tr className="learning-others-head"><th scope="rowgroup" colSpan={6}>{othersTitle(view.others)}</th></tr>
                      {view.others.map((r) => (
                        <tr key={r.user}>
                          <td className="learning-user">{r.user}{r.tag && <span className="muted learning-tag"> · {TAG_TEXT[r.tag]}</span>}</td>
                          {stateCell(r)}
                          <Cell label="본 곳" value={r.progress} /><Cell label="확인 문제" value={r.score} /><Cell label="마지막" value={r.updated} />
                          <td className="learning-row-action">
                            {!r.tag && (
                              <button type="button" className="learning-row-button" disabled={listBusy} onClick={() => addOne(r.user)} aria-label={`${r.user} 명단에 추가`}>
                                명단에 추가
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  )}
                </table>
              </div>
            ) : (
              <>
                {rows.length === 0 ? <p className="muted">아직 이 강의를 본 사람이 없어요</p> : (
                  <table className="learning-table">
                    <thead><tr><th scope="col">수강자</th><th scope="col">본 곳</th><th scope="col">확인 문제</th><th scope="col">수강 완료</th><th scope="col">마지막</th></tr></thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.user}>
                          <td className="learning-user">{r.user}</td><Cell label="본 곳" value={r.progress} /><Cell label="확인 문제" value={r.score} />
                          <td className={r.done ? undefined : 'is-empty'}>{r.done ? '완료' : '-'}</td><Cell label="마지막" value={r.updated} />
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {hasList && !pasteOpen && (
                  <p className="learning-viewers-start">
                    <span className="muted">{NO_LIST_HINT}</span>
                    <button type="button" className="learning-outline-button" disabled={listBusy} onClick={openPaste}>명단 등록</button>
                  </p>
                )}
                {hasList && pasteBox}
              </>
            )}
          </div>
          {hasList && toast}
        </div>
      )}
    </div>
  )
}
