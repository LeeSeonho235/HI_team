// 대본 수정 API의 가짜 모드 (VITE_SCENE_EDIT_FAKE=1 일 때만 api.js 가 불러온다). 서버 API가 들어오기 전 화면 개발용.
// docs/scene_edit/sample_scenes.json 을 메모리에 들고, check 는 화면 규칙으로 흉내 내고 edit 는 몇 초 뒤 성공으로 끝낸다.
// 영상 주소는 샘플을 만든 서버의 작업 번호라 다른 서버에서는 안 열린다. VITE_SCENE_EDIT_FAKE_VIDEO 에 내 영상 주소를 주면 그걸 쓴다
// (예: 개발 서버가 그대로 내주는 /tmp/jobs/<id>/4_lecture/lecture_1.mp4. 내용은 샘플과 달라도 시간 따라가기는 볼 수 있다).
import sample from '../../docs/scene_edit/sample_scenes.json'
import { countChars, fakeCheck } from './sceneScript.js'

const EDIT_MS = 4000
const FAKE_VIDEO = import.meta.env.VITE_SCENE_EDIT_FAKE_VIDEO
const data = structuredClone(sample)
if (FAKE_VIDEO) data.lectures.forEach((l) => { l.video_url = FAKE_VIDEO })
let edit = null // {state, scene, error} — 서버의 GET /api/jobs/{id} 의 edit 필드 흉내

const delay = (ms) => new Promise((r) => setTimeout(r, ms))
const fail = (code, status) => Object.assign(new Error(code), { code, status })
const sceneOf = (n) => data.scenes.find((s) => s.n === Number(n)) || null

// 안내 화면 미리 보기: #scene-edit-error 는 불러오기 실패, #scene-edit-locked 는 고칠 수 없는 영상, #scene-edit-real 은 진짜 음성 영상
export async function getScenes() {
  await delay(300)
  if (window.location.hash === '#scene-edit-error') throw fail('network_error', 0)
  if (window.location.hash === '#scene-edit-locked') return { ...structuredClone(data), editable: false, reason: 'real_edit_not_supported' }
  if (window.location.hash === '#scene-edit-real') return { ...structuredClone(data), real: true, limits: { ...data.limits, real_edit_max_chars: 600, real_edit_max_count: 5 } }
  return structuredClone(data)
}

export async function getEditState() {
  await delay(100)
  return edit && { ...edit }
}

export async function checkScene(_jobId, n, script) {
  await delay(300)
  const scene = sceneOf(n)
  if (!scene) throw fail('scene_out_of_range', 404)
  const res = fakeCheck(script, scene, data.limits)
  if (window.location.hash !== '#scene-edit-real') return res
  const newChars = script.trim() === scene.script ? 0 : countChars(script)
  return { ...res, tts: { mode: 'real', new_chars: newChars, exceeded: newChars > 600 ? ['edit_chars_exceeded'] : [] } }
}

export async function editScene(jobId, n, script) {
  await delay(300)
  const scene = sceneOf(n)
  if (!scene) throw fail('scene_out_of_range', 404)
  if (edit && edit.state === 'running') throw fail('edit_busy', 409)
  const res = fakeCheck(script, scene, data.limits)
  if (!res.ok) throw fail('script_invalid', 422)
  edit = { state: 'running', scene: scene.n, error: null }
  setTimeout(() => finish(scene, script), EDIT_MS)
  return { job_id: jobId, state: 'running' }
}

// 대본만 바꾸고 기록을 하나 늘린다 (영상 길이와 cues 는 그대로: 가짜 모드는 영상을 다시 만들지 않는다)
function finish(scene, script) {
  const before = scene.chars
  scene.script = script.trim()
  scene.chars = countChars(scene.script)
  scene.edited = scene.script !== scene.original_script
  const n = data.edits.history.length + 1
  data.edits.history.push({
    n, scene: scene.n, before_chars: before, after_chars: scene.chars, rendered_scenes: [scene.n],
    state: 'done', finished_at: new Date().toISOString(),
  })
  data.edits.count = n
  edit = { state: 'done', scene: scene.n, error: null }
}
