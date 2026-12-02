// 대본 수정 API의 가짜 모드 (VITE_SCENE_EDIT_FAKE=1 일 때만 api.js 가 불러온다). 서버 API가 들어오기 전 화면 개발용.
// docs/scene_edit/sample_scenes.json 을 메모리에 들고, check 는 화면 규칙으로 흉내 내고 edit 는 몇 초 뒤 성공으로 끝낸다.
// 영상 주소는 샘플을 만든 서버의 작업 번호라 다른 서버에서는 안 열린다. VITE_SCENE_EDIT_FAKE_VIDEO 에 내 영상 주소를 주면 그걸 쓴다
// (예: 개발 서버가 그대로 내주는 /tmp/jobs/<id>/4_lecture/lecture_1.mp4. 내용은 샘플과 달라도 시간 따라가기는 볼 수 있다).
import sample from '../../docs/scene_edit/sample_scenes.json'
import { countChars, fakeCheck } from './sceneScript.js'

const EDIT_MS = 4000
const FAKE_VIDEO = import.meta.env.VITE_SCENE_EDIT_FAKE_VIDEO
const data = structuredClone(sample)
// 화면 배치: 옮길 수 있는 상자 (서버 media/placement.py 의 PLACEABLE 과 같은 표. 샘플 장면의 템플릿만)
const PLACEABLE = {
  title_bullets: ['title', 'body'], image_focus: ['title', 'image', 'body'], slide_image: [], steps: ['title', 'body'], cards: ['title', 'body'],
  section_title: ['title'], big_statement: ['title', 'body'], definition: ['title', 'body'], checklist: ['title', 'body'],
}
// 화면 글 고치기: 기본 템플릿의 칸별 글자 수 (서버 media/templates.py 의 item_chars. 샘플 장면의 템플릿만)
const ITEM_CHARS = { checklist: [24, 24, 24, 24], big_statement: [40], definition: [15, 45] }
data.scenes.forEach((s) => { s.placeable = (PLACEABLE[s.template] || ['title', 'body']).filter((b) => b !== 'body' || s.items.some((x) => x !== '그림')) })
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

// 문장 미리듣기: 잠깐 "만드는 중"을 보여 준 뒤 브라우저 음성으로 읽을 문장을 돌려준다. #scene-edit-speak-error 면 실패
export async function speakSentence(_jobId, n, text) {
  await delay(800)
  if (!sceneOf(n)) throw fail('scene_out_of_range', 404)
  if (window.location.hash === '#scene-edit-speak-error') throw fail('speak_failed', 502)
  return { speech: text, mode: 'fake' }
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

// [화면 배치] 편집 화면의 장면 그림 재료: 샘플에는 렌더 props 가 없어서 제목·항목·템플릿·길이로 만든다.
// 사진은 웹 public/ 의 시험용 도형 그림 (우리가 만든 단색 도형). 자막 띠는 샘플 영상에 없어서 대본 첫 문장을 자막처럼 보여 준다 (겹침 확인용)
export async function getStage(_jobId, n) {
  await delay(200)
  const scene = sceneOf(n)
  if (!scene) throw fail('scene_out_of_range', 404)
  const image = scene.template === 'image_focus'
  const bullets = image ? scene.items.slice(1) : scene.items
  const first = scene.script.replace(/\{\{e\d+\}\}/g, '').split(/(?<=[.?!])\s+/)[0].slice(0, 34)
  return {
    props: {
      template: scene.template, title: scene.title, bullets, durationInSeconds: scene.duration_sec,
      ...(image ? { image: { src: '/scene-edit-sample.png', width: 1200, height: 800 } } : {}),
      ...(scene.placement ? { placement: scene.placement } : {}),
    },
    placeable: scene.placeable,
    subtitle_line: first,
    text_rules: { title_chars: 40, explainer: false, item_chars: bullets.map((_, i) => ITEM_CHARS[scene.template]?.[i] ?? 15) }, // 서버 max_item_chars 와 같은 표
  }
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
  stale = stale.filter((x) => x !== scene.n) // 고친 씬은 지금 읽는 법으로 만들어진다
  edit = { state: 'done', scene: scene.n, error: null }
}

// ---- 읽는 법(발음) 수정의 가짜 응답: 공통 사전은 흉내 내지 않고 이 영상 용어집(glossary)만 영어 낱말에 적용한다
const glossary = {}
const accountGlossary = {} // 계정(회사) 용어집 흉내
const accountDisplay = {} // 낱말 -> 표시 글자 (있을 때만 응답에 "display" 를 더한다: 서버와 같다)
const glossaryReply = () => ({ glossary: { ...accountGlossary }, ...(Object.keys(accountDisplay).length ? { display: { ...accountDisplay } } : {}), max_entries: 500 })
let stale = [] // 저장만 해 둔 읽는 법이 아직 안 만들어진 씬 번호 (서버의 낡은 씬)
const TOKEN = /(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?![A-Za-z0-9])/g
const LETTERS = { A: '에이', B: '비', C: '씨', D: '디', E: '이', F: '에프', G: '지', H: '에이치', I: '아이', J: '제이', K: '케이', L: '엘', M: '엠', N: '엔', O: '오', P: '피', Q: '큐', R: '알', S: '에스', T: '티', U: '유', V: '브이', W: '더블유', X: '엑스', Y: '와이', Z: '지' }
const DIGITS = { 0: '제로', 1: '원', 2: '투', 3: '쓰리', 4: '포', 5: '파이브', 6: '식스', 7: '세븐', 8: '에잇', 9: '나인' }
const kindOf = (w) => (/\d/.test(w) ? 'alnum' : w === w.toUpperCase() ? 'acronym' : w === w.toLowerCase() ? 'word' : 'mixed')
const hintOf = (w) => (['acronym', 'alnum'].includes(kindOf(w)) ? [...w].map((c) => LETTERS[c.toUpperCase()] || DIGITS[c]).join('') : null)

function speechOf(script, table) {
  const text = script.replace(/\{\{e\d+\}\}/g, '')
  const replacements = []
  let speech = ''
  let pos = 0
  for (const m of text.matchAll(TOKEN)) {
    const say = table[m[0]]
    if (!say) continue
    speech += text.slice(pos, m.index)
    replacements.push({ word: m[0], say, text: [m.index, m.index + m[0].length], speech: [speech.length, speech.length + say.length] })
    speech += say
    pos = m.index + m[0].length
  }
  return { text, speech_text: speech + text.slice(pos), replacements }
}

function pronView(table = glossary) {
  const scenes = data.scenes.map((s) => ({ n: s.n, ...speechOf(s.script, table) }))
  const found = new Map()
  scenes.forEach((s) => {
    for (const m of s.speech_text.matchAll(TOKEN)) {
      const u = found.get(m[0]) || { word: m[0], kind: kindOf(m[0]), hint: hintOf(m[0]), hints: hintOf(m[0]) ? [hintOf(m[0])] : [], count: 0, scenes: [] }
      u.count += 1
      if (!u.scenes.includes(s.n)) u.scenes.push(s.n)
      found.set(m[0], u)
    }
  })
  const unsure = [...found.values()].sort((a, b) => b.count - a.count)
  return { job_id: 'demo', editable: true, reason: null, glossary: { ...table }, added: Object.keys(table), scenes, unsure } // 가짜는 용어 사전을 복사해 오지 않으므로 모두 이 영상에서 추가한 낱말
}

function applyEntries(entries) {
  const next = { ...glossary }
  for (const [k, v] of Object.entries(entries)) {
    if (v === null) delete next[k]
    else if (typeof v !== 'string' || !v.trim() || /[{}]/.test(v)) throw fail('glossary_invalid', 422)
    else next[k] = v.trim()
  }
  const before = pronView().scenes
  const changed = pronView(next).scenes.filter((s, i) => s.speech_text !== before[i].speech_text).map((s) => s.n)
  return { next, changed }
}

export async function getPronunciation() {
  await delay(200)
  return pronView()
}

// detail: 낱말별 이유 (서버 glossary_reasons 와 같은 코드)
function reasonsOf(entries, changed) {
  const out = {}
  if (changed.length) return out
  for (const [w, say] of Object.entries(entries)) {
    if (say === null) { if (glossary[w] === undefined) out[w] = 'not_registered' } else out[w] = data.scenes.some((s) => s.script.includes(w)) ? 'same_reading' : 'not_found'
  }
  return out
}

export async function checkPronunciation(_jobId, entries, detail = false) {
  await delay(200)
  try {
    const { changed } = applyEntries(entries)
    return { ok: true, scenes: changed, errors: [], ...(detail ? { reasons: reasonsOf(entries, changed) } : {}) }
  } catch {
    return { ok: false, scenes: [], errors: [{ kind: 'glossary_invalid' }] }
  }
}

// rebuild=false: 바뀌는 씬이 있어도 저장만 하고 그 씬들은 stale (고친 대본이 있을 때)
export async function savePronunciation(jobId, entries, account = false, rebuild = true) {
  await delay(300)
  if (edit && edit.state === 'running') throw fail('edit_busy', 409)
  const { next, changed } = applyEntries(entries)
  Object.keys(glossary).forEach((k) => delete glossary[k])
  Object.assign(glossary, next)
  if (account) Object.entries(entries).forEach(([k, v]) => { if (v === null) delete accountGlossary[k]; else accountGlossary[k] = v })
  if (!changed.length) return { job_id: jobId, state: 'done', changed: false, scenes: [] }
  if (!rebuild) {
    stale = [...new Set([...stale, ...changed])].sort((a, b) => a - b)
    return { job_id: jobId, state: 'done', changed: false, scenes: [] }
  }
  stale = []
  edit = { state: 'running', scene: null, error: null }
  setTimeout(() => { edit = { state: 'done', scene: null, error: null } }, EDIT_MS)
  return { job_id: jobId, state: 'running', changed: true, scenes: changed }
}

// #scene-edit-real 이면 진짜 음성처럼 글자·나눔·횟수도 돌려준다 (씬마다 250자, 한 번에 600자 이하로 나눈다. 횟수는 이미 2번 썼다고 친다)
export async function getStalePronunciation(jobId, _extraChars = 0, extraEdits = 0) {
  await delay(150)
  const body = { job_id: jobId, stale: [...stale] }
  if (window.location.hash !== '#scene-edit-real') return body
  const batches = []
  for (const n of stale) {
    const last = batches[batches.length - 1]
    if (last && last.new_chars + 250 <= 600) { last.scenes.push(n); last.new_chars += 250 } else batches.push({ scenes: [n], new_chars: 250 })
  }
  const used = 2 + data.edits.history.filter((h) => h.kind === 'glossary').length
  const exceeded = used + extraEdits + batches.length > 5 ? ['edit_count_exceeded'] : []
  return { ...body, tts: { mode: 'real', new_chars: stale.length * 250, batches, edits_used: used, edits_max: 5, exceeded } }
}

export async function rebuildStalePronunciation(jobId, scenes) {
  await delay(300)
  if (edit && edit.state === 'running') throw fail('edit_busy', 409)
  if (!scenes.length || !scenes.every((n) => stale.includes(n))) throw fail('bad_request', 400)
  data.edits.history.push({ n: data.edits.history.length + 1, kind: 'glossary', scenes, state: 'done', finished_at: new Date().toISOString() })
  edit = { state: 'running', scene: null, error: null }
  setTimeout(() => { stale = stale.filter((n) => !scenes.includes(n)); edit = { state: 'done', scene: null, error: null } }, EDIT_MS)
  return { job_id: jobId, state: 'running', changed: true, scenes }
}

export async function getGlossary() {
  await delay(150)
  return glossaryReply()
}

export async function saveGlossary(entries) {
  await delay(200)
  for (const [k, v] of Object.entries(entries)) {
    if (v === null) { delete accountGlossary[k]; delete accountDisplay[k] } else if (typeof v === 'object') {
      const say = typeof v.say === 'string' ? v.say.trim() : ''
      const shown = typeof v.display === 'string' ? v.display.trim() : ''
      if ((!say && !shown) || /[{}]/.test(say + shown) || shown.length > 60) throw fail('glossary_invalid', 422)
      delete accountGlossary[k]; delete accountDisplay[k]
      if (say) accountGlossary[k] = say
      if (shown) accountDisplay[k] = shown
    } else if (typeof v !== 'string' || !v.trim() || /[{}]/.test(v)) throw fail('glossary_invalid', 422)
    else accountGlossary[k] = v.trim()
  }
  return glossaryReply()
}

// 용어 사전의 추천 읽는 법 흉내 (서버는 media/pron_check.hints_for: 용어 추천 목록 → 한 글자씩 읽기)
const FAKE_HINTS = { cns: ['씨엔에스'], api: ['에이피아이'], ai: ['에이아이'], lg: ['엘지'], elevenlabs: ['일레븐랩스'], aws: ['에이더블유에스'] }
export async function glossaryHints(word) {
  await delay(120)
  const w = (word || '').trim()
  if (!w || w.length > 40) throw fail('glossary_invalid', 422)
  return { word: w, hints: FAKE_HINTS[w.toLowerCase()] || [] }
}

// 용어 사전의 읽는 법 미리 듣기 흉내: 화면이 브라우저 음성으로 읽는다
export async function speakGlossary(text) {
  await delay(300)
  return { speech: text, mode: 'fake' }
}
