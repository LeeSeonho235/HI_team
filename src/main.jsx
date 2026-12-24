import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.jsx'
import ErrorBoundary from './ErrorBoundary.jsx'
import GlossaryPage from './components/GlossaryPage.jsx'
import LoginPanel from './components/LoginPanel.jsx'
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
// 링크 공개 (docs/visibility/README.md): #link-owner-demo 는 만든 사람의 결과 화면(🔗 링크 공개 + [링크 복사]), #link-viewer-demo 는 링크로 받은 사람의 결과 화면.
// 시청자 명단 (docs/visibility/README.md "시청자 명단"): #viewer-list-demo 는 링크 공개 + 명단 20명(완료 12·보는 중 3·안 봄 5)과 명단 외,
// #viewer-list-private-demo 는 나만 보기인데 명단이 있을 때의 경고, #viewer-list-empty-demo 는 명단이 없을 때. [수강 현황]을 누른다 (가짜 응답: lib/learningFake.js)
// 로그인 화면은 주소의 #job 을 읽으므로 해시 대신 ?demo=login (예: ?demo=login#job=<32자리>). 카카오톡 안내는 브라우저 이름에 KAKAOTALK 이 있을 때만 보인다
const FAKE = import.meta.env.VITE_SCENE_EDIT_FAKE === '1'
const QUERY_DEMO = FAKE && new URLSearchParams(window.location.search).get('demo') === 'login' ? 'login' : null
const DEMO = FAKE && (QUERY_DEMO || { '#scene-edit-demo': 'edit', '#scene-edit-error': 'edit', '#scene-edit-locked': 'edit', '#result-demo': 'result', '#final-demo': 'final', '#example-demo': 'example', '#mypage-demo': 'mine', '#glossary-demo': 'glossary', '#link-owner-demo': 'link-owner', '#link-viewer-demo': 'link-viewer', '#viewer-list-demo': 'viewers', '#viewer-list-private-demo': 'viewers-private', '#viewer-list-empty-demo': 'viewers-empty' }[window.location.hash]
  || (window.location.hash === '#app' ? null : 'edit'))
const FAKE_VIDEO = import.meta.env.VITE_SCENE_EDIT_FAKE_VIDEO
const DEMO_HASHES = ['#scene-edit-demo', '#scene-edit-error', '#scene-edit-locked', '#result-demo', '#final-demo', '#example-demo', '#mypage-demo', '#glossary-demo', '#link-owner-demo', '#link-viewer-demo',
  '#viewer-list-demo', '#viewer-list-private-demo', '#viewer-list-empty-demo']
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
    ['신입 온보딩 안내', 'link', 'mine', 0], ['협력사 안전 교육', 'link', 'other', -1], // 링크 공개 (🔗, 최신이라 첫 쪽)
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

// 링크 공개 영상의 결과 화면: 만든 사람(can_edit)과 링크로 받은 사람. 받은 사람에게는 PPT·영상 받기·[대본 보기]가 없어야 한다 (PPT 주소를 일부러 넣어 둔다)
function demoLinkJob(owner) {
  const base = demoJob()
  return { ...base, job_id: 'c'.repeat(32), name: '신입 온보딩 안내', visibility: 'link', owner: owner ? 'me@example.com' : 'alice@example.com', can_edit: owner,
    result: { ...base.result, pptx: { slides: 7, url: `/api/jobs/${'c'.repeat(32)}/deck.pptx` } } }
}

// 시청자 명단 미리 보기: 만든 사람의 결과 화면. 작업 번호가 demo-viewers 로 시작하면 api.js 가 수강 응답을 가짜(lib/learningFake.js)로 준다
function demoViewerJob(kind) {
  const base = demoJob()
  return { ...base, job_id: kind === 'viewers' ? 'demo-viewers' : `demo-${kind}`, name: '신입 온보딩 안내', visibility: kind === 'viewers-private' ? 'private' : 'link',
    owner: 'me@example.com', can_edit: true }
}

function demo() {
  if (DEMO === 'login') return <LoginPanel forbidden={false} signup google />
  if (DEMO === 'link-owner' || DEMO === 'link-viewer') {
    return <ResultPanel job={demoLinkJob(DEMO === 'link-owner')} onNew={() => { window.location.href = window.location.pathname }} onRefresh={() => {}} />
  }
  if (DEMO === 'viewers' || DEMO === 'viewers-private' || DEMO === 'viewers-empty') {
    return <ResultPanel job={demoViewerJob(DEMO)} onNew={() => { window.location.href = window.location.pathname }} onRefresh={() => {}} />
  }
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
