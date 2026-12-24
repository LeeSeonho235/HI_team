// 화면 표시용 순수 함수 (React 없음). 테스트: format.test.js (node --test)
import { REASON_TEXT, formatClock, formatDuration as sceneLength } from './sceneScript.js'

// 흐름마다 단계가 다르다: deck = PPT → 영상, doc = 문서 → 목차 → (확인) → 영상과 PPT
export const STAGE_ORDERS = {
  deck: ['import', 'scenes', 'script', 'lecture'],
  doc: ['sources', 'outline', 'review', 'scenes', 'script', 'lecture'],
}
export const STAGE_ORDER = STAGE_ORDERS.deck
export const STAGE_LABELS = {
  import: 'PPT 읽기', sources: '문서 읽기', outline: '목차 만들기', review: '목차 확인',
  scenes: '장면 만들기', script: '대본', lecture: '영상 만들기',
}
export const STATE_LABELS = { pending: '대기', running: '진행 중', done: '완료', failed: '실패', review: '목차 확인 대기' }
export const TERMINAL_STATES = ['done', 'failed']

// <video key>: 영상 경로 + 영상 버전(서버의 video_version: 파일 수정 시각·크기). 주소의 쿼리(서명 exp·sig, 로그인이 꺼지면 ?v=)는 뺀다.
// 서명 주소를 다시 받아 주소만 바뀌면 key 가 그대로라 <video> 를 새로 만들지 않고(재생 위치 유지), 다시 만들어 덮어쓰면 버전이 바뀌어 새로 만든다.
// 영상 주소는 서버가 준 그대로 쓴다 (?v= 는 서명이 없을 때만 서버가 붙인다. 화면은 주소 모양으로 서명 여부를 추측하지 않는다)
export const videoKeyOf = (url, version) => (url ? `${String(url).split('?')[0]}#${version || ''}` : '')
export const WAIT_STATES = [...TERMINAL_STATES, 'review'] // 폴링을 멈추는 상태 (review 는 사람이 승인해야 넘어간다)
export const DOC_EXTENSIONS = ['.txt', '.md', '.markdown', '.pdf'] // PPT 는 문서로 받지 않는다 (PPT로 만들기)

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`
}

// 초 → "3분 13초" / "45초"
export function formatDuration(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '-'
  const total = Math.round(sec)
  const m = Math.floor(total / 60)
  const s = total % 60
  return m > 0 ? `${m}분 ${s}초` : `${s}초`
}

// 남은 시간 문구 (진행 화면·대본 수정 후 다시 만들기가 같이 쓴다). sec: 남은 초, 아직 어림하지 못했으면 null.
// 5초 단위로 올림해 숫자가 자주 흔들리지 않게 하고, 정확히 분 단위면 "0초"는 쓰지 않는다.
// null → "열심히 작업하고 있어요" / 10초 미만 → "곧 끝나요" / "약 40초 남았어요" / "약 3분 남았어요" / "약 2분 25초 남았어요"
export const REMAINING_SOON_SEC = 10
export function remainingTimeText(sec) {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return '열심히 작업하고 있어요'
  if (sec < REMAINING_SOON_SEC) return '곧 끝나요'
  const total = Math.ceil(sec / 5) * 5
  const m = Math.floor(total / 60)
  const s = total % 60
  const time = m === 0 ? `${s}초` : s === 0 ? `${m}분` : `${m}분 ${s}초`
  return `약 ${time} 남았어요`
}

// 대본 수정 화면에서 장면을 다시 만드는 동안의 남은 시간 (흐른 시간이 아니라 줄어드는 시간).
// 장면 하나에 약 REBUILD_SCENE_SEC 초로 어림한다: 지금 단계 장면 수 x 그 시간 - 지금 단계에서 지난 시간 + 뒤에 남은 장면 x 그 시간.
// rebuilding: SceneEditor 의 {scene, scenes?, queue, staleBatches?, startedAt}. 문구는 remainingTimeText
export const REBUILD_SCENE_SEC = 30
export function rebuildRemainingText(rebuilding, nowMs) {
  if (!rebuilding) return ''
  const now = rebuilding.scenes ? rebuilding.scenes.length : 1
  const later = (rebuilding.queue || []).length + (rebuilding.staleBatches || []).reduce((n, b) => n + b.length, 0)
  const elapsed = Math.max(0, (nowMs - rebuilding.startedAt) / 1000)
  const left = Math.max(0, now * REBUILD_SCENE_SEC - elapsed) + later * REBUILD_SCENE_SEC
  return remainingTimeText(left)
}

// 장면 목록의 시간 구간: 앞 장면 길이를 누적한 값 ~ 거기에 이 장면 길이를 더한 값 ("0:00~0:26").
// 길이는 목록이 쓰는 duration_sec 그대로. 누적한 뒤 반올림해서 앞 장면의 끝 = 다음 장면의 시작이 된다.
// 뒤 괄호는 이 장면의 길이 ("0:00~0:26 (26초)", "1:00~2:05 (1분 5초)"): 보이는 두 시각의 차이라 구간과 숫자가 어긋나지 않는다
export function sceneRanges(scenes) {
  let acc = 0
  return (scenes || []).map((s) => {
    const start = acc
    acc += Number.isFinite(s && s.duration_sec) && s.duration_sec > 0 ? s.duration_sec : 0
    return `${formatClock(start)}~${formatClock(acc)} (${sceneLength(Math.round(acc) - Math.round(start))})`
  })
}

// 경과 시간 "m:ss"
export function formatElapsed(ms) {
  if (!Number.isFinite(ms) || ms < 0) return '0:00'
  const total = Math.floor(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

// 업로드 전 검사: 오류 문구 또는 null. 서버도 같은 기준으로 다시 검사한다.
export function validateFile(file, config) {
  if (!file) return null
  if (!file.name.toLowerCase().endsWith('.pptx')) return '.pptx 파일만 올릴 수 있어요'
  if (config && file.size > config.max_upload_mb * 1024 * 1024) {
    return `파일이 업로드 상한(${config.max_upload_mb}MB)을 넘어요 (${formatBytes(file.size)})`
  }
  return null
}

// 문서 칸에 들어온 파일 나누기: 받을 것 / PPT(→ PPT로 만들기 안내) / 그 밖의 형식(→ PDF로 저장 안내)
export function splitDocFiles(list, extensions = DOC_EXTENSIONS) {
  const out = { accepted: [], pptx: [], other: [] }
  for (const f of Array.from(list || [])) {
    const name = f.name.toLowerCase()
    if (extensions.some((e) => name.endsWith(e))) out.accepted.push(f)
    else if (name.endsWith('.pptx') || name.endsWith('.ppt')) out.pptx.push(f)
    else out.other.push(f)
  }
  return out
}

// 문서 파일 목록 검사 (흐름 B): 오류 문구 또는 null. 파일이 없어도 된다 (주제만으로 만든다).
export function validateDocFiles(files, docConfig) {
  if (!files || files.length === 0) return null
  const exts = (docConfig && docConfig.extensions) || DOC_EXTENSIONS
  const bad = files.find((f) => !exts.some((e) => f.name.toLowerCase().endsWith(e)))
  if (bad) return `${bad.name}: .txt, .md, .pdf 파일만 올릴 수 있어요`
  if (docConfig && files.length > docConfig.max_files) return `문서는 ${docConfig.max_files}개까지 올릴 수 있어요`
  const total = files.reduce((sum, f) => sum + f.size, 0)
  if (docConfig && total > docConfig.max_upload_mb * 1024 * 1024) {
    return `문서 합계가 업로드 상한(${docConfig.max_upload_mb}MB)을 넘어요 (${formatBytes(total)})`
  }
  return null
}

// 서버 오류 코드 → 사용자 문구 (모르는 코드는 안내 문장 뒤에 코드를 붙인다)
const ERROR_TEXT = {
  busy: '다른 작업이 실행 중이에요. 잠시 뒤에 다시 시도해 주세요',
  cancelled: '취소했어요',
  bad_name: '영상 제목을 입력해 주세요 (80자까지)',
  not_renamable: '이 영상은 제목을 바꿀 수 없어요',
  not_cancellable: '지금은 취소할 수 없어요. 화면을 새로고침해 주세요',
  not_deletable: '지금은 지울 수 없어요. 멈추는 중이면 잠시 뒤 다시 눌러 주세요',
  login_required: '로그인이 필요해요',
  invalid_token: '로그인이 만료됐어요. 다시 로그인해 주세요',
  forbidden: '이 계정은 사용할 수 없거나 권한이 없어요',
  rate_limited: '요청이 너무 잦아요. 잠시 뒤에 다시 시도해 주세요',
  bad_extension: '.pptx 파일만 올릴 수 있어요',
  file_too_large: '파일이 업로드 상한을 넘어요',
  not_a_pptx: '올바른 PPTX 파일이 아니에요',
  too_many_slides: '슬라이드 수가 상한을 넘어요',
  zip_too_large: '압축을 풀면 너무 커요',
  storage_full: '저장된 작업이 너무 많아요. 관리자에게 알려 주세요',
  job_not_found: '작업을 찾을 수 없어요',
  network_error: '서버에 연결할 수 없어요',
  bad_topic: '주제는 100자 이내로 입력해 주세요',
  missing_doc: '문서를 한 개 이상 올려 주세요',
  bad_audience: '대상은 60자 이내로 입력해 주세요',
  bad_minutes: '분량은 2~10분 사이로 골라 주세요',
  too_many_files: '문서 파일이 너무 많아요',
  bad_doc_extension: '.txt, .md, .pdf 파일만 올릴 수 있어요',
  pptx_in_doc: 'PPT 파일은 문서로 올릴 수 없어요. PPT로 만들기에서 올려 주세요',
  not_a_pdf: '올바른 PDF 파일이 아니에요',
  sources_empty: '올린 문서에서 읽을 글을 찾지 못했어요',
  outline_failed: '목차를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요',
  read_failed: '글자를 읽는 중 문제가 생겼어요. 잠시 뒤 다시 올려 주세요',
  read_limit_exceeded: '오늘 읽을 수 있는 쪽 수를 넘었어요. 내일 다시 올려 주세요',
  pdf_scanned: "이 PDF는 글자가 그림으로만 들어 있어 읽지 못했어요. PPT 파일을 그대로 올리거나 'PDF 내보내기'로 다시 만들어 올려 주세요.",
  not_in_review: '이미 승인했거나 목차 확인을 기다리는 작업이 아니에요',
  outline_not_found: '목차를 찾을 수 없어요',
  bad_outline: '목차 형식이 올바르지 않아요',
  outline_empty: '비어 있는 칸이 있어요. 내용을 쓰거나 항목을 지워 주세요',
  outline_no_sections: '섹션이 하나 이상 있어야 해요',
  outline_empty_section: '핵심 내용이 없는 섹션이 있어요. 핵심 내용을 추가하거나 섹션을 지워 주세요',
  outline_no_objectives: '학습 목표가 하나 이상 있어야 해요',
  outline_too_long: '글이 너무 길어요 (강의 제목·학습 목표 100자, 섹션 제목·핵심 내용 60자까지)',
  outline_too_many: '항목이 너무 많아요 (섹션 8개, 섹션마다 핵심 내용 8개, 학습 목표 6개까지)',
  outline_changed: '다른 곳에서 목차가 바뀌었어요. 최신 목차를 다시 불러왔으니 확인한 뒤 다시 고쳐 주세요',
  outline_too_large: '보낸 목차가 너무 커요',
  outline_bad_char: '줄바꿈이나 제어 문자는 쓸 수 없어요',
  script_invalid: '만들기 전에 대본을 다시 확인해야 해요. [이대로 만들기]를 다시 눌러 주세요',
  edit_busy: '이 영상을 다시 만드는 중이에요',
  scene_out_of_range: '장면을 찾을 수 없어요',
  not_editable: '이 작업은 고칠 수 없어요',
  script_too_large: '대본이 너무 길어요',
  edit_chars_exceeded: '한 번에 다시 만들 수 있는 목소리로 읽을 글자 수를 넘었어요. 대본을 줄이거나 나눠서 고쳐 주세요',
  edit_count_exceeded: '이 영상은 진짜 목소리로 고칠 수 있는 횟수를 다 썼어요',
  speak_too_long: '문장이 너무 길어 미리 들을 수 없어요. 문장을 나눠 주세요',
  speak_limit_exceeded: '이 영상에서 미리 들어 볼 수 있는 횟수를 다 썼어요. [이대로 만들기]로 만든 뒤 영상으로 들어 주세요',
  speak_failed: '목소리를 만들지 못했어요. 잠시 뒤에 다시 눌러 주세요',
  assist_not_configured: '도우미가 아직 설정되지 않았어요. 관리자에게 문의해 주세요',
  assist_unavailable: '도우미를 지금 쓸 수 없어요. 잠시 뒤에 다시 해 주세요',
  assist_prompt_invalid: '요청은 비어 있지 않게, 200자 이내로 써 주세요',
  assist_invalid: '도우미가 만든 내용이 규칙에 맞지 않았어요. 요청을 조금 바꿔서 다시 해 주세요',
  assist_limit_exceeded: '오늘 도우미를 쓸 수 있는 횟수를 다 썼어요. 내일 다시 해 주세요',
  assist_unsupported: '이 장면은 도우미로 바꿀 수 없어요 (그림이 들어간 장면)',
  assist_image_type: 'png, jpg, webp 사진만 올릴 수 있어요. 파일 종류를 확인해 주세요',
  assist_image_too_large: '사진이 너무 커요. 20MB 이하 사진을 올려 주세요',
  assist_image_pixels: '사진의 가로·세로 크기가 너무 커요. 더 작은 사진을 올려 주세요',
  assist_image_invalid: '사진을 열 수 없어요. 다른 사진으로 해 보세요',
  assist_no_photo: '이 장면에는 뺄 사진이 없어요',
  assist_photo_count: '사진은 한 장만 올릴 수 있어요',
  assist_too_long: '도우미 답이 너무 길어서 완성하지 못했어요. 한 번 더 시도해 주세요',
  assist_undo_none: '되돌릴 도우미 변경이 없어요',
  assist_undo_changed: '도우미가 바꾼 뒤에 직접 고친 내용이 있어요. 되돌리면 그 내용도 사라져요',
  proposal_not_found: '도우미 제안을 찾을 수 없어요. 다시 요청해 주세요',
  proposal_stale: '그 사이 장면이 바뀌었어요. 도우미에게 다시 요청해 주세요',
  assist_base_invalid: '고친 대본이 규칙에 맞지 않아 도우미에게 보낼 수 없어요. 대본 검사 결과를 먼저 확인해 주세요',
  glossary_invalid: '읽는 법을 확인해 주세요. 영어 낱말은 영어로 시작하고, 읽는 법은 비워 둘 수 없어요',
  glossary_too_large: '한 번에 보낸 낱말이 너무 많아요',
  real_not_configured: '지금은 소리 있는 영상을 만들 수 없어요. 관리자에게 알려 주세요',
  scenes_gen_failed: '목차 글 일부가 화면에 들어가지 않아요. 해당 항목을 줄이거나 나눠서 다시 올려 주세요.',
  scenes_failed: '목차 글 일부가 화면에 들어가지 않아요. 해당 항목을 줄이거나 나눠서 다시 올려 주세요.', // 일반 승인의 백그라운드 장면 구성 실패 (상태 폴링 코드)
  scenes_response_invalid: '장면을 구성하는 AI의 답을 읽지 못했어요. 같은 목차로 한 번 더 만들어 주세요. 계속 실패하면 분량을 늘리거나 항목을 줄여 보세요',
  estimate_timeout: '계산하는 데 시간이 너무 오래 걸렸어요. 잠시 뒤에 다시 시도해 주세요',
  too_long_for_minutes: '대본이 고른 분량보다 너무 길게 나왔어요. 다시 만들어 주세요',
  // 요청·응답이 어긋난 경우: 원인을 단정하지 않고 다음 행동을 알려 준다
  bad_request: '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요',
  bad_response: '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요',
  internal_error: '서버에서 문제가 생겼어요. 잠시 뒤 다시 시도하고, 계속되면 관리자에게 알려 주세요',
  unexpected_error: '예상하지 못한 문제가 생겼어요. 잠시 뒤 다시 시도하고, 계속되면 관리자에게 알려 주세요',
  interrupted: '서버가 다시 시작되어 작업이 멈췄어요. 다시 만들어 주세요',
  auth_not_configured: '로그인 설정을 불러오지 못했어요. 관리자에게 알려 주세요',
  bad_form: '보낸 내용을 서버가 읽지 못했어요. 새로고침한 뒤 다시 올려 주세요',
  unsupported_param: '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요',
  missing_file: '파일이 함께 가지 않았어요. 파일을 다시 골라 올려 주세요',
  lecture_not_found: '영상을 찾을 수 없어요. 새로고침해 주세요',
  pptx_not_found: 'PPT 파일을 찾을 수 없어요. 새로고침해 주세요',
  subtitles_not_found: '자막 파일을 찾을 수 없어요. 새로고침해 주세요',
  approve_body_too_large: '보낸 내용이 너무 커요. 새로고침한 뒤 다시 시도해 주세요',
  bad_subtitles: '자막 설정을 서버가 받지 않았어요. 새로고침한 뒤 다시 시도해 주세요',
  bad_subtitle: '자막 크기나 위치를 적용하지 못했어요. 새로고침한 뒤 다시 골라 주세요',
  bad_placement: '화면 배치를 적용하지 못했어요. 새로고침한 뒤 다시 옮겨 주세요',
  screen_invalid: '화면 글을 적용하지 못했어요. 새로고침한 뒤 다시 고쳐 주세요',
  assist_edit_invalid: '화면 글이 칸에 맞지 않아 만들지 못했어요. 화면 배치에서 글을 줄여 주세요',
  image_not_found: '이 장면의 사진을 찾지 못했어요. 새로고침한 뒤 다시 열어 주세요',
  // 시청자 명단 (수강 현황 안, server/api/learning.py)
  bad_viewers: '명단에 넣지 못했어요. 이메일 형식을 확인해 주세요',
  viewers_too_many: '명단은 200명까지예요. 몇 명을 뺀 뒤 다시 넣어 주세요',
  // 진짜 실행 (관리자만)
  admin_required: '관리자만 할 수 있어요. 필요하면 관리자에게 알려 주세요',
  real_disabled: '지금은 소리 있는 영상을 만들 수 없어요. 관리자에게 알려 주세요',
  estimate_changed: '그사이 예상 사용량이 바뀌었어요. 예상을 다시 확인한 뒤 눌러 주세요',
  real_source_invalid: '이 작업으로는 소리 있는 영상을 만들 수 없어요. 새로고침해서 작업 상태를 확인해 주세요',
  max_scenes_exceeded: '한 번에 만들 수 있는 장면 수를 넘었어요. 분량(분)을 줄이거나 자료를 나눠서 다시 만들어 주세요',
  max_chars_exceeded: '자료가 너무 길어요. 자료를 줄이거나 나눠서 다시 만들어 주세요',
  // 만들기 단계가 실패한 경우 (진행 화면의 실패 코드)
  script_gen_failed: '대본을 만들지 못했어요. 잠시 뒤 다시 만들어 주세요',
  script_input_invalid: '대본을 만들 자료를 읽지 못했어요. 자료를 확인한 뒤 다시 올려 주세요',
  script_limit_exceeded: '자료가 너무 길어요. 자료를 줄이거나 나눠서 다시 만들어 주세요',
  slides_input_invalid: 'PPT 내용을 읽지 못했어요. 파일을 확인한 뒤 다시 올려 주세요',
  slides_limit_exceeded: '자료가 너무 길어요. 자료를 줄이거나 나눠서 다시 만들어 주세요',
  scene_input_invalid: '화면 구성을 읽지 못했어요. 다시 만들고, 계속되면 관리자에게 알려 주세요',
  scenes_input_invalid: '화면 구성을 읽지 못했어요. 다시 만들고, 계속되면 관리자에게 알려 주세요',
  scene_failed: '화면 구성을 만들지 못했어요. 잠시 뒤 다시 만들어 주세요',
  outline_not_approved: '목차를 확인하기 전이라 영상을 만들지 않았어요. 새로고침한 뒤 목차를 확인해 주세요',
  pptx_failed: 'PPT 파일을 만들지 못했어요. 잠시 뒤 다시 시도해 주세요',
  render_failed: '영상을 그리지 못했어요. 잠시 뒤 다시 시도하고, 계속되면 관리자에게 알려 주세요',
  concat_failed: '영상을 하나로 합치지 못했어요. 잠시 뒤 다시 시도하고, 계속되면 관리자에게 알려 주세요',
  lecture_param_invalid: '영상 설정을 서버가 받지 않았어요. 관리자에게 알려 주세요',
  tts_failed: '목소리를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요',
  llm_failed: '글을 만드는 AI가 답하지 않았어요. 잠시 뒤 다시 시도해 주세요',
  llm_error: '글을 만드는 AI가 답하지 않았어요. 잠시 뒤 다시 시도해 주세요',
  invalid_json: 'AI가 알아볼 수 없는 답을 줬어요. 잠시 뒤 다시 만들어 주세요',
  // 대본 수정·읽는 법 수정이 실패한 경우
  edits_out_of_sync: '그사이 영상이 바뀌어 고친 내용을 적용하지 못했어요. 새로고침한 뒤 다시 고쳐 주세요',
  result_invalid: '영상 결과를 읽지 못해 고치지 못했어요. 새로고침하고, 계속되면 관리자에게 알려 주세요',
  result_missing: '영상 결과를 찾지 못해 고치지 못했어요. 새로고침해 주세요',
  result_unreadable: '영상 결과를 읽지 못해 고치지 못했어요. 새로고침하고, 계속되면 관리자에게 알려 주세요',
  status_unreadable: '작업 상태를 읽지 못했어요. 새로고침해 주세요',
  input_missing: '원본 자료를 찾지 못했어요. 새로 만들어 주세요',
  input_mismatch: '원본 자료가 바뀌어 고치지 못했어요. 새로고침해 주세요',
  stale_selection: '그사이 화면이 바뀌었어요. 새로고침한 뒤 다시 골라 주세요',
  unsupported_change: '이 영상에서는 그렇게 고칠 수 없어요. 새로고침한 뒤 다시 시도해 주세요',
  script_empty: '대본이 비어 있어요. 한 문장 이상 써 주세요',
  script_file_invalid: '대본을 읽지 못했어요. 새로고침한 뒤 다시 고쳐 주세요',
  subtitle_not_burned: '자막을 화면에 넣은 영상만 자막 크기를 바꿀 수 있어요',
  glossary_empty: '읽는 법이 비어 있어요. 낱말과 읽는 법을 써 주세요',
  bad_glossary: '읽는 법을 읽지 못했어요. 새로고침한 뒤 다시 저장해 주세요',
  ...REASON_TEXT, // not_done, real_edit_not_supported, flow_not_supported
}
// 소리 있는 영상 한도: 하루 한도(글자, 작업 횟수)를 다 쓴 경우와 자료가 너무 긴 경우(씬 수, 글자 수)를 나눠 안내한다
const DAILY_LIMIT_TEXT = '오늘 만들 수 있는 영상을 다 만들었어요. 내일 다시 시도해 주세요'
const TOO_LONG_TEXT = '자료가 너무 길어요. 자료를 줄이거나 나눠서 다시 만들어 주세요'
const TOO_MANY_SCENES_TEXT = '한 번에 만들 수 있는 장면 수를 넘었어요. 분량(분)을 줄이거나 자료를 나눠서 다시 만들어 주세요'
const USER_LIMIT_TEXT = '내 계정으로 오늘 만들 수 있는 영상을 다 만들었어요. 내일 다시 시도해 주세요'
const BUDGET_TEXT = '이번 달 사용 예산을 다 썼어요. 관리자에게 문의해 주세요'
const limitText = (exceeded) => {
  const codes = Array.isArray(exceeded) ? exceeded.map(String) : []
  if (codes.includes('monthly_budget_exceeded')) return BUDGET_TEXT // 달 예산 (USAGE_MONTHLY_BUDGET_KRW)
  if (codes.some((c) => c.startsWith('user_'))) return USER_LIMIT_TEXT // 로그인이 켜진 서버의 사용자별 하루 한도
  if (codes.some((c) => c.startsWith('daily_'))) return DAILY_LIMIT_TEXT
  return codes.includes('max_scenes_exceeded') && !codes.includes('max_chars_exceeded') ? TOO_MANY_SCENES_TEXT : TOO_LONG_TEXT
}
// 끝내 모르는 코드: 코드 문자열 대신 문장을 먼저 보여 주고, 알려 줄 수 있게 코드는 괄호에 남긴다
// 서버가 오류 코드를 주지 않은 실패 응답의 코드. 서버·중간 장치의 5xx 는 "서버 문제"이고, "화면과 서버 버전이 맞지 않을 수 있어요"(bad_response)는
// 요청·응답 모양이 어긋난 4xx 나 모양이 다른 성공 응답에만 쓴다
export const responseErrorCode = (body, status) => (body && body.error) || (Number.isInteger(status) && status >= 500 ? 'internal_error' : 'bad_response')
export const errorText = (code, exceeded) => (code === 'estimate_exceeded' ? limitText(exceeded) : ERROR_TEXT[code] || `알 수 없는 오류가 났어요. 새로고침하거나 잠시 뒤 다시 시도해 주세요 (코드: ${code})`)
// 만들기·승인이 busy(다른 작업이 만드는 중)로 거절됐을 때 화면에 띄우는 문구: 끝나면 다시 누르라고 안내한다 (다른 작업의 내용은 서버가 알려 주지 않는다)
export const BUSY_RETRY_TEXT = '다른 작업이 만드는 중이에요. 끝나면 다시 눌러 주세요'
export const submitErrorText = (code, exceeded) => (code === 'busy' ? BUSY_RETRY_TEXT : errorText(code, exceeded))
// 사용자 문구가 있는 코드만 (없으면 null): 실패 화면이 식별자 옆에 설명을 붙일 때
export const knownErrorText = (code, exceeded, failedScene) => (
  code === 'estimate_exceeded' ? limitText(exceeded) : code === 'script_gen_failed' ? scriptFailedText(failedScene) : ERROR_TEXT[code] || null
)
// 대본 실패: 서버가 준 숫자(scene_index 0부터, slide 는 PPT 작업의 슬라이드 번호)로 어느 장면인지 덧붙인다. 숫자가 아니면 기본 문구
export const sceneFailedLabel = (failedScene) => {
  const f = failedScene && typeof failedScene === 'object' ? failedScene : null
  if (f && Number.isInteger(f.slide) && f.slide >= 1) return `슬라이드 ${f.slide}`
  if (f && Number.isInteger(f.scene_index) && f.scene_index >= 0) return `${f.scene_index + 1}번째 장면`
  return null
}
const scriptFailedText = (failedScene) => {
  const label = sceneFailedLabel(failedScene)
  return label ? `${label}의 대본을 만들지 못했어요. 잠시 뒤 다시 만들어 주세요` : ERROR_TEXT.script_gen_failed
}
// 진짜 음성 영상의 대본 수정 검사(check.tts.exceeded)에서 막힌 이유 → 문구 (없으면 null). 하루 한도는 영상 만들기와 같은 문구
export const editLimitText = (exceeded) => {
  const codes = Array.isArray(exceeded) ? exceeded : []
  if (codes.includes('edit_count_exceeded')) return ERROR_TEXT.edit_count_exceeded
  if (codes.includes('edit_chars_exceeded')) return ERROR_TEXT.edit_chars_exceeded
  if (codes.some((c) => String(c).startsWith('user_'))) return USER_LIMIT_TEXT
  return codes.some((c) => String(c).startsWith('daily_')) ? DAILY_LIMIT_TEXT : null
}
// 진짜 음성 영상의 대본 수정 화면에 보이는 안내 한 줄 (data.real 일 때만, 아니면 null)
export const realEditNotice = (data) => (data && data.real
  ? (data.limits && data.limits.real_daily_unlimited
    ? 'AI 목소리로 만든 영상이에요. 고친 장면만 목소리를 다시 만들어요'
    : 'AI 목소리로 만든 영상이에요. 고친 장면만 목소리를 다시 만들고, 이때 사용량이 들어요')
  : null)
// 자동으로 소리 있는 영상을 만드는 서버(config.real_auto)일 때만 업로드 화면에 보이는 안내 (없으면 null)
// 업로드 화면과 목차 확인 화면이 같이 쓰는 추천 문구 형식
export const recommendLine = (minutes, points) => `${minutes}분을 추천해요 · 핵심 내용 ${points}개`
// 문서 화면의 분량 상태. ready: 지금 파일로 계산한 추천이 도착했는가, rec: 그 추천 ({ minutes, points, over } | { minutes: null, reason } | null)
// 'loading' 계산 중([목차 만들기] 끔) · 'auto' 추천값이 곧 분량(분량 칸 숨김) · 'over' 10분에도 다 안 담김(분량 칸 + 안내) · 'manual' 추천 실패(분량 칸)
export function docLengthMode({ ready, rec }) {
  if (!ready) return 'loading'
  if (!rec || !rec.minutes) return 'manual'
  return rec.over ? 'over' : 'auto'
}
// 문서 화면의 분량 안내 한 줄 (모드별). auto 는 화면이 "N분 이내"만 진하게 그린다.
// "약 N분"이 아니라 "N분 이내": 분량 칸은 예상 길이가 들어가는 가장 짧은 분(올림)이고, 묶인 장면 등으로 실제 영상은 더 짧게 나온다 (11/27 윤서)
export const DOC_AUTO_NOTE = '내용에 맞춰 분량이 정해져요. 더 길게는 자료를 추가하고, 더 짧게는 자료를 줄여 주세요.'
export const recommendText = (mode, rec) => {
  if (mode === 'loading') return '분량을 계산하고 있어요…'
  if (mode === 'over') return '내용이 많아 일부만 담겨요'
  if (mode === 'auto') return `${rec.minutes}분 이내 영상으로 만들어져요`
  return '' // 추천이 없으면 안내 없이 분량 칸만 (틀린 "약 4분"을 보이지 않는다)
}

// PPT 화면: 파일을 넣으면 예상 길이 한 줄. est: 'loading' | { slides, minutes | null } | null
export const deckEstimateText = (est) => {
  if (est === 'loading') return '예상 길이를 계산하고 있어요…'
  if (!est || !est.minutes) return '' // 길이를 어림하지 못한 PPT 는 안내 없이 (만들기에서 이유를 알려 준다)
  return `약 ${est.minutes}분 영상으로 만들어져요`
}

// PPT 화면의 예상 길이 줄 (문서 화면의 분량 안내 줄과 같은 동작). est: 이 파일의 어림 결과({minutes}) 또는 null(실패·아직),
// estimating: 이 파일을 아직 어림하는 중, slow: 오래 걸린다, last: 앞에 보이던 줄({text, tone, minutes}).
// 돌려주는 것: { shown: 보일 줄(접히는 동안에도 마지막 줄), open: 펼칠지 }.
// 길이가 나오면 "약 N분"(ok), 오래 걸리면 "계산하고 있어요"(loading), 다른 파일로 다시 어림하는 동안은 앞 줄을 그대로 펼쳐 둔다 (깜빡이지 않게).
// 파일이 없거나 어림하지 못하면 접는다 (접히는 동안 마지막 글은 남긴다)
export function deckLengthLine({ est, estimating, slow, last }) {
  const text = deckEstimateText(est)
  const now = text
    ? { text, tone: 'ok', minutes: est.minutes }
    : estimating && slow ? { text: deckEstimateText('loading'), tone: 'loading', minutes: null } : null
  const shown = now || last || { text: '', tone: 'loading', minutes: null }
  return { shown, open: Boolean(now) || (Boolean(estimating) && Boolean(shown.text)) }
}

// max_chars 가 0(서버가 한도를 끈 경우)이면 한도 문구를 숨긴다
export const realAutoNotice = (config) => (config && config.real_auto
  ? (Number(config.real_auto.max_chars) > 0
    ? `소리 있는 영상으로 만들어져요 (한 번에 최대 ${Number(config.real_auto.max_chars).toLocaleString('en-US')}자 사용)`
    : '소리 있는 영상으로 만들어져요')
  : null)

// 작업 응답 → 단계 표시용 목록 (deck 4개, doc 6개). 서버가 단계를 주지 않아도 흐름의 단계를 모두 돌려준다.
export function computeStages(job) {
  const stages = (job && job.stages) || {}
  const progress = job && job.progress
  const order = STAGE_ORDERS[job && job.flow] || STAGE_ORDERS.deck
  return order.map((key) => {
    const s = stages[key] || {}
    const state = STATE_LABELS[s.state] ? s.state : 'pending'
    const item = { key, label: STAGE_LABELS[key], state, stateLabel: STATE_LABELS[state], error: s.error || null }
    if (key === 'lecture' && state === 'running' && progress && progress.stage === 'lecture' && progress.scene_count > 0) {
      item.sceneText = `${progress.scene}/${progress.scene_count}`
    }
    return item
  })
}

// 영상 만들기 단계의 경과 ms. 끝났으면 started→finished, 진행 중이면 started→now. 시작 전이면 null.
// 영상 만들기가 끝날 것 같은 경과 ms (ProgressPanel 의 남은 시간). 어림할 수 없으면 null.
// 서버가 일의 양(work_done/work_total: 끝난 씬까지의 대본 글자 + 씬마다 조금)을 주면 그 비율로 나눈다:
// 음성·렌더 시간은 대본 길이를 따라가서, 씬 수로만 나누면 짧은 도입 뒤 긴 본문 씬이 오면 남은 시간이 7분 → 10분 → 7분처럼 오르내린다.
// 예전 서버(일의 양 없음)는 씬 수로 나눈다
export function lectureFinishMs(progress, elapsedMs) {
  if (!progress || !Number.isFinite(elapsedMs) || !(progress.scene > 0) || !(progress.scene_count > 0)) return null
  const { work_done: done, work_total: total } = progress
  if (done > 0 && total >= done) return (elapsedMs / done) * total
  return (elapsedMs / progress.scene) * progress.scene_count
}

export const lectureElapsedMs = (job, nowMs) => stageElapsedMs(job, 'lecture', nowMs)

// 단계(key) 하나의 경과 ms (lectureElapsedMs 와 같은 규칙). 대본 단계처럼 씬 진행을 알려 주지 않는 긴 단계가 멈춘 것처럼 보이지 않게 경과 시간을 보여 줄 때도 쓴다
export function stageElapsedMs(job, key, nowMs) {
  const s = job && job.stages && job.stages[key]
  if (!s || !s.started_at) return null
  const start = Date.parse(s.started_at)
  const end = s.finished_at ? Date.parse(s.finished_at) : nowMs
  return Number.isFinite(start) && Number.isFinite(end) ? Math.max(0, end - start) : null
}

// 글자 없는 PDF를 AI가 읽는 동안의 안내 (서버는 숫자 pages_done/pages_total 만 준다). 읽는 중이 아니면 ''
export function readProgressText(job) {
  const p = job && job.progress
  if (!p || p.stage !== 'read' || !Number.isInteger(p.pages_total) || p.pages_total <= 0 || !Number.isInteger(p.pages_done)) return ''
  return `글자를 읽는 중이에요 (${Math.min(p.pages_done, p.pages_total)}/${p.pages_total}쪽)`
}

// 실패한 단계의 오류 식별자 (없으면 null)
export function failureCode(job) {
  return computeStages(job).find((s) => s.state === 'failed')?.error || null
}

// 예: {title_bullets: 3, steps: 2} → "title_bullets 3, steps 2"
export function formatCounts(counts) {
  if (!counts || typeof counts !== 'object') return '-'
  const entries = Object.entries(counts)
  return entries.length ? entries.map(([k, v]) => `${k} ${v}`).join(', ') : '-'
}

// URL 해시 ↔ 화면: #job=<id> (결과·진행·목차), #job=<id>&view=edit|final (대본 수정·최종 영상), #mypage (마이페이지). job_id 는 32자리 16진수만 받는다
export const MYPAGE_HASH = '#mypage'
export const USAGE_HASH = '#usage' // 사용량·비용 (관리자)
export function parseHash(hash) {
  if (hash === MYPAGE_HASH) return { jobId: null, view: 'mine' }
  if (hash === USAGE_HASH) return { jobId: null, view: 'usage' }
  const m = /^#job=([0-9a-f]{32})(?:&view=(edit|final|outline))?$/.exec(hash || '')
  return m ? { jobId: m[1], view: m[2] || null } : { jobId: null, view: null }
}
export const parseJobHash = (hash) => parseHash(hash).jobId
export const jobHash = (jobId, view = null) => (jobId ? `#job=${jobId}${view ? `&view=${view}` : ''}` : '')

// ---- 공개 범위 (docs/visibility/README.md, 로그인이 켜진 서버만)
// 결과 화면 스위치의 세 칸과 고른 칸의 설명 한 줄 (순서가 스위치의 왼쪽부터)
export const VISIBILITY_OPTIONS = [
  { value: 'private', icon: '🔒', label: '나만 보기', hint: '나와 관리자만 볼 수 있어요' },
  { value: 'link', icon: '🔗', label: '링크 공개', hint: '링크를 받은 사람이 로그인하면 영상과 확인 문제만 볼 수 있어요' },
  { value: 'public', icon: '🌐', label: '전체 공개', hint: '로그인한 누구나 둘러보기에서 영상, 대본, 원본 자료, PPT를 볼 수 있어요' },
]
export const visibilityOption = (value) => VISIBILITY_OPTIONS.find((o) => o.value === value) || VISIBILITY_OPTIONS[0]

// [링크 복사]로 보내는 주소: 이 사이트 주소 + 경로 + #job=<영상 번호> 만. 주소 뒤 ?…(로그인 코드 등)와 다른 해시는 버리고,
// 서명·토큰·이메일은 넣지 않는다. 영상 번호 형식이 아니면 ''
export function shareLink(origin, pathname, jobId) {
  if (typeof jobId !== 'string' || !/^[0-9a-f]{32}$/.test(jobId) || typeof origin !== 'string' || !/^https?:\/\/[^/?#@\s]+$/.test(origin)) return ''
  const path = typeof pathname === 'string' && pathname.startsWith('/') ? pathname : '/'
  return `${origin}${path}${jobHash(jobId)}`
}

// [링크 복사]: 고칠 수 있는 사람(만든 사람·관리자)에게, 링크 공개나 전체 공개일 때만
export const canCopyLink = (job, vis) => Boolean(job) && 'visibility' in job && job.can_edit === true && job.kind !== 'example' && (vis === 'link' || vis === 'public')
// 링크로 받은 사람 (고칠 수 없는 링크 공개 영상): 영상·자막·확인 문제만. 받기·대본 보기·PPT 는 보여 주지 않는다 (서버도 막는다)
export const isLinkViewer = (job) => Boolean(job) && job.visibility === 'link' && job.can_edit === false
// 결과 화면의 [새로 만들기]: [자료 추가해서 새로 만들기]가 있으면 뺀다(버튼이 셋이면 많다, 예시는 예외). 링크로 받은 사람에게도 없다 (영상만 보러 온 사람)
export const showNewButton = (job, hasContinue) => !(hasContinue && job.kind !== 'example') && !isLinkViewer(job)

// 주소(#job=…)로 연 영상을 열 수 없을 때 (서버 404): 만들기 화면 대신 안내 화면(components/JobUnavailable.jsx)을 보여 준다.
// 없는 영상과 볼 수 없는 영상을 같은 문구로 (있는지 알려 주지 않는다). 인터넷 끊김 같은 다른 오류는 예전처럼 오류 글로
export const isJobUnavailable = (e) => Boolean(e) && e.status === 404
export const JOB_UNAVAILABLE_TITLE = '이 영상을 열 수 없어요'
export const JOB_UNAVAILABLE_HINTS = [
  '주소가 맞는지, 볼 수 있는 계정으로 로그인했는지 확인해 주세요.',
  '그래도 열리지 않으면 링크를 보낸 사람에게 물어봐 주세요.',
]
export const JOB_UNAVAILABLE_TEXT = `${JOB_UNAVAILABLE_TITLE}. ${JOB_UNAVAILABLE_HINTS.join(' ')}` // 한 줄로 쓸 때

// 목차 핵심 내용의 표시 (GET /outline/edit 의 mark): 그대로 둔 것(kept)과 모르는 값(null)은 표시하지 않는다
const POINT_MARK_LABELS = { edited: '수정됨', added: '출처 없음(직접 추가)', picked: '자료에서 고름' }
export const NEW_SOURCE_LABEL = '새로 추가' // 이어 만들기에서 새로 올린 파일에서 온 핵심 내용 (GET /outline 의 points[].is_new)
export const pointMarkLabel = (mark) => POINT_MARK_LABELS[mark] || null
// 편집 화면 응답 → [섹션 순서][핵심 내용 순서] 의 mark (확인 화면은 GET /outline 의 순서로 맞춰 쓴다)
export const pointMarks = (editView) => ((editView && editView.sections) || []).map((s) => (s.points || []).map((p) => p.mark || null))

// 목차 출처 표시: 서버 라벨 "<파일> 54줄" → "<파일> 54번째 줄" (쪽·슬라이드는 그대로)
export function sourceLabel(src) {
  const m = /^(.*) (\d+)줄( \(노트\))?$/.exec(src)
  return m ? `${m[1]} ${m[2]}번째 줄${m[3] || ''}` : src
}

// 학습 목표 표시: 끝맺음(. ? !)이 없으면 온점을 붙여 보여 준다 (서버 mock 목차는 "…말할 수 있다"로 끝난다. 저장된 글은 그대로)
export const sentenceEnd = (text) => (/[.?!]$/.test(text.trim()) ? text : `${text.trimEnd()}.`)

// 목차 확인의 분량 안내 (GET /outline 의 length_hint 는 넘칠 때만 온다). 없거나 넘치지 않으면 null
// 분량 안내 상자를 보일지: 서버가 "목차를 만들 때 허용하는 개수(목표 ±1)를 넘었다"(over_budget)고 알린 때는 늘 보인다.
// 그 이하(2분에 4개처럼 처음 만든 목차)는 always(OutlinePanel 의 SHOW_LENGTH_HINT)가 켜진 때만 (그 기준을 맞추기 전까지 끄기로 한 결정은 그대로)
export const showLengthHint = (hint, always) => Boolean(hint && hint.over && (always || hint.over_budget))

export function lengthHintText(hint) {
  if (!hint || !hint.over) return null
  const rec = hint.recommended_minutes
  const n = hint.points
  if (!rec) return { text: n ? `핵심 내용 ${n}개는 10분에도 다 담기지 않아요. 항목을 줄여 주세요.` : '항목이 너무 많아요. 항목을 줄여 주세요.', minutes: null }
  if (!n) return { text: `항목이 많아 ${rec}분 이상을 권장해요. 분량을 늘리거나 항목을 줄여 주세요.`, minutes: rec, button: `${rec}분으로 바꾸기` }
  // 업로드 화면과 같은 계산·같은 문구 형식. 실제 항목이 업로드 때 어림한 개수보다 많으면 그 이유를 보인다
  const est = hint.estimated_points
  const more = est && n > est ? `, 자료 글자 수로 어림한 ${est}개보다 실제 항목이 ${n - est}개 더 많아요` : ''
  return { text: `${recommendLine(rec, n)} (${hint.minutes}분에는 다 담기지 않아요${more}). 분량을 늘리거나 항목을 줄여 주세요.`, minutes: rec, button: `${rec}분으로 바꾸기` }
}

// 분량 칸에 넣을 값: auto 면 늘 추천값 (이어 만들기·돌아가기로 채운 이전 분량도 덮어쓴다).
// over 면 이 파일들에서 직접 고르지 않은 동안만 추천값(최대 분량). manual·loading 은 그대로. 바꿀 값이 없으면 null
export function autoMinutes({ mode, rec, picked, current }) {
  if (mode !== 'auto' && (mode !== 'over' || picked)) return null
  return rec.minutes === current ? null : rec.minutes
}

// 화면 종류(템플릿 id) → 사용자용 이름. 표시에만 쓴다 (데이터·API 는 id 그대로). 모르는 id 는 '일반 화면'
const SCENE_KIND_NAMES = {
  section_title: '표지 화면', title_bullets: '글머리 화면', image_focus: '그림 화면', slide_image: '원본 슬라이드 화면',
  steps: '단계 화면', cards: '카드 화면', big_statement: '한 문장 강조 화면', definition: '용어 정의 화면', checklist: '체크리스트 화면',
  explain_lines: '설명 화면', explain_fanout: '갈래 설명 화면', explain_table: '표 화면', explain_flow: '흐름 화면',
  explain_callout: '강조 화면', explain_contrast: '비교 화면', explain_checklist: '확인 목록 화면',
}
export const sceneKindName = (id) => SCENE_KIND_NAMES[id] || '일반 화면'

// 박스 하나만 열어 둔 편집(focus 있음)에서 열린 박스가 사라졌는가: 학습 목표 박스가 아니고 열린 섹션도 없으면 전체 편집(allOpen)으로 본다.
// 안 그러면 남은 섹션은 읽기 전용 카드라 수정·삭제·추가 버튼이 하나도 없다.
export const outlineEditAllOpen = ({ focus, sections, openKeys }) => {
  if (focus === null || focus === undefined) return true
  if (focus === 'objectives') return false
  return !(sections || []).some((s) => openKeys && openKeys.has(s.key))
}

// 목차 편집 화면에 [취소]/[완료]를 누를 곳이 있는가: 전체 편집이거나 학습 목표 박스, 또는 열린 섹션 박스가 하나라도 남아 있으면 있다.
// 박스 하나만 열어 둔 채 그 섹션을 지우면 없어져서, 편집 화면에서 못 나가고 [영상 만들기]도 못 누른다 (그때는 아래 줄 버튼을 따로 보인다)
export const outlineEditHasDoneButtons = ({ allOpen, objectivesOpen, sections, openKeys }) => Boolean(
  allOpen || objectivesOpen || (sections || []).some((s) => openKeys && openKeys.has(s.key)))
