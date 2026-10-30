import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.jsx'
import SceneEditor from './components/SceneEditor.jsx'

// 대본 수정 화면 미리 보기 (개발용): VITE_SCENE_EDIT_FAKE=1 npm run dev 로 띄우고 주소 끝에 #scene-edit-demo.
// 서버 없이 가짜 응답(sample_scenes.json)으로 화면만 연다. 기본 빌드에서는 이 분기가 빠진다.
const SCENE_EDIT_DEMO = import.meta.env.VITE_SCENE_EDIT_FAKE === '1' && window.location.hash === '#scene-edit-demo'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {SCENE_EDIT_DEMO
      ? <main className="app"><SceneEditor jobId="demo" onClose={() => window.location.reload()} onSaved={() => {}} /></main>
      : <App />}
  </StrictMode>,
)
