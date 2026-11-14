import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.jsx'
import ErrorBoundary from './ErrorBoundary.jsx'
import ResultPanel from './components/ResultPanel.jsx'
import SceneEditor from './components/SceneEditor.jsx'
import TopNav from './components/TopNav.jsx'

// 화면 미리 보기 (개발용): VITE_SCENE_EDIT_FAKE=1 npm run dev 로 띄우고 주소 끝에 #scene-edit-demo.
// 서버 없이 가짜 응답(sample_scenes.json)으로 화면만 연다. 기본 빌드에서는 이 분기가 빠진다.
// #scene-edit-error·#scene-edit-locked 는 대본 수정 화면의 불러오기 실패·고칠 수 없는 영상 안내.
// #result-demo 는 결과 화면부터 (대본 수정 → [이대로 만들기] → 최종 영상 화면까지 이어 볼 수 있다), #final-demo 는 최종 영상 화면 바로, #example-demo 는 예시 결과 화면.
const FAKE = import.meta.env.VITE_SCENE_EDIT_FAKE === '1'
const DEMO = FAKE && { '#scene-edit-demo': 'edit', '#scene-edit-error': 'edit', '#scene-edit-locked': 'edit', '#result-demo': 'result', '#final-demo': 'final', '#example-demo': 'example' }[window.location.hash]
const FAKE_VIDEO = import.meta.env.VITE_SCENE_EDIT_FAKE_VIDEO

// 미리 보기 강의 하나 (가짜 모드의 대본 수정 화면과 같은 영상)
function demoJob(kind = 'upload') {
  const lectures = [{ n: 1, video_url: FAKE_VIDEO || '', duration_sec: 232, scene_count: 7 }]
  return { job_id: 'demo', name: '미리 보기 강의', kind, flow: 'doc', state: 'done', result: { lectures } }
}

function demo() {
  if (DEMO === 'edit') return <SceneEditor jobId="demo" title="미리 보기 강의" onClose={() => window.location.reload()} onSaved={() => {}} />
  return <ResultPanel job={demoJob(DEMO === 'example' ? 'example' : 'upload')} onNew={() => { window.location.href = window.location.pathname }} onRefresh={() => {}} initialFinal={DEMO === 'final'} />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
    {DEMO ? <><TopNav onNew={() => window.location.reload()} /><main className="app">{demo()}</main></> : <App />}
    </ErrorBoundary>
  </StrictMode>,
)
