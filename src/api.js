// 서버 호출은 모두 이 파일에서만 한다. 경로는 항상 /api/... (개발 서버의 Vite proxy가 FastAPI로 넘긴다).
// 로그인이 켜진 서버(auth.js)에서는 요청마다 X-Auth-Token 헤더에 access token 을 싣는다 (Authorization 은 사이트 비밀번호가 쓴다). 꺼져 있으면 예전과 같다.

import { getAccessToken, notifyUnauthorized } from './auth'
import { responseErrorCode } from './lib/format'

export class ApiError extends Error {
  constructor(code, status, exceeded) {
    super(code)
    this.code = code // 서버의 짧은 오류 식별자(busy, bad_extension ...) 또는 network_error
    this.status = status
    this.exceeded = exceeded // estimate_exceeded 일 때 넘은 상한의 코드 목록 (하루 한도 소진과 자료가 너무 긴 경우를 구분한다)
  }
}

async function request(path, options) {
  let res
  try {
    const token = await getAccessToken()
    res = await fetch(path, token ? { ...options, headers: { ...(options && options.headers), 'X-Auth-Token': token } } : options)
  } catch {
    throw new ApiError('network_error', 0)
  }
  let body = null
  try {
    body = await res.json()
  } catch {
    // JSON이 아닌 응답은 아래에서 상태 코드로만 판단한다
  }
  if (res.status === 401 && body && (body.error === 'login_required' || body.error === 'invalid_token')) notifyUnauthorized()
  if (!res.ok) {
    const err = new ApiError(responseErrorCode(body, res.status), res.status, body && Array.isArray(body.exceeded) ? body.exceeded : undefined)
    if (body && Array.isArray(body.invalid)) err.invalid = body.invalid // bad_viewers: 서버가 받지 않은 이메일 (보낸 글 그대로)
    throw err
  }
  return body
}

// 사이트에서 만드는 영상에는 항상 자막을 넣는다 (교육 영상). 서버 기본값(off)은 그대로이고 여기서만 정한다
const SUBTITLES = 'burn'

export const getConfig = () => request('/api/config')
// admin: 로그인이 켜진 서버에서 관리자인지 (마이페이지가 모두의 영상을 보여 줄지). 꺼진 서버는 false
export const listJobs = () => request('/api/jobs').then((b) => ({ jobs: b.jobs, admin: Boolean(b.admin) }))
export const getJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}`)
export const createJob = (file) => {
  const form = new FormData()
  form.append('file', file) // 서버는 file 필드 하나만 받는다
  form.append('subtitles', SUBTITLES)
  return request('/api/jobs', { method: 'POST', body: form })
}
// 흐름 B: 문서 파일 1개 이상 + 주제·분량(선택) → 목차까지 만들고 확인을 기다린다 (audience 는 API 만 받고 화면은 보내지 않는다)
export const createDocJob = ({ topic, audience, minutes, files, fromJob }) => {
  const form = new FormData()
  if (topic) form.append('topic', topic) // 비우면 서버가 문서에서 정한다
  if (audience) form.append('audience', audience)
  if (minutes) form.append('minutes', String(minutes))
  if (fromJob) form.append('from_job', fromJob) // 이어 만들기: 서버가 새로 올린 파일을 가려 목차에 표시한다
  for (const f of files || []) form.append('files', f)
  return request('/api/doc-jobs', { method: 'POST', body: form })
}
// 이어서 만들기: 이전 문서 작업의 주제·분량·원본 파일을 받아 문서 화면을 채울 값으로 돌려준다 ({ topic, minutes, files: File[] }).
// 서버는 읽어 주기만 한다 (새 작업을 만들지 않는다). 하나라도 받지 못하면 던진다. 파일은 올린 원래 이름으로 만든다
async function fetchInput(jobId, n, name) {
  let res
  try {
    const token = await getAccessToken()
    res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/inputs/${n}`, token ? { headers: { 'X-Auth-Token': token } } : undefined)
  } catch {
    throw new ApiError('network_error', 0)
  }
  if (!res.ok) throw new ApiError('bad_response', res.status)
  return new File([await res.blob()], name)
}
// 받을 때 서버가 만드는 파일(PPT로 만든 영상의 PPT, 몇 초 걸림)을 끝까지 받아 Blob 으로 돌려준다.
// <a download> 로 두면 만드는 동안 브라우저에 아무 표시가 없어 여러 번 누르게 되고, 누른 만큼 파일이 생긴다
export async function fetchDownload(url) {
  let res
  try {
    const token = await getAccessToken()
    res = await fetch(url, token ? { headers: { 'X-Auth-Token': token } } : undefined)
  } catch {
    throw new ApiError('network_error', 0)
  }
  if (!res.ok) {
    let body = null
    try { body = await res.json() } catch { /* 상태 코드로만 판단 */ }
    throw new ApiError(responseErrorCode(body, res.status), res.status)
  }
  return res.blob()
}
export async function getContinueForm(jobId) {
  const info = await request(`/api/jobs/${encodeURIComponent(jobId)}/inputs`)
  const files = await Promise.all((info.files || []).map((f) => fetchInput(jobId, f.n, f.name)))
  return { topic: info.topic || '', minutes: info.minutes, files }
}
// 문서 화면의 추천 분량: 파일만 보내면 서버가 읽어 계산만 한다 (작업을 만들지 않는다, 외부 호출 없음)
// 응답: { minutes, points, over } 또는 읽을 글이 없으면 { minutes: null, reason }
export const recommendDocMinutes = (files) => {
  const form = new FormData()
  for (const f of files) form.append('files', f)
  return request('/api/doc-recommend', { method: 'POST', body: form })
}
// PPT 화면의 예상 영상 길이: 파일만 보내면 서버가 슬라이드 수를 세어 { slides, minutes } 를 돌려준다 (작업을 만들지 않는다)
export const estimateDeck = (file) => {
  const form = new FormData()
  form.append('file', file)
  return request('/api/deck-estimate', { method: 'POST', body: form })
}
// 개발 미리 보기: 가짜 모드(VITE_SCENE_EDIT_FAKE=1)에서 주소에 ?ocr-demo 가 있으면 스캔본 PDF가 있었던 것처럼 OCR 안내를 띄운다
const OCR_DEMO = import.meta.env.VITE_SCENE_EDIT_FAKE === '1' && new URLSearchParams(window.location.search).has('ocr-demo')
export const getOutline = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline`)
  .then((o) => (OCR_DEMO ? { ...o, scanned_files: ['스캔본_보안교육.pdf'] } : o))
// 멈춘 작업을 같은 작업에서 이어서 다시 만든다 (본문 없음). 이어서 만들 수 없는 작업은 서버가 not_retryable 로 거절한다
export const retryJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: 'POST' })
// 영상 제목 저장 (서버가 정리해서 돌려준 이름을 쓴다)
export const renameJob = (jobId, name) => request(`/api/jobs/${encodeURIComponent(jobId)}/name`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
})
// 수강 (server/api/learning.py): 설정 {required, quiz} 은 만든 사람·관리자만, 기록·답은 볼 수 있는 사람 누구나, 현황은 만든 사람·관리자만
const jsonPost = (path, body) => request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const lecturePath = (jobId, n) => `/api/jobs/${encodeURIComponent(jobId)}/lectures/${encodeURIComponent(n)}`
// 가짜 모드(VITE_SCENE_EDIT_FAKE=1)의 시청자 명단 미리 보기 작업(src/main.jsx #viewer-list-demo …)만 가짜 응답 (lib/learningFake.js). 다른 작업은 그대로
const learnFake = (jobId) => import.meta.env.VITE_SCENE_EDIT_FAKE === '1' && String(jobId).startsWith('demo-viewers')
const fakeLearning = (fn) => import('./lib/learningFake.js').then(fn).catch(rethrow)
export const getLearn = (jobId, n) => (learnFake(jobId) ? fakeLearning((f) => f.getLearn(jobId, n)) : request(`${lecturePath(jobId, n)}/learn`))
export const setLearning = (jobId, body) => (learnFake(jobId) ? fakeLearning((f) => f.setLearning(jobId, body))
  : jsonPost(`/api/jobs/${encodeURIComponent(jobId)}/learning`, body))
export const reportWatch = (jobId, n, position) => (learnFake(jobId) ? fakeLearning((f) => f.reportWatch(jobId, n, position))
  : jsonPost(`${lecturePath(jobId, n)}/watch`, { position }))
export const answerQuiz = (jobId, n, id, choice) => jsonPost(`${lecturePath(jobId, n)}/quiz/answer`, { id, choice })
// 수강 현황. 로그인이 켜진 서버는 시청자 명단 viewers 도 온다 (명단을 받는 주소는 이것뿐이다)
export const getLearningReport = (jobId) => (learnFake(jobId) ? fakeLearning((f) => f.getReport(jobId))
  : request(`/api/jobs/${encodeURIComponent(jobId)}/learning/report`))
// 시청자 명단 바꾸기 (로그인이 켜진 서버, 만든 사람·관리자만). 이메일은 본문으로만 보낸다 (주소에 넣으면 접속 기록에 남는다)
// 넣기 → {viewers, added, existing}, 빼기 → {viewers, removed}. 틀린 이메일은 bad_viewers (err.invalid), 200명을 넘으면 viewers_too_many
const viewersPath = (jobId) => `/api/jobs/${encodeURIComponent(jobId)}/learning/viewers`
export const addViewers = (jobId, emails) => (learnFake(jobId) ? fakeLearning((f) => f.changeViewers(jobId, { add: emails }))
  : jsonPost(viewersPath(jobId), { add: emails }))
export const removeViewer = (jobId, email) => (learnFake(jobId) ? fakeLearning((f) => f.changeViewers(jobId, { remove: email }))
  : jsonPost(viewersPath(jobId), { remove: email }))
// 사용량·비용 (server/api/usage_report.py): month 는 'YYYY-MM' (없으면 이번 달). 로그인이 켜진 서버는 관리자만
export const getUsage = (month) => request(`/api/usage${month ? `?month=${encodeURIComponent(month)}` : ''}`)
// 달 예산 저장 (원, 0 = 제한 없음). 응답은 이번 달 getUsage 와 같다. 권한도 같다
export const setUsageBudget = (krw) => jsonPost('/api/usage/budget', { krw })
// 영어 자막 (server/api/translate.py): 한국어 자막 줄을 영어로 (시각은 그대로). 만든 사람·관리자만. 저장된 것이 있으면 호출 없이 그대로
export const translateLecture = (jobId, n, lang = 'en') => request(`/api/jobs/${encodeURIComponent(jobId)}/lectures/${encodeURIComponent(n)}/translate`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lang }),
})
export const getTranslation = (jobId, n, lang = 'en') => request(`/api/jobs/${encodeURIComponent(jobId)}/lectures/${encodeURIComponent(n)}/translation/${lang}`)
// 만드는 중인 내 작업 취소 (본문 없음). 대본 수정 중인 작업은 서버가 거절한다 (not_cancellable)
export const cancelJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
// 만들다 만 내 작업 지우기 (본문 없음). 다 만든 영상·예시·대본 수정 중인 작업, 멈추지 못한 작업은 서버가 거절한다 (not_deletable)
export const deleteJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' })
export const approveJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/approve`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subtitles: SUBTITLES }),
})
// 목차 확인 화면의 표시(수정됨·직접 추가)와 편집용: GET /outline 내용 + 섹션·핵심 내용 id, mark, editable, base_sha256
export const getOutlineEdit = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline/edit`)
// 목차 확인 화면의 수정하기 저장: {base_sha256, title, objectives, sections}. 승인은 하지 않는다 (승인은 approveJob 그대로)
export const saveOutline = (jobId, body) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline`, {
  method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

// 목차 확인 화면의 "N분으로 바꾸기": {base_sha256, minutes}. 목차의 분량만 바꾼다 (핵심 내용·승인은 그대로)
export const changeOutlineMinutes = (jobId, body) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline/minutes`, {
  method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

// 대본 수정 화면 (SceneEditor): 대본 본문은 이 편집용 주소에서만 받는다 (작업 목록·상태 응답에는 없다). 계약: docs/scene_edit/README.md
// VITE_SCENE_EDIT_FAKE=1 일 때만 가짜 응답(lib/sceneEditFake.js)을 쓰고, 기본값은 진짜 API다.
const SCENE_EDIT_FAKE = import.meta.env.VITE_SCENE_EDIT_FAKE === '1'
const fake = () => import('./lib/sceneEditFake.js')
const sceneUrl = (jobId, n, action) => `/api/jobs/${encodeURIComponent(jobId)}/scenes/${encodeURIComponent(n)}/${action}`
// noCue(선택): 일부러 강조를 뺀 마커 번호 ["e3"]. undefined 면 보내지 않는다 (서버가 저장된 것 그대로 쓴다)
const postScript = (url, script, noCue) => request(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ script, ...(noCue !== undefined ? { no_cue: noCue } : {}) }),
})
export const getScenes = (jobId) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getScenes(jobId))
  : request(`/api/jobs/${encodeURIComponent(jobId)}/scenes`))
// [검사]: 저장하지 않는다. {ok, changed, chars, target_chars, errors, warnings} (숫자만, 문구는 화면이 만든다)
export const checkScene = (jobId, n, script, noCue) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.checkScene(jobId, n, script)).catch(rethrow)
  : postScript(sceneUrl(jobId, n, 'check'), script, noCue))
// [저장하고 이 씬 다시 만들기]: 202 {job_id, state: running}. 진행은 getEditState 로 본다
// subtitle(선택): 자막 크기 {scale}. 없으면 본문이 지금과 같은 {script}, 있으면 {script?, subtitle} (script 가 없으면 크기만 바꾼다)
// placement(선택): 화면 배치 {title|body|image: {dx, dy, s}} ({} 이면 기본 자리로). 있으면 본문에 더한다 (script 가 없으면 배치만 바꾼다)
// screen(선택): 화면 글 {title?, bullets?, columns?, texts?, hub?, badge?, labels?} (바뀐 칸만). 본문에 그대로 펼친다
export const editScene = (jobId, n, script, subtitle, noCue, placement, screen) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.editScene(jobId, n, script)).catch(rethrow)
  : subtitle === undefined && placement === undefined && !screen ? postScript(sceneUrl(jobId, n, 'edit'), script, noCue)
    : postEdit(sceneUrl(jobId, n, 'edit'), script, subtitle, noCue, placement, screen))
const postEdit = (url, script, subtitle, noCue, placement, screen) => request(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    ...(script !== undefined ? { script } : {}), ...(subtitle !== undefined ? { subtitle } : {}),
    ...(noCue !== undefined ? { no_cue: noCue } : {}), ...(placement !== undefined ? { placement } : {}), ...screen,
  }),
})
// [화면 배치] 편집 화면: 렌더러 Scene 에 넘길 props(소리·강조 시각 없음)와 가장 넓은 자막 한 줄 {props, placeable, subtitle_line}
export const getStage = (jobId, n) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getStage(jobId, n)).catch(rethrow)
  : request(sceneUrl(jobId, n, 'stage')))
// 가짜 모드인지 (가짜 모드는 화면 배치를 만들지 않는다: [이대로 만들기]만 막는다)
export const isSceneEditFake = () => SCENE_EDIT_FAKE
// 음성처럼 JSON 이 아닌 응답: 성공하면 Response, 실패하면 request() 와 같은 ApiError
async function requestRaw(path, options = {}) {
  let res
  try {
    const token = await getAccessToken()
    res = await fetch(path, { ...options, headers: { ...options.headers, ...(token ? { 'X-Auth-Token': token } : {}) } })
  } catch {
    throw new ApiError('network_error', 0)
  }
  if (res.ok) return res
  let body = null
  try {
    body = await res.json()
  } catch {
    // JSON이 아닌 오류 응답은 상태 코드로만
  }
  if (res.status === 401 && body && (body.error === 'login_required' || body.error === 'invalid_token')) notifyUnauthorized()
  throw new ApiError(responseErrorCode(body, res.status), res.status, body && Array.isArray(body.exceeded) ? body.exceeded : undefined)
}

// 고친 문장 하나 미리듣기 (스피커): {bytes: ArrayBuffer, mode: real|mock, cached}.
// 가짜 모드는 {speech: 문장, mode: 'fake'} (화면이 브라우저 음성으로 읽는다)
export async function speakSentence(jobId, n, text) {
  if (SCENE_EDIT_FAKE) return fake().then((f) => f.speakSentence(jobId, n, text)).catch(rethrow)
  const res = await requestRaw(sceneUrl(jobId, n, 'speak'), {
    method: 'POST', body: JSON.stringify({ text }), headers: { 'Content-Type': 'application/json' },
  })
  return { bytes: await res.arrayBuffer(), mode: res.headers.get('X-Speak-Mode') || 'real', cached: res.headers.get('X-Speak-Cached') === '1' }
}

// 용어 사전의 읽는 법 미리 듣기 (▶): {bytes: ArrayBuffer, mode: real|mock, cached}. mock 서버는 무음이라 화면이 브라우저 음성으로 대신 읽는다.
// 가짜 모드는 {speech: 글, mode: 'fake'}
export async function speakGlossary(text) {
  if (SCENE_EDIT_FAKE) return fake().then((f) => f.speakGlossary(text)).catch(rethrow)
  const res = await requestRaw('/api/glossary/speak', {
    method: 'POST', body: JSON.stringify({ text }), headers: { 'Content-Type': 'application/json' },
  })
  return { bytes: await res.arrayBuffer(), mode: res.headers.get('X-Speak-Mode') || 'real', cached: res.headers.get('X-Speak-Cached') === '1' }
}

// AI 도우미: 제안(미리보기, 영상은 만들지 않는다)과 적용(202, 진행은 getEditState). 가짜 모드에는 도우미가 없다 (설정 안 됨으로 보인다)
const assistRequest = (jobId, n, action, body) => (SCENE_EDIT_FAKE
  ? Promise.reject(new ApiError('assist_not_configured', 503))
  : request(sceneUrl(jobId, n, action), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }))
// 사진(File 한 장)이 있으면 multipart (prompt, image), 사진 빼기는 removeImage: true (JSON).
// baseScript: 그 장면의 고친 대본 (있을 때만 base_script 로 보낸다. 없으면 본문은 예전 그대로)
// baseNoCue: 그 고친 대본에서 일부러 뺀 강조 ["e3"] (고친 대본을 보낼 때만, 사진을 함께 보내면 쓰지 않는다)
export function suggestAssist(jobId, n, prompt, { image = null, removeImage = false, baseScript = null, baseNoCue = undefined } = {}) {
  const base = typeof baseScript === 'string' ? { base_script: baseScript, ...(Array.isArray(baseNoCue) ? { base_no_cue: baseNoCue } : {}) } : {}
  if (!image) return assistRequest(jobId, n, 'assist', removeImage ? { prompt, remove_image: true, ...base } : { prompt, ...base })
  if (SCENE_EDIT_FAKE) return Promise.reject(new ApiError('assist_not_configured', 503))
  const form = new FormData()
  form.append('prompt', prompt)
  if (base.base_script !== undefined) form.append('base_script', base.base_script)
  form.append('image', image, image.name)
  return request(sceneUrl(jobId, n, 'assist'), { method: 'POST', body: form })
}
// 되돌리기: 도우미 [적용] 직전의 그 장면으로 (202, 진행은 getEditState). 적용 뒤에 직접 고쳤으면 force: true 가 있어야 한다
export const undoAssist = (jobId, n, force = false) => assistRequest(jobId, n, 'assist/undo', force ? { force: true } : {})
// edit: 미리보기에서 고친 대본·표 칸 {script?, bullets?, columns?, texts?} (있을 때만 보낸다. 서버가 제안을 만들 때와 같은 규칙으로 다시 검사한다)
// [대본도 맞추기]: 미리보기에서 고친 표(edit)에 맞게 다시 쓴 대본 {script} (마커 {{eN}} 그대로). 제안·영상은 바뀌지 않는다
export const syncAssistScript = (jobId, n, proposalId, edit) => assistRequest(jobId, n, 'assist/sync-script', { proposal_id: proposalId, edit })
export const applyAssist = (jobId, n, proposalId, edit = null) => assistRequest(jobId, n, 'assist/apply', edit ? { proposal_id: proposalId, edit } : { proposal_id: proposalId })

// 다시 만드는 진행: GET /api/jobs/{id} 의 edit 필드 {state, scene, error} (없으면 null)
export const getEditState = (jobId) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getEditState(jobId))
  : getJob(jobId).then((j) => j.edit || null))
function rethrow(e) {
  throw e instanceof ApiError ? e : new ApiError(e.code || 'bad_response', e.status || 0)
}

// 읽는 법(발음) 수정 (SceneEditor 의 발음 교정): 대본·음성 글자는 이 주소에서만 받는다. 계약: docs/Architecture.md "읽는 법(발음) 수정 웹 API"
// entries: {"낱말": "읽는 법" | null(지우기)}. 가짜 모드는 대본 수정과 같은 VITE_SCENE_EDIT_FAKE
const pronUrl = (jobId, action = '') => `/api/jobs/${encodeURIComponent(jobId)}/pronunciation${action}`
const postEntries = (url, entries) => request(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entries }),
})
// {editable, reason, glossary: {낱말: 읽는 법}, added: [이 영상에서 고친 낱말], before: {고친 낱말: 처음 읽는 법 (원래 있던 낱말만)},
//  scenes: [{n, text, speech_text, replacements (고유어 숫자는 빠진다)}], unsure: [{word, kind, hint, count, scenes}]}
export const getPronunciation = (jobId) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getPronunciation(jobId))
  : request(pronUrl(jobId)))
// [검사]: 저장하지 않는다. {ok, scenes(바뀌는 씬), errors, tts?}
// detail: true 면 낱말별 이유(reasons)도 받는다 (안 켜면 예전과 같은 요청)
export const checkPronunciation = (jobId, entries, detail = false) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.checkPronunciation(jobId, entries, detail)).catch(rethrow)
  : detail ? request(pronUrl(jobId, '/check'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entries, detail: true }),
  }) : postEntries(pronUrl(jobId, '/check'), entries))
// [저장]: 바뀌는 씬이 있으면 {state: running, scenes} (진행은 getEditState), 없으면 {state: done, changed: false}
// account: true 면 계정(회사) 용어집에도 저장 (다음에 올리는 영상부터 자동)
// rebuild: false 면 고친 대본이 있을 때처럼 저장만 한다 (그 씬들은 stale 로 남고 [이대로 만들기]와 함께 다시 만든다). 안 보내면 예전과 같다
export const savePronunciation = (jobId, entries, account = false, rebuild = true) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.savePronunciation(jobId, entries, account, rebuild)).catch(rethrow)
  : request(pronUrl(jobId), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entries, account, ...(rebuild ? {} : { rebuild: false }) }),
  }))
// 저장만 해 둔 읽는 법이 아직 안 만들어진 씬: {stale: [씬 번호], tts?: {new_chars, batches: [{scenes, new_chars}], edits_used, edits_max, exceeded}}
// extraChars·extraEdits: 같이 만들 고친 씬들이 쓸 글자·횟수 (한도를 합쳐서 본다)
export const getStalePronunciation = (jobId, extraChars = 0, extraEdits = 0) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getStalePronunciation(jobId, extraChars, extraEdits))
  : request(`${pronUrl(jobId, '/stale')}?extra_chars=${extraChars}&extra_edits=${extraEdits}`))
// 낡은 씬 중 고른 씬만 다시 만든다 ({state: running}, 진행은 getEditState)
export const rebuildStalePronunciation = (jobId, scenes) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.rebuildStalePronunciation(jobId, scenes)).catch(rethrow)
  : request(pronUrl(jobId, '/rebuild'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scenes }),
  }))
// 계정(회사) 용어집: {glossary: {낱말: 읽는 법}, display?: {낱말: 표시 글자}, max_entries} (display 는 있을 때만). 로그인이 꺼진 서버는 공용 하나.
// 저장 entries 값: "읽는 법"(문자열, 옛 모양) | null(지우기) | {say, display}(둘 다 바꾸기, 비운 칸은 null)
export const getGlossary = () => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.getGlossary())
  : request('/api/glossary'))
export const saveGlossary = (entries) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.saveGlossary(entries)).catch(rethrow)
  : postEntries('/api/glossary', entries))

// 공개 범위 (docs/visibility/README.md): 'private'(나만 보기) | 'public'(전체 공개). 만든 사람과 관리자만 바꿀 수 있다 (남은 404)
export const setVisibility = (jobId, visibility) => request(`/api/jobs/${encodeURIComponent(jobId)}/visibility`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ visibility }),
})

// 용어 사전 [새 용어 추가]의 추천 읽는 법: {word, hints: [읽기...]} (발음 교정의 추천과 같은 목록, 저장하지 않는다)
export const getGlossaryHints = (word) => (SCENE_EDIT_FAKE
  ? fake().then((f) => f.glossaryHints(word)).catch(rethrow)
  : request(`/api/glossary/hints?word=${encodeURIComponent(word)}`))
