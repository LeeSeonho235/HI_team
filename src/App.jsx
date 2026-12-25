import { useCallback, useEffect, useRef, useState } from 'react'
import { approveJob, cancelJob, createDocJob, createJob, deleteJob, getConfig, getContinueForm, getJob, listJobs, retryJob } from './api'
import { clearReturnHash, getSession, initAuth, sessionEmail, signOut, subscribe, takeReturnHash } from './auth'
import DocPanel from './components/DocPanel'
import Gallery from './components/Gallery'
import LoginPanel from './components/LoginPanel'
import GlossaryPage from './components/GlossaryPage'
import JobUnavailable from './components/JobUnavailable'
import MyPage from './components/MyPage'
import { browseJobs, myPageJobs } from './lib/galleryView'
import OutlinePanel from './components/OutlinePanel'
import ProgressPanel from './components/ProgressPanel'
import TopNav from './components/TopNav'
import UsagePage from './components/UsagePage'
import ResultPanel from './components/ResultPanel'
import UploadPanel from './components/UploadPanel'
import { accountKey, clearJobStorage, closeAction, formBackAction, historyState, isOtherAccountEntry, mustAskLeave, shouldResetForAccount } from './lib/accountSwitch'
import { GLOSSARY_HASH } from './lib/glossaryEdit'
import { BUSY_RETRY_TEXT, MYPAGE_HASH, USAGE_HASH, WAIT_STATES, errorText, isJobUnavailable, jobHash, parseHash, submitErrorText } from './lib/format'
import { mergeJob } from './lib/jobMerge'
import { PREVIEW_POLL_MS, PREVIEW_WAIT_MS, previewPending } from './lib/playerPreview'
import { onPageVisible } from './lib/pageVisible'

const POLL_MS = 2000
// 작업을 열거나 만든 직후 이 시간 동안은 더 자주 묻는다: mock 은 목차가 0.1초 안에 끝나는데 2초 간격이면 그만큼 진행 화면에서 기다린다
const FAST_POLL_MS = 500
const FAST_POLL_WINDOW_MS = 5000
const SIGNED_URL_REFRESH_MS = 45 * 60 * 1000 // 로그인이 켜진 서버의 영상·자막·PPT 주소는 1시간 뒤 만료되므로 결과 화면이 열려 있으면 그전에 다시 받는다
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
const LEAVE_TEXT = '수정한 내용이 사라져요. 이 화면을 나가면 수정한 대본과 자막 크기가 모두 사라져요.'
const LEAVE_OUTLINE_TEXT = '수정한 내용이 사라져요. 이 화면을 나가면 수정한 목차가 모두 사라져요.'
// 문서로 만들기에 보낸 주제·분량: 목차 확인에서 새로고침한 뒤 [돌아가기]를 눌러도 채우려고 이 브라우저에 남긴다 (파일은 남길 수 없다)
const docFormKey = (jobId) => `docForm:${jobId}`
const readDocForm = (jobId) => { try { return JSON.parse(window.localStorage.getItem(docFormKey(jobId))) } catch { return null } }
const writeDocForm = (jobId, f) => { try { window.localStorage.setItem(docFormKey(jobId), JSON.stringify({ topic: f.topic, minutes: f.minutes })) } catch { /* 저장 못 해도 만들기는 그대로 */ } }

// 한 페이지, 상태에 따라 영역 전환: (작업 없음) 업로드 → (진행/실패) 진행 → (완료) 결과. 예시·최근 작업 갤러리는 항상 아래에 둔다.
// 입력은 두 가지: 주제 + 문서(doc, 첫 화면) 또는 PPT 한 개(deck). doc 은 진행 중간에 목차 확인(review)에서 멈추고 승인을 기다린다.
// 이 파일은 상태와 흐름만 다룬다. 보이는 모양은 components/ 와 styles.css.
export default function App() {
  const [config, setConfig] = useState(null)
  const [configError, setConfigError] = useState('')
  const [jobId, setJobId] = useState(() => parseHash(window.location.hash).jobId)
  const [jobView, setJobView] = useState(() => { const h = parseHash(window.location.hash); return h.jobId ? h.view : null }) // 끝난 작업의 화면: null (결과) | edit (대본 수정) | final (최종 영상). 주소에 남겨 새로고침해도 그 화면으로
  const [job, setJob] = useState(null)
  const [jobError, setJobError] = useState('')
  // 주소(#job=…)로 연 영상을 열 수 없다 (서버 404: 없는 영상과 볼 수 없는 영상이 같다). 만들기 화면 대신 안내 화면(JobUnavailable)만 보여 주고,
  // 첫 화면·로고·메뉴·다른 영상 열기·뒤로가기처럼 화면을 옮기면 지운다
  const [unavailable, setUnavailable] = useState(false)
  const [mode, setMode] = useState('doc') // 첫 화면은 문서로 만들기
  const [modeSwitched, setModeSwitched] = useState(false) // [문서로]·[PPT로] 버튼으로 바꿨는지: 바꾼 뒤 아래 박스는 첫 화면의 느린 떠오르기 대신 빠르게 (styles.css .app[data-mode-switched])
  const [file, setFile] = useState(null)
  const [docForm, setDocForm] = useState(() => emptyDocForm())
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [busyRetry, setBusyRetry] = useState(null) // busy 로 거절됐을 때 [다시 시도]가 다시 보낼 함수 (없으면 null)
  const [approving, setApproving] = useState(false)
  const [retryingId, setRetryingId] = useState(null) // [다시 시도] 요청 중인 작업 id (두 번 눌러 같은 영상이 또 만들어지지 않게. 다른 작업의 버튼은 그대로)
  const [jobs, setJobs] = useState([])
  const [admin, setAdmin] = useState(false) // 로그인이 켜진 서버의 관리자 (마이페이지가 모두의 영상을 보여 준다)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [auth, setAuth] = useState({ ready: false, required: false, session: null }) // 로그인이 꺼진 서버는 required: false 그대로 예전 동작
  const [forbidden, setForbidden] = useState(false) // 로그인은 됐지만 허용 목록에 없는 계정
  const [view, setView] = useState(() => (['mine', 'usage'].includes(parseHash(window.location.hash).view) ? parseHash(window.location.hash).view : 'home')) // home | mine (마이페이지 #mypage, 로그인이 켜진 서버만) | usage (사용량 #usage, 관리자)
  // 나만의 용어 사전 (#glossary): 보던 화면(view·작업) 위에 덮어 보여 준다. 보던 화면은 숨기기만 해서 [← 뒤로가기]로 그대로 돌아온다
  const [glossaryOpen, setGlossaryOpen] = useState(() => window.location.hash === GLOSSARY_HASH)
  const glossaryReturn = useRef(null) // 용어 사전을 열 때 보던 화면 {screen, y}: 같은 화면으로 돌아오면 그 스크롤 위치로
  const lastSubmit = useRef(null) // 다시 시도용: 마지막으로 보낸 요청을 다시 보내는 함수 (새로고침하면 사라진다)
  const continueFromId = useRef(null) // 이어서 만들기로 채운 입력 칸의 이전 작업 id (목차 만들기 요청에 from_job 으로 보낸다)
  const formJobId = useRef(null) // 지금 입력 칸(docForm)으로 만든 작업
  const [continued, setContinued] = useState(false) // 이어서 만들기로 입력 칸을 채워 들어왔는지 (문서 화면 위 안내)
  const continuedFiles = useRef(new Set()) // 이어서 만들기로 불러온 이전 자료 파일들: 다 빼면 "이전 자료를 불러왔어요" 안내도 감춘다
  const editDirty = useRef(false) // 대본 수정 화면에 아직 만들지 않은 대본·자막 크기가 있는지 (SceneEditor 가 그릴 때마다 알려 준다)
  // 버리고 나가기로 이미 정했는지: 화면이 실제로 바뀌기 전에 SceneEditor 가 다시 그려지며 editDirty 를 true 로 되돌려도 다시 묻지 않는다.
  // SceneEditor 가 사라지거나 고친 게 없어지면 (false 를 알리면) 풀린다
  const leaveOk = useRef(false)
  // 지금 로그인한 계정 (accountKey). 방문 기록마다 남겨, 로그아웃·계정 전환 뒤 뒤로가기로 이전 계정의 화면에 돌아가지 않게 한다.
  // undefined 는 아직 모름 (설정을 받기 전)
  const acct = useRef(undefined)
  const acctState = (pushed = false) => historyState(acct.current ?? null, pushed)
  const configRef = useRef(null)
  const setEditDirty = useCallback((d) => {
    editDirty.current = d
    if (!d) leaveOk.current = false
  }, [])
  const mustAsk = () => editDirty.current && !leaveOk.current
  // 대본 수정 화면에 만들지 않은 수정이 있으면 다른 화면으로 가기 전에 묻는다 (상단 바 버튼·브라우저 뒤로가기). 나가기로 하면 true
  const confirmLeave = useCallback(() => {
    if (!mustAsk()) return true
    if (!window.confirm(parseHash(window.location.hash).view === 'outline' ? LEAVE_OUTLINE_TEXT : LEAVE_TEXT)) return false
    leaveOk.current = true
    return true
  }, [])

  const refreshJobs = useCallback(() => {
    listJobs().then((b) => { setJobs(b.jobs); setAdmin(b.admin); setForbidden(false) }).catch((e) => { if (e.code === 'forbidden') setForbidden(true) })
  }, [])

  // 화면을 바꿀 때는 방문 기록을 남겨 브라우저 뒤로가기·트랙패드 밀기로 이전 화면에 오게 한다
  // (첫 화면 카드 → 결과, 만들기 → 진행, [새로 만들기]·[최종 영상] 받기 → 첫 화면, 목차 [돌아가기] → 입력 화면, 마이페이지 → 작업).
  // push=false 는 기록을 덮어쓴다: 작업이 없어져 첫 화면으로 돌려보낼 때 (뒤로가기로 없는 작업에 다시 가지 않게).
  // 이미 그 주소면 기록을 또 쌓지 않는다 (뒤로가기를 두 번 눌러야 하는 일이 없게)
  const select = useCallback((id, push = true) => {
    setUnavailable(false)
    setJob(null)
    setJobError('')
    setSubmitError('')
    setJobId(id)
    setJobView(null)
    const url = id ? jobHash(id) : window.location.pathname + window.location.search
    if (push && (id ? jobHash(id) : '') !== window.location.hash) window.history.pushState(historyState(acct.current ?? null, true, window.location.hash), '', url)
    else window.history.replaceState(acctState(), '', url)
  }, [])

  // 마이페이지: 주소 #mypage 에 기록을 남겨 F5 하면 다시 마이페이지, 뒤로가기는 이전 화면으로
  function openMine() {
    setUnavailable(false)
    setJob(null)
    setJobError('')
    setSubmitError('')
    setJobId(null)
    setJobView(null)
    setView('mine')
    refreshJobs() // 들어올 때마다 목록을 새로 받는다 (안 그러면 다른 탭·다른 사람이 만든 영상이 F5 전까지 안 보였다)
    if (window.location.hash !== MYPAGE_HASH) window.history.pushState(acctState(true), '', MYPAGE_HASH)
  }

  // 사용량·비용 (관리자): 주소 #usage. 마이페이지처럼 보던 작업 화면을 닫는다
  function openUsage() {
    setUnavailable(false)
    setJob(null)
    setJobError('')
    setSubmitError('')
    setJobId(null)
    setJobView(null)
    setView('usage')
    if (window.location.hash !== USAGE_HASH) window.history.pushState(acctState(true), '', USAGE_HASH)
  }

  // 나만의 용어 사전: 보던 화면은 그대로 두고 (작업·대본 수정 내용 유지) 주소 #glossary 에 기록을 남긴다.
  // glossaryBack 표시: 이 앱 안에서 연 기록이라 [← 뒤로가기]가 history.back() 으로 직전 화면에 갈 수 있다 (주소로 바로 들어오면 없다)
  function openGlossary() {
    if (window.location.hash === GLOSSARY_HASH) return
    glossaryReturn.current = { screen: screenRef.current, y: window.scrollY }
    setGlossaryOpen(true)
    window.history.pushState({ ...acctState(true), glossaryBack: true }, '', GLOSSARY_HASH)
  }

  // [← 뒤로가기]: 직전 화면으로 (아래 popstate 가 용어 사전을 닫는다). 주소로 바로 들어와 직전 화면이 없으면 메인으로
  function closeGlossary() {
    if (window.history.state && window.history.state.glossaryBack) {
      window.history.back()
      return
    }
    setGlossaryOpen(false)
    startNew()
  }

  // 같은 작업 안에서 화면만 바꾼다 (결과 → 대본 수정 → 최종 영상): 작업을 다시 불러오지 않는다.
  // 대본 수정에 들어갈 때만 기록을 남겨(pushed) 브라우저 뒤로가기가 결과 화면으로 오게 하고, [돌아가기]는 그 기록을 되돌린다.
  // 최종 영상은 대본 수정 기록 자리를 바꿔 쓴다 (뒤로가기 → 결과 화면)
  const openView = useCallback((v) => {
    if (v === 'edit') {
      window.history.pushState(acctState(true), '', jobHash(jobId, v))
    } else if (v === 'final') {
      window.history.replaceState(window.history.state, '', jobHash(jobId, v))
    } else if (jobView === 'edit' && window.history.state && window.history.state.pushed) {
      leaveOk.current = true // [돌아가기]는 SceneEditor 가 이미 물었다 (화면 안 상자)
      window.history.back() // 결과 화면은 아래 popstate 가 연다
      return
    } else {
      window.history.replaceState(acctState(), '', jobHash(jobId, v))
    }
    setJobView(v)
  }, [jobId, jobView])

  // 목차 수정 (#job=…&view=outline): 같은 작업 안의 화면이라 기록을 한 칸 쌓아 브라우저 뒤로가기가 목차 확인 화면으로 오게 하고,
  // [취소]·[저장]은 그 기록을 되돌린다 (뒤로가기와 같은 동작). 주소로 바로 들어온 기록이면 바꿔 쓴다
  const openOutlineEdit = useCallback(() => {
    window.history.pushState(acctState(true), '', jobHash(jobIdRef.current, 'outline'))
    setJobView('outline')
  }, [])
  const closeOutlineEdit = useCallback(() => {
    leaveOk.current = true // [취소]·[저장]은 사용자가 정한 것이라 묻지 않는다
    if (closeAction(window.history.state) === 'back' && parseHash(window.location.hash).view === 'outline') {
      window.history.back() // 목차 확인 화면은 아래 popstate 가 연다
      return
    }
    window.history.replaceState(acctState(), '', jobHash(jobIdRef.current))
    setJobView(null)
  }, [])

  useEffect(() => {
    getConfig()
      .then(async (c) => {
        setConfig(c)
        configRef.current = c
        if (c.doc) setDocForm((f) => (f.topic || f.files.length ? f : emptyDocForm(c.doc.default_minutes)))
        const required = Boolean(c.auth && c.auth.required)
        if (required) await initAuth(c.auth)
        if (acct.current === undefined) acct.current = accountKey(required ? getSession() : null)
        // 받은 영상 주소로 들어와 구글 로그인(성공·취소·실패)이나 가입 인증을 하고 방금 돌아왔으면 그 영상(#job=…)을 다시 붙인다.
        // 그냥 첫 화면을 연 경우와 지금 주소에 해시가 있는 경우는 ''. 취소·실패면 로그인 화면에 #job 이 남아 이어서 이메일로 로그인해도 그 영상이 열린다
        const back = required ? takeReturnHash() : ''
        if (back) {
          window.history.replaceState(historyState(acct.current ?? null), '', window.location.pathname + window.location.search + back)
          setJobId(parseHash(back).jobId)
          setJobView(null)
          setView('home')
        }
        setAuth({ ready: true, required, session: required ? getSession() : null })
      })
      .catch((e) => {
        if (acct.current === undefined) acct.current = null
        // initAuth 는 코드 없이 Error('auth_not_configured') 를 던진다 (그 밖의 코드 없는 오류는 "예상하지 못한 문제")
        setConfigError(errorText(e.code || (e.message === 'auth_not_configured' ? e.message : 'unexpected_error')))
        setAuth({ ready: true, required: false, session: null })
      })
  }, [])

  // 로그인 상태가 바뀌면 (로그인, 로그아웃, 만료) 화면도 따라간다.
  // 로그아웃·만료·다른 계정으로 로그인하면 이전 계정의 작업 화면(job, jobView, 입력 칸)과 주소의 #job·#mypage 를 지우고 첫 화면으로 간다.
  // 지금 기록을 첫 화면으로 바꿔 쓰고, 이전 계정에서 쌓은 기록은 뒤로가기로 와도 아래 popstate 가 첫 화면으로 돌려보낸다.
  // 이 브라우저에 남긴 작업별 기록(title:<job id>, docForm:<job id>)도 지운다 (배속·읽는 법 패널 설정은 남긴다)
  useEffect(() => subscribe((session) => {
    const prev = acct.current
    const next = accountKey(session)
    acct.current = next
    setAuth((a) => ({ ...a, session }))
    if (!session) {
      setJobs([]); setAdmin(false); setForbidden(false); setView('home'); setGlossaryOpen(false); setUnavailable(false)
    }
    if (shouldResetForAccount(prev, next)) {
      clearReturnHash() // 이전 계정이 받은 영상으로 돌아가지 않게
      setUnavailable(false)
      setJob(null); setJobError(''); setSubmitError(''); setJobId(null); setJobView(null); setView('home')
      setFile(null)
      setDocForm(emptyDocForm(configRef.current && configRef.current.doc ? configRef.current.doc.default_minutes : 4))
      formJobId.current = null
      lastSubmit.current = null
      clearJobStorage(window.localStorage)
      window.history.replaceState(historyState(next), '', window.location.pathname + window.location.search)
    } else if (!session && (window.location.hash === MYPAGE_HASH || window.location.hash === GLOSSARY_HASH)) {
      window.history.replaceState(historyState(next), '', window.location.pathname + window.location.search)
    }
  }), [])

  // 작업 목록: 설정을 받은 뒤, 로그인이 필요한 서버면 로그인한 뒤에
  const needLogin = auth.ready && auth.required && !auth.session
  const loggedIn = auth.required && Boolean(auth.session)
  useEffect(() => {
    if (auth.ready && !needLogin) refreshJobs()
  }, [auth.ready, needLogin, refreshJobs])

  // 브라우저 뒤로·앞으로, 주소창의 해시를 직접 바꾼 경우. 같은 작업이면 화면만 바꾼다.
  // 대본 수정 화면에 만들지 않은 수정이 있으면 먼저 묻고, 남기로 하면 대본 수정 기록을 다시 넣는다
  const jobIdRef = useRef(jobId)
  jobIdRef.current = jobId
  // 작업 상태 응답을 화면에 넣는다: 그사이 다른 작업·첫 화면으로 옮겼으면 늦게 온 응답은 버리고 (예전에는 떠난 작업이 화면을 덮었다),
  // 장면 다시 만들기 중이면 결과 화면을 유지한다 (mergeJob). 2026-11-26
  const applyJob = useCallback((j) => {
    if (!j || j.job_id !== jobIdRef.current) return
    setJob((cur) => mergeJob(cur, j))
  }, [])
  const setJobIfCurrent = (id, next) => { if (id === jobIdRef.current) setJob(next) }
  const jobViewRef = useRef(jobView)
  jobViewRef.current = jobView
  useEffect(() => {
    const onHash = () => {
      // 용어 사전 주소: 보던 화면(작업·view)은 건드리지 않고 덮어 보여 주기만 한다 (대본 수정 내용이 사라지지 않으니 묻지 않는다)
      if (window.location.hash === GLOSSARY_HASH && !isOtherAccountEntry(window.history.state, acct.current ?? null)) {
        glossaryReturn.current = { screen: screenRef.current, y: window.scrollY }
        setGlossaryOpen(true)
        return
      }
      setGlossaryOpen(false)
      setUnavailable(false) // 뒤로가기·주소 바꾸기: 열 수 없다는 안내를 지우고 그 주소의 화면으로
      const { jobId: id, view: v } = parseHash(window.location.hash)
      if (mustAskLeave(editDirty.current, leaveOk.current, v, jobViewRef.current) && !confirmLeave()) {
        window.history.pushState(acctState(true), '', jobHash(jobIdRef.current, jobViewRef.current)) // 남기로 함: 떠나려던 화면의 기록을 다시 넣는다 (대본 수정·목차 수정)
        return
      }
      // 다른 계정(또는 로그아웃 전)에서 쌓은 기록: 그 화면을 열지 않고 첫 화면으로 바꿔 쓴다
      if (isOtherAccountEntry(window.history.state, acct.current ?? null)) {
        setJob(null)
        setJobError('')
        setJobId(null)
        setJobView(null)
        setView('home')
        window.history.replaceState(acctState(), '', window.location.pathname + window.location.search)
        return
      }
      if (id !== jobIdRef.current) {
        setJob(null)
        setJobError('')
      }
      setJobId(id)
      setJobView(id ? v : null)
      setView(v === 'mine' || v === 'usage' ? v : 'home')
    }
    window.addEventListener('popstate', onHash)
    window.addEventListener('hashchange', onHash)
    return () => {
      window.removeEventListener('popstate', onHash)
      window.removeEventListener('hashchange', onHash)
    }
  }, [])

  // 대본 수정 화면에 만들지 않은 수정이 있으면 새로고침·탭 닫기 전에 브라우저가 묻는다 (문구는 브라우저가 정한다)
  useEffect(() => {
    const warn = (e) => {
      if (!mustAsk()) return
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])

  // 작업 상태 폴링: 끝나거나(done/failed) 목차 확인을 기다리면(review) 멈춘다. 일시적인 네트워크 오류는 다음 주기에 다시 시도한다.
  // 처음 몇 초는 자주 묻는다 (FAST_POLL_MS)
  // 결과를 보던 작업이 장면 다시 만들기 중이면(mergeJob 이 done 으로 둔다) 끝날 때까지 계속 묻는다: 다른 탭에서 시작한 다시 만들기도 새 영상으로 이어진다
  const finished = job && WAIT_STATES.includes(job.state) && !(job.edit && job.edit.state === 'running')
  useEffect(() => {
    if (!jobId || finished || !auth.ready || needLogin) return undefined
    let cancelled = false
    const tick = () => {
      getJob(jobId)
        .then((j) => {
          if (cancelled) return
          applyJob(j)
          setJobError('')
          setNowMs(Date.now())
          if (WAIT_STATES.includes(j.state)) refreshJobs()
        })
        .catch((e) => {
          if (cancelled) return
          if (isJobUnavailable(e)) {
            select(null, false)
            setUnavailable(true) // 없는 영상·볼 수 없는 영상(링크 공개를 나만 보기로 바꿈, 다른 계정) 모두 같은 안내 화면. 다른 오류(인터넷 끊김 등)는 아래처럼 그대로
          } else {
            setJobError(errorText(e.code))
          }
        })
    }
    // 처음 FAST_POLL_WINDOW_MS 동안은 FAST_POLL_MS 마다, 그 뒤로는 POLL_MS 마다 (응답을 기다리지 않고 시각으로만 정한다)
    const startedAt = Date.now()
    let timer
    const loop = () => {
      clearTimeout(timer)
      tick()
      timer = setTimeout(loop, Date.now() - startedAt < FAST_POLL_WINDOW_MS ? FAST_POLL_MS : POLL_MS)
    }
    loop()
    // 창을 내린 동안 브라우저가 타이머를 늦춘다 (영상은 서버에서 계속 만들어진다): 다시 보이면 바로 묻는다
    const offVisible = onPageVisible(loop)
    return () => {
      cancelled = true
      clearTimeout(timer)
      offVisible()
    }
  }, [jobId, finished, auth.ready, needLogin, refreshJobs, select, applyJob])

  // 영상이 완성된 뒤 서버가 재생바 미리보기 그림을 만드는 동안(preview_pending)은 몇 초마다 다시 묻는다 (최대 PREVIEW_WAIT_MS). 영상 버전이 같아 재생은 끊기지 않는다
  const previewJobId = job && job.state === 'done' && job.result && previewPending(job.result.lectures) ? job.job_id : null
  useEffect(() => {
    if (!previewJobId) return undefined
    const since = Date.now()
    const timer = setInterval(() => {
      if (Date.now() - since > PREVIEW_WAIT_MS) clearInterval(timer)
      else getJob(previewJobId).then(applyJob).catch(() => {})
    }, PREVIEW_POLL_MS)
    return () => clearInterval(timer)
  }, [previewJobId, applyJob])

  // 끝난 작업을 오래 열어 두면 서명 주소가 만료된다: 로그인이 켜진 서버에서만 주기적으로 다시 받는다
  const doneJobId = job && job.state === 'done' ? job.job_id : null
  useEffect(() => {
    if (!doneJobId || !loggedIn) return undefined
    const timer = setInterval(() => getJob(doneJobId).then(applyJob).catch(() => {}), SIGNED_URL_REFRESH_MS)
    return () => clearInterval(timer)
  }, [doneJobId, loggedIn, applyJob])

  // 경과 시간이 폴링 사이에도 흐르도록 1초마다 갱신 (진행 중일 때만)
  const running = job && !finished
  useEffect(() => {
    if (!running) return undefined
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    const offVisible = onPageVisible(() => setNowMs(Date.now())) // 다시 보이면 경과·남은 시간을 바로 맞춘다
    return () => {
      clearInterval(timer)
      offVisible()
    }
  }, [running])

  async function submit(send) {
    setSubmitting(true)
    setSubmitError('')
    setBusyRetry(null)
    try {
      const created = await send()
      lastSubmit.current = send
      select(created.job_id)
      refreshJobs()
    } catch (e) {
      setSubmitError(submitErrorText(e.code, e.exceeded)) // 429 busy → "다른 작업이 만드는 중이에요. 끝나면 다시 눌러 주세요" + [다시 시도]
      if (e.code === 'busy') setBusyRetry(() => () => submit(send))
    } finally {
      setSubmitting(false)
    }
  }

  async function approve() {
    const id = job.job_id
    setApproving(true)
    setSubmitError('')
    setBusyRetry(null)
    try {
      await approveJob(id)
      setJobIfCurrent(id, { ...job, state: 'running' }) // 폴링을 다시 시작한다 (다음 응답이 실제 단계를 채운다)
      refreshJobs()
    } catch (e) {
      if (id !== jobIdRef.current) return // 그사이 다른 화면으로 옮겼다
      setSubmitError(submitErrorText(e.code, e.exceeded))
      if (e.code === 'busy') setBusyRetry(() => approve)
      if (e.code === 'not_in_review') getJob(id).then(applyJob).catch(() => {})
    } finally {
      setApproving(false)
    }
  }

  // 실패 화면의 [다시 시도]: 같은 작업에서 멈춘 곳부터 이어서 만든다 (새로고침해도 된다). 이어서 만들 수 없는 작업만 예전처럼 같은 요청을 새로 보낸다
  // 요청 중에는 버튼을 끄고 다시 누르기를 무시한다: 두 번째 요청은 서버가 not_retryable(이미 도는 중)로 거절하는데, 그걸 "이어서 못 만드는 작업"으로 보고
  // 같은 파일로 새 작업을 또 만들거나 첫 화면으로 보냈다 (2026-11-26)
  async function retry() {
    const id = job.job_id
    if (retryingId === id) return
    setRetryingId(id)
    setSubmitError('')
    setBusyRetry(null)
    try {
      await retryJob(id)
      setJobIfCurrent(id, { ...job, state: 'running' }) // 폴링을 다시 시작한다 (다음 응답이 실제 단계를 채운다)
      refreshJobs()
    } catch (e) {
      if (id !== jobIdRef.current) return // 그사이 다른 화면으로 옮겼다
      if (e.code === 'not_retryable') {
        if (lastSubmit.current) submit(lastSubmit.current)
        else startNew()
        return
      }
      setSubmitError(submitErrorText(e.code, e.exceeded))
    } finally {
      setRetryingId((cur) => (cur === id ? null : cur))
    }
  }

  async function cancel() {
    const id = job.job_id
    try {
      await cancelJob(id)
    } catch (e) {
      getJob(id).then(applyJob).catch(() => {}) // 이미 끝났거나 취소됐을 수 있다: 서버의 지금 상태를 다시 읽는다
      throw e // 화면이 안내 문구를 띄운다 (끝났으면 화면이 바뀌어 사라진다)
    }
    getJob(id).then(applyJob).catch(() => {})
  }

  function startNew() {
    setModeSwitched(false) // 로고: 첫 화면은 처음처럼 (아래 박스가 제목 다음에 천천히)
    continueFromId.current = null
    setContinued(false)
    setView('home')
    setFile(null)
    setDocForm(emptyDocForm(config && config.doc ? config.doc.default_minutes : 4))
    formJobId.current = null
    lastSubmit.current = null
    select(null)
  }

  // 목차 확인의 [돌아가기]: 새로 만들기와 달리 입력값을 지우지 않는다 (새로고침 전이면 파일까지 그대로).
  // 입력 칸이 다른 작업 것이면 (새로고침했거나 둘러보기에서 연 작업) 보낼 때 남긴 주제·분량을 채운다
  // 결과 화면의 [이 자료로 이어서 만들기]: 이전 작업의 원본 자료·주제·분량을 받아 문서 화면 입력 칸을 채운다 (새 작업은 [목차 만들기]를 눌러야 생기고, 이전 작업은 그대로다).
  // 받지 못하면 던진다 (결과 화면이 안내를 띄우고 그 자리에 남는다)
  async function continueFrom(fromJob) {
    const f = await getContinueForm(fromJob.job_id)
    setDocForm({ ...emptyDocForm(config && config.doc ? config.doc.default_minutes : 4), topic: f.topic, ...(f.minutes ? { minutes: f.minutes } : {}), files: f.files })
    formJobId.current = null
    continueFromId.current = fromJob.job_id
    continuedFiles.current = new Set(f.files)
    lastSubmit.current = null
    setSubmitError('')
    setContinued(true)
    setView('home')
    setMode('doc')
    select(null)
  }

  function backToForm() {
    setContinued(false)
    const saved = formJobId.current === jobId ? null : readDocForm(jobId)
    if (saved) {
      setDocForm({ ...emptyDocForm(config && config.doc ? config.doc.default_minutes : 4), ...saved })
      formJobId.current = jobId
    }
    setView('home')
    setMode('doc')
    lastSubmit.current = null
    // 첫 화면·마이페이지·갤러리에서 온 기록이면 그 화면으로 한 칸 되돌린다: 기록을 또 쌓으면 뒤로가기가 목차 확인으로 되돌아오는 순환이 생긴다
    if (formBackAction(window.history.state) === 'back') window.history.back()
    else select(null, false)
  }

  const galleryJobs = browseJobs(jobs, auth.required) // 둘러보기: 남의 공개 영상과 예시 (내 영상은 마이페이지)
  const workingJobs = jobs.filter((j) => j.kind !== 'example' && ['pending', 'running'].includes(j.state) && (!auth.required || j.scope === 'mine')) // 실제로 만들고 있는 영상만 (대본 확인 대기·실패는 뺌): 문서로·PPT로 화면 제목 옆 "작업 중인 영상이 있어요" 알림. 로그인이 켜진 서버에서는 내 것만
  const myJobs = myPageJobs(jobs, auth.required, admin)
  const mypage = loggedIn && view === 'mine' && !jobId
  const usagePage = view === 'usage' && !jobId && auth.ready && (auth.required ? loggedIn && admin : true) // 로그인이 꺼진 서버는 주소로만 연다
  const glossaryPage = loggedIn && glossaryOpen // 용어 사전은 로그인한 사람만
  // 첫 화면(제목·[문서로]·[PPT로]·올리기 박스). 로그인 확인이 끝나기 전(auth.ready 전)에는 그리지 않는다:
  // 먼저 보여 주면 로그인이 풀린 사람이 파일을 고르는 사이에 로그인 화면으로 바뀌었다 (11/26)
  const onHome = auth.ready && !jobId && !needLogin && !mypage && !usagePage && !(loggedIn && forbidden) && !unavailable
  // 첫 화면이 가려지면(결과·마이페이지로 가거나 용어 사전을 열면) 다시 보일 때 처음처럼 제목 → 아래 박스 순서로 천천히 떠오르게 되돌린다.
  // 그리는 중에 바로 되돌려야(effect 가 아니라) 돌아온 첫 화면에서 박스가 빠른 효과로 먼저 떠오르는 깜빡임이 없다
  const showHome = onHome && !glossaryPage
  const [prevShowHome, setPrevShowHome] = useState(showHome)
  if (prevShowHome !== showHome) {
    setPrevShowHome(showHome)
    if (!showHome) setModeSwitched(false)
  }

  // 화면이 바뀌면 맨 위부터 보여 준다 (한 페이지 안에서 내용만 바꾸므로 그대로 두면 이전 화면의 스크롤 위치에서 시작한다).
  // 새로고침도 맨 위부터: 브라우저가 스크롤 위치를 되살리지 않게 한다
  const jobScreen = !job ? 'loading' : job.state === 'review' || job.state === 'done' ? job.state : 'progress'
  const screen = needLogin ? 'login' : mypage ? 'mine' : usagePage ? 'usage' : jobId ? `${jobId}:${jobScreen}:${jobView || ''}` : unavailable ? 'unavailable' : 'home'
  useEffect(() => {
    if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual'
  }, [])
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [screen])
  const screenRef = useRef(screen)
  screenRef.current = screen

  // 용어 사전을 열면 맨 위부터, 숨겨진 화면에서 재생 중인 영상·소리는 멈춘다.
  // 닫고 같은 화면으로 돌아오면 열기 전 스크롤 위치로 (다른 화면이 되었으면 위의 맨 위로 올리기 그대로)
  useEffect(() => {
    if (glossaryPage) {
      document.querySelectorAll('.app-screen video, .app-screen audio').forEach((m) => { if (!m.paused) m.pause() })
      window.scrollTo(0, 0)
      return
    }
    const back = glossaryReturn.current
    glossaryReturn.current = null
    if (back && back.screen === screenRef.current) window.scrollTo(0, back.y)
  }, [glossaryPage])

  let main
  if (!auth.ready) {
    main = null // 로그인 확인 중: 빈 화면 (상단 바도 이때까지 감춰 둔다, TopNav ready)
  } else if (needLogin) {
    main = <LoginPanel forbidden={false} signup={Boolean(config && config.auth && config.auth.signup)} google={Boolean(config && config.auth && config.auth.supabase_url)} domains={(config && config.auth && Array.isArray(config.auth.signup_domains) && config.auth.signup_domains) || []} />
  } else if (loggedIn && forbidden) {
    main = <LoginPanel forbidden />
  } else if (unavailable) {
    main = <JobUnavailable onHome={startNew} />
  } else if (usagePage) {
    main = <UsagePage />
  } else if (mypage) {
    main = <MyPage jobs={myJobs} admin={admin} email={sessionEmail(auth.session)} onSelect={(id) => { setView('home'); select(id) }} onDelete={deleteJob} onDeleted={refreshJobs} />
  } else if (jobId && !job) {
    main = <p className="muted" role="status">작업 상태를 불러오는 중…{jobError && ` (${jobError})`}</p>
  } else if (job && job.state === 'review') {
    main = <OutlinePanel key={job.job_id} job={job} onApprove={approve} approving={approving} approveError={submitError} onBusyRetry={submitError === BUSY_RETRY_TEXT ? busyRetry : null} onRestart={backToForm}
      editing={jobView === 'outline'} onEditOpen={openOutlineEdit} onEditClose={closeOutlineEdit} onDirtyChange={setEditDirty} />
  } else if (job && job.state === 'done') {
    main = (
      <ResultPanel
        key={job.job_id} job={job} onNew={startNew} onRefresh={() => getJob(job.job_id).then(applyJob).catch(() => {})}
        view={jobView} onView={openView} onDirtyChange={setEditDirty}
        onContinue={job.can_continue ? () => continueFrom(job) : undefined}
        onRenamed={(name) => { setJob((j) => (j && j.job_id === job.job_id ? { ...j, name } : j)); refreshJobs() }}
      />
    )
  } else if (job) {
    main = (
      <ProgressPanel
        job={job}
        nowMs={nowMs}
        retryError={submitError}
        onCancel={cancel}
        disconnected={Boolean(jobError)}
        onRetry={retry}
        retrying={retryingId === job.job_id}
        onNew={startNew}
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
          const keepsOld = docForm.files.some((x) => continuedFiles.current.has(x)) // 불러온 이전 자료를 다 뺐으면 이어 만들기가 아니라 새 영상: fromJob 을 보내지 않는다
          const payload = { ...docForm, topic: '', fromJob: keepsOld ? continueFromId.current : null } // 주제 칸이 없어 늘 문서에서 정한다 (이어 만들기로 채워진 이전 주제도 보내지 않는다)
          submit(() => createDocJob(payload).then((created) => {
            writeDocForm(created.job_id, payload)
            formJobId.current = created.job_id
            return created
          }))
        }}
        submitting={submitting}
        submitError={submitError || jobError}
        onBusyRetry={submitError === BUSY_RETRY_TEXT ? busyRetry : null}
        onUsePptx={(f) => { setMode('deck'); setFile(f); setSubmitError('') }}
        continued={continued && docForm.files.some((x) => continuedFiles.current.has(x))} // 불러온 이전 자료가 하나라도 남아 있을 때만
        hasWorking={workingJobs.length > 0}
      />
    )
  } else {
    main = (
      <UploadPanel
        config={config}
        configError={configError}
        file={file}
        onFileChange={(f) => { setFile(f); setSubmitError('') }}
        onSubmit={() => {
          const target = file
          submit(() => createJob(target))
        }}
        submitting={submitting}
        submitError={submitError || jobError}
        onBusyRetry={submitError === BUSY_RETRY_TEXT ? busyRetry : null}
        hasWorking={workingJobs.length > 0}
      />
    )
  }

  return (
    <>
      <TopNav
        ready={auth.ready}
        user={loggedIn ? sessionEmail(auth.session) : null}
        onNew={() => { if (confirmLeave()) { setGlossaryOpen(false); startNew() } }}
        onMine={() => { if (confirmLeave()) { setGlossaryOpen(false); openMine() } }}
        onUsage={admin ? () => { if (confirmLeave()) { setGlossaryOpen(false); openUsage() } } : null}
        onGlossary={openGlossary} // 보던 화면을 숨기기만 하므로 "수정한 내용이 사라져요"를 묻지 않는다
        // 로그아웃이 실패하면 (인터넷 끊김 등) 대본 수정 화면에 그대로 남으니, "나가기로 함" 표시를 풀어 다음 새로고침·뒤로가기 때 다시 묻는다
        onSignOut={() => { if (confirmLeave()) signOut().finally(() => { leaveOk.current = false }) }}
      />
      <main className="app" data-mode-switched={modeSwitched && showHome ? '' : undefined}>
        {/* 용어 사전을 보는 동안 보던 화면은 숨기기만 한다 (지우면 대본 수정 중인 내용이 사라진다) */}
        <div className="app-screen" hidden={glossaryPage}>
        {/* 첫 화면은 제목·[문서로][PPT로]·박스를 한 화면 높이 이상으로 묶어, 아래 둘러보기는 늘 내려야 보이게 (styles.css .home-first).
            첫 화면이 아니면 display: contents 인 틀이라 예전 배치 그대로 */}
        <div className={onHome ? 'home-first' : 'app-screen'}>
        {onHome && (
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
        {onHome && (
          <div
            className="mode-switch rise rise-3" role="tablist" aria-label="만드는 방법" data-active={MODES.findIndex((m) => m.key === mode)}
            onKeyDown={(e) => { // 좌우 화살표로 탭 옮기기 (Home·End 는 처음과 끝)
              const at = MODES.findIndex((m) => m.key === mode)
              const to = { ArrowRight: (at + 1) % MODES.length, ArrowLeft: (at + MODES.length - 1) % MODES.length, Home: 0, End: MODES.length - 1 }[e.key]
              if (to === undefined) return
              e.preventDefault()
              setMode(MODES[to].key)
              setModeSwitched(true)
              setSubmitError('')
              e.currentTarget.querySelectorAll('[role="tab"]')[to]?.focus()
            }}
          >
            <span className="mode-indicator" aria-hidden="true" />
            {MODES.map((m) => (
              <button
                key={m.key} type="button" role="tab" className="chip" aria-selected={mode === m.key} tabIndex={mode === m.key ? 0 : -1}
                onClick={() => { setMode(m.key); setModeSwitched(true); setSubmitError('') }}
              >
                {m.label}
              </button>
            ))}
          </div>
        )}
        {main}
        </div>
        {/* 둘러보기는 첫 화면(올리기 화면)에서만 */}
        {onHome && <Gallery jobs={galleryJobs} selectedId={jobId} onSelect={select} mode={auth.required ? 'browse' : undefined} emptyText={auth.required ? '아직 공개된 영상이 없어요' : undefined}
          rise intro={auth.required ? '전체 공개된 영상을 볼 수 있어요' : ''} />}
        </div>
        {glossaryPage && (
          <div className="app-screen">
            <GlossaryPage onBack={closeGlossary} />
          </div>
        )}
      </main>
    </>
  )
}
