import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.jsx'
import ErrorBoundary from './ErrorBoundary.jsx'
import GlossaryPage from './components/GlossaryPage.jsx'
import MyPage from './components/MyPage.jsx'
import ResultPanel from './components/ResultPanel.jsx'
import SceneEditor from './components/SceneEditor.jsx'
import TopNav from './components/TopNav.jsx'

// 화면 미리 보기 (개발용): VITE_SCENE_EDIT_FAKE=1 npm run dev 로 띄우고 주소 끝에 #scene-edit-demo.
// 서버 없이 가짜 응답(sample_scenes.json)으로 화면만 연다. 기본 빌드에서는 이 분기가 빠진다.
// #scene-edit-error·#scene-edit-locked 는 대본 수정 화면의 불러오기 실패·고칠 수 없는 영상 안내.
// #glossary-demo 는 나만의 용어 사전 (가짜 목록, 로그인 없이).
// #mypage-demo 는 관리자 마이페이지 (가짜 영상 목록: 정렬 칩·🌐 전체 공개 먼저·카드 표시 확인용).
// #result-demo 는 결과 화면부터 (대본 수정 → [이대로 만들기] → 최종 영상 화면까지 이어 볼 수 있다), #final-demo 는 최종 영상 화면 바로, #example-demo 는 예시 결과 화면.
// 가짜 모드에서 주소 끝(#…)이 없거나 모르는 값이면 대본 수정 미리 보기를 연다 (로그인 화면·서버 설정을 거치지 않는다).
// 가짜 모드에서 원래 앱 화면이 필요하면 주소 끝에 #app. 가짜 모드가 아닌 빌드(공개 사이트)는 이 줄과 상관없다.
const FAKE = import.meta.env.VITE_SCENE_EDIT_FAKE === '1'
const DEMO = FAKE && ({ '#scene-edit-demo': 'edit', '#scene-edit-error': 'edit', '#scene-edit-locked': 'edit', '#result-demo': 'result', '#final-demo': 'final', '#example-demo': 'example', '#mypage-demo': 'mine', '#glossary-demo': 'glossary' }[window.location.hash]
  || (window.location.hash === '#app' ? null : 'edit'))
const FAKE_VIDEO = import.meta.env.VITE_SCENE_EDIT_FAKE_VIDEO
const DEMO_HASHES = ['#scene-edit-demo', '#scene-edit-error', '#scene-edit-locked', '#result-demo', '#final-demo', '#example-demo', '#mypage-demo', '#glossary-demo']
// 미리 보기 주소는 처음 불러올 때만 읽으므로, 열린 화면에서 주소 끝(#…)만 바꿔 미리 보기로 들어가거나 나올 때는 새로 불러온다
if (FAKE) {
  window.addEventListener('hashchange', () => {
    if (DEMO_HASHES.includes(window.location.hash) || DEMO) window.location.reload()
  })
}

// 미리 보기 강의 하나 (가짜 모드의 대본 수정 화면과 같은 영상)
function demoJob(kind = 'upload') {
  const lectures = [{ n: 1, video_url: FAKE_VIDEO || '', duration_sec: 232, scene_count: 7 }]
  return { job_id: 'demo', name: '미리 보기 강의', kind, flow: 'doc', state: 'done', result: { lectures } }
}

// 마이페이지 미리 보기: 관리자가 보는 내 영상·남의 공개·나만 보기, 앞에 이모지·기호가 붙은 제목, 쪽 넘기기를 볼 만큼의 영상·끝나지 못한 작업
function demoMyJobs() {
  const rows = [
    ['🎤 인터뷰 모음', 'public', 'mine', 1], ['사내 보안 수칙', 'private', 'mine', 2], ['AI 기초', 'public', 'public', 3],
    ['[공개] 회의 습관 5가지', 'public', 'mine', 4], ['기업이 원하는 AX 인재', 'private', 'other', 5], ['8조 중간보고', 'private', 'mine', 6],
    ['(예시) 발표 연습', 'public', 'public', 7], ['모래시계소프트 보안 교육', 'private', 'other', 8],
  ]
  const done = rows.map(([name, visibility, scope, day]) => ({
    job_id: `demo${day}`, name, state: 'done', kind: 'upload', visibility, scope, created_at: `2026-11-${String(21 - day).padStart(2, '0')}T09:00:00+09:00`,
    owner: scope === 'mine' ? 'me@example.com' : `user${day}@example.com`,
  }))
  // 쪽 넘기기 확인용: 다 만든 영상 6개 더 (내 영상 2쪽), 끝나지 못한 작업 13개 (한 쪽 10개라 2쪽)
  const more = Array.from({ length: 6 }, (_, i) => ({
    job_id: `demo-more${i}`, name: `추가 영상 ${i + 1}`, state: 'done', kind: 'upload', visibility: 'private', scope: 'mine',
    created_at: `2026-10-${String(20 - i).padStart(2, '0')}T09:00:00+09:00`, owner: 'me@example.com',
  }))
  const states = ['failed', 'review', 'running', 'failed', 'pending']
  const unfinished = Array.from({ length: 13 }, (_, i) => ({
    job_id: `demo-wip${i}`, name: `끝나지 못한 작업 ${i + 1}`, state: states[i % states.length], kind: 'upload', visibility: 'private', scope: 'mine',
    created_at: `2026-11-${String(22 - (i % 20)).padStart(2, '0')}T10:00:00+09:00`, owner: 'me@example.com',
  }))
  return [...done, ...more, ...unfinished]
}

// 마이페이지 미리 보기에서 카드를 누르면 그 제목의 결과 화면으로 (진짜 화면처럼 맨 위부터, 뒤로가기는 마이페이지로)
function DemoMine() {
  const [picked, setPicked] = useState(null)
  useEffect(() => {
    const onPop = () => setPicked(null)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  useEffect(() => { window.scrollTo(0, 0) }, [picked])
  const [gone, setGone] = useState(() => new Set()) // 미리 보기에서 휴지통으로 지운 작업 (화면에서만 뺀다)
  const jobs = demoMyJobs().filter((j) => !gone.has(j.job_id))
  if (picked) {
    const j = jobs.find((x) => x.job_id === picked)
    return <ResultPanel key={picked} job={{ ...demoJob(), job_id: picked, name: j ? j.name : '미리 보기 강의' }} onNew={() => window.history.back()} onRefresh={() => {}} />
  }
  return <MyPage jobs={jobs} admin email="me@example.com" onSelect={(id) => { window.history.pushState(null, '', window.location.hash); setPicked(id) }} onDelete={(id) => new Promise((ok) => setTimeout(() => { setGone((g) => new Set(g).add(id)); ok() }, 300))} onDeleted={() => {}} />
}

function demo() {
  if (DEMO === 'mine') return <DemoMine />
  if (DEMO === 'glossary') return <GlossaryPage onBack={() => { window.location.href = window.location.pathname }} />
  if (DEMO === 'edit') return <SceneEditor jobId="demo" title="미리 보기 강의" onClose={() => window.location.reload()} onSaved={() => {}} />
  return <ResultPanel job={demoJob(DEMO === 'example' ? 'example' : 'upload')} onNew={() => { window.location.href = window.location.pathname }} onRefresh={() => {}} initialFinal={DEMO === 'final'} />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
    {DEMO ? <><TopNav onNew={() => window.location.reload()} /><main className="app"><div className="app-screen"><div className="app-screen">{demo()}</div></div></main></> : <App />}
    </ErrorBoundary>
  </StrictMode>,
)
