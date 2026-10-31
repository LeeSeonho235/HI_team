import { useCallback, useEffect, useRef, useState } from 'react'
import { approveJob, createDocJob, createJob, getConfig, getJob, listJobs } from './api'
import DocPanel from './components/DocPanel'
import Gallery from './components/Gallery'
import OutlinePanel from './components/OutlinePanel'
import ProgressPanel from './components/ProgressPanel'
import TopNav from './components/TopNav'
import ResultPanel from './components/ResultPanel'
import UploadPanel from './components/UploadPanel'
import { WAIT_STATES, errorText, jobHash, parseJobHash } from './lib/format'

const POLL_MS = 2000
// 첫 화면 안내의 만드는 순서: 문서는 목차를 사람이 확인하고 넘어가고(review), PPT는 슬라이드가 곧 목차라 목차 확인이 없다.
// 대본을 다듬고 [이대로 만들기]를 누르면 최종 영상이 나온다
const STEPS = {
  doc: ['자료 올리기', '목차 확인', '대본 다듬기', '영상 만들기'],
  deck: ['PPT 올리기', '대본 다듬기', '영상 만들기'],
}

const MODES = [
  { key: 'doc', label: '문서로 만들기' },
  { key: 'deck', label: 'PPT로 만들기' },
]
const emptyDocForm = (minutes = 4) => ({ topic: '', minutes, files: [] })

// 한 페이지, 상태에 따라 영역 전환: (작업 없음) 업로드 → (진행/실패) 진행 → (완료) 결과. 예시·최근 작업 갤러리는 항상 아래에 둔다.
// 입력은 두 가지: 주제 + 문서(doc, 첫 화면) 또는 PPT 한 개(deck). doc 은 진행 중간에 목차 확인(review)에서 멈추고 승인을 기다린다.
// 이 파일은 상태와 흐름만 다룬다. 보이는 모양은 components/ 와 styles.css.
export default function App() {
  const [config, setConfig] = useState(null)
  const [configError, setConfigError] = useState('')
  const [jobId, setJobId] = useState(() => parseJobHash(window.location.hash))
  const [job, setJob] = useState(null)
  const [jobError, setJobError] = useState('')
  const [mode, setMode] = useState('doc') // 첫 화면은 문서로 만들기
  const [file, setFile] = useState(null)
  const [docForm, setDocForm] = useState(() => emptyDocForm())
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [approving, setApproving] = useState(false)
  const [jobs, setJobs] = useState([])
  const [nowMs, setNowMs] = useState(() => Date.now())
  const lastSubmit = useRef(null) // 다시 시도용: 마지막으로 보낸 요청을 다시 보내는 함수 (새로고침하면 사라진다)

  const refreshJobs = useCallback(() => {
    listJobs().then(setJobs).catch(() => {})
  }, [])

  const select = useCallback((id) => {
    setJob(null)
    setJobError('')
    setSubmitError('')
    setJobId(id)
    window.history.replaceState(null, '', id ? jobHash(id) : window.location.pathname + window.location.search)
  }, [])

  useEffect(() => {
    getConfig()
      .then((c) => {
        setConfig(c)
        if (c.doc) setDocForm((f) => (f.topic || f.files.length ? f : emptyDocForm(c.doc.default_minutes)))
      })
      .catch((e) => setConfigError(errorText(e.code)))
    refreshJobs()
  }, [refreshJobs])

  // 주소창의 해시를 직접 바꾼 경우
  useEffect(() => {
    const onHash = () => {
      const id = parseJobHash(window.location.hash)
      setJob(null)
      setJobError('')
      setJobId(id)
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  // 작업 상태 폴링: 끝나거나(done/failed) 목차 확인을 기다리면(review) 멈춘다. 일시적인 네트워크 오류는 다음 주기에 다시 시도한다.
  const finished = job && WAIT_STATES.includes(job.state)
  useEffect(() => {
    if (!jobId || finished) return undefined
    let cancelled = false
    const tick = () => {
      getJob(jobId)
        .then((j) => {
          if (cancelled) return
          setJob(j)
          setJobError('')
          setNowMs(Date.now())
          if (WAIT_STATES.includes(j.state)) refreshJobs()
        })
        .catch((e) => {
          if (cancelled) return
          if (e.status === 404) {
            select(null)
            setJobError(errorText('job_not_found'))
          } else {
            setJobError(errorText(e.code))
          }
        })
    }
    tick()
    const timer = setInterval(tick, POLL_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [jobId, finished, refreshJobs, select])

  // 경과 시간이 폴링 사이에도 흐르도록 1초마다 갱신 (진행 중일 때만)
  const running = job && !finished
  useEffect(() => {
    if (!running) return undefined
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [running])

  async function submit(send) {
    setSubmitting(true)
    setSubmitError('')
    try {
      const created = await send()
      lastSubmit.current = send
      select(created.job_id)
      refreshJobs()
    } catch (e) {
      setSubmitError(errorText(e.code)) // 429 busy → "다른 작업이 실행 중이에요. 잠시 뒤에 다시 시도해 주세요"
    } finally {
      setSubmitting(false)
    }
  }

  async function approve(subtitles) {
    setApproving(true)
    setSubmitError('')
    try {
      await approveJob(job.job_id, subtitles)
      setJob({ ...job, state: 'running' }) // 폴링을 다시 시작한다 (다음 응답이 실제 단계를 채운다)
      refreshJobs()
    } catch (e) {
      setSubmitError(errorText(e.code))
      if (e.code === 'not_in_review') getJob(job.job_id).then(setJob).catch(() => {})
    } finally {
      setApproving(false)
    }
  }

  function startNew() {
    setFile(null)
    setDocForm(emptyDocForm(config && config.doc ? config.doc.default_minutes : 4))
    lastSubmit.current = null
    select(null)
  }

  const isExample = job && job.kind === 'example'

  let main
  if (jobId && !job) {
    main = <p className="muted" role="status">작업 상태를 불러오는 중…{jobError && ` (${jobError})`}</p>
  } else if (job && job.state === 'review') {
    main = <OutlinePanel key={job.job_id} job={job} onApprove={approve} approving={approving} approveError={submitError} onRestart={startNew} />
  } else if (job && job.state === 'done') {
    main = <ResultPanel key={job.job_id} job={job} onNew={startNew} onRefresh={() => getJob(job.job_id).then(setJob).catch(() => {})} />
  } else if (job) {
    main = (
      <ProgressPanel
        job={job}
        nowMs={nowMs}
        retryError={submitError}
        onRetry={() => (lastSubmit.current ? submit(lastSubmit.current) : startNew())}
      />
    )
  } else if (mode === 'doc') {
    main = (
      <DocPanel
        config={config}
        configError={configError}
        form={docForm}
        onFormChange={(f) => { setDocForm(f); setSubmitError('') }}
        onSubmit={() => {
          const payload = { ...docForm, topic: docForm.topic.trim() }
          submit(() => createDocJob(payload))
        }}
        submitting={submitting}
        submitError={submitError || jobError}
        onUsePptx={(f) => { setMode('deck'); setFile(f); setSubmitError('') }}
      />
    )
  } else {
    main = (
      <UploadPanel
        config={config}
        configError={configError}
        file={file}
        onFileChange={(f) => { setFile(f); setSubmitError('') }}
        onSubmit={(subtitles) => {
          const target = file
          submit(() => createJob(target, subtitles))
        }}
        submitting={submitting}
        submitError={submitError || jobError}
      />
    )
  }

  return (
    <>
      <TopNav onNew={startNew} />
      <main className="app">
        {!jobId && (
          <div className="hero">
            <h1 className="hero-title">
              <span className="rise">문서나 PPT를 올리면,</span>
              <span className="rise rise-2"><em className="hero-accent">강의 영상</em>이 돼요</span>
            </h1>
            <p className="hero-sub rise rise-3">자료만 올려 주세요. 목차와 대본, 내레이션, 화면 구성까지 알아서 만들어요.</p>
            <ol className="hero-steps rise rise-3" aria-label="만드는 순서">
              {STEPS[mode].map((label, i) => (
                <li key={label} aria-current={i === 0 ? 'step' : undefined}>
                  <span className="hero-step-n" aria-hidden="true">{i + 1}</span>
                  {label}
                </li>
              ))}
            </ol>
          </div>
        )}
        {!jobId && (
          <div className="mode-switch rise rise-3" role="tablist" aria-label="만드는 방법" data-active={MODES.findIndex((m) => m.key === mode)}>
            <span className="mode-indicator" aria-hidden="true" />
            {MODES.map((m) => (
              <button
                key={m.key} type="button" role="tab" className="chip" aria-selected={mode === m.key} aria-pressed={mode === m.key}
                onClick={() => { setMode(m.key); setSubmitError('') }}
              >
                {m.label}
              </button>
            ))}
          </div>
        )}
        {isExample && <p className="muted focus-width">예시 결과를 보는 중입니다 (웹이 만든 영상이 아닙니다)</p>}
        {main}
        {/* 둘러보기는 첫 화면(올리기 화면)에서만 */}
        {!jobId && <Gallery jobs={jobs} selectedId={jobId} onSelect={select} />}
      </main>
    </>
  )
}
