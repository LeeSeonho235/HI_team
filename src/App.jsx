import { useCallback, useEffect, useRef, useState } from 'react'
import { createJob, getConfig, getJob, listJobs } from './api'
import Gallery from './components/Gallery'
import ProgressPanel from './components/ProgressPanel'
import TopNav from './components/TopNav'
import ResultPanel from './components/ResultPanel'
import UploadPanel from './components/UploadPanel'
import { TERMINAL_STATES, errorText, jobHash, parseJobHash } from './lib/format'

const POLL_MS = 2000

// 한 페이지, 상태에 따라 영역 전환: (작업 없음) 업로드 → (진행/실패) 진행 → (완료) 결과. 예시·최근 작업 갤러리는 항상 아래에 둔다.
// 이 파일은 상태와 흐름만 다룬다. 보이는 모양은 components/ 와 styles.css.
export default function App() {
  const [config, setConfig] = useState(null)
  const [configError, setConfigError] = useState('')
  const [jobId, setJobId] = useState(() => parseJobHash(window.location.hash))
  const [job, setJob] = useState(null)
  const [jobError, setJobError] = useState('')
  const [file, setFile] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [jobs, setJobs] = useState([])
  const [nowMs, setNowMs] = useState(() => Date.now())
  const lastFile = useRef(null) // 다시 시도용 (새로고침하면 사라진다)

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
    getConfig().then(setConfig).catch((e) => setConfigError(errorText(e.code)))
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

  // 작업 상태 폴링: 끝나면(done/failed) 멈춘다. 일시적인 네트워크 오류는 다음 주기에 다시 시도한다.
  const finished = job && TERMINAL_STATES.includes(job.state)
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
          if (TERMINAL_STATES.includes(j.state)) refreshJobs()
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

  async function submit(target) {
    setSubmitting(true)
    setSubmitError('')
    try {
      const created = await createJob(target)
      lastFile.current = target
      select(created.job_id)
      refreshJobs()
    } catch (e) {
      setSubmitError(errorText(e.code)) // 429 busy → "다른 작업이 실행 중입니다, 잠시 후 다시 시도하세요"
    } finally {
      setSubmitting(false)
    }
  }

  function startNew() {
    setFile(null)
    lastFile.current = null
    select(null)
  }

  const isExample = job && job.kind === 'example'
  const examples = jobs.filter((j) => j.kind === 'example')
  const uploads = jobs.filter((j) => j.kind !== 'example')

  let main
  if (jobId && !job) {
    main = <p className="muted" role="status">작업 상태를 불러오는 중…{jobError && ` (${jobError})`}</p>
  } else if (job && job.state === 'done') {
    main = <ResultPanel key={job.job_id} job={job} onNew={startNew} />
  } else if (job) {
    main = (
      <ProgressPanel
        job={job}
        nowMs={nowMs}
        retryError={submitError}
        onRetry={() => (lastFile.current ? submit(lastFile.current) : startNew())}
      />
    )
  } else {
    main = (
      <UploadPanel
        config={config}
        configError={configError}
        file={file}
        onFileChange={(f) => { setFile(f); setSubmitError('') }}
        onSubmit={() => submit(file)}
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
              <span className="rise">PPT를 올리면,</span>
              <span className="rise rise-2">강의 영상이 돼요</span>
            </h1>
          </div>
        )}
        {isExample && <p className="muted focus-width">예시 결과를 보는 중입니다 (웹이 만든 영상이 아닙니다)</p>}
        {main}
        <Gallery examples={examples} uploads={uploads} selectedId={jobId} onSelect={select} />
      </main>
    </>
  )
}
