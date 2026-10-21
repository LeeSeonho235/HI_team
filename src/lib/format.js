// 화면 표시용 순수 함수 (React 없음). 테스트: format.test.js (node --test)

export const STAGE_ORDER = ['import', 'scenes', 'script', 'lecture']
export const STAGE_LABELS = { import: 'PPT 읽기', scenes: '씬 만들기', script: '대본', lecture: '영상 만들기' }
export const STATE_LABELS = { pending: '대기', running: '진행 중', done: '완료', failed: '실패' }
export const TERMINAL_STATES = ['done', 'failed']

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

// 경과 시간 "m:ss"
export function formatElapsed(ms) {
  if (!Number.isFinite(ms) || ms < 0) return '0:00'
  const total = Math.floor(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

// 업로드 전 검사: 오류 문구 또는 null. 서버도 같은 기준으로 다시 검사한다.
export function validateFile(file, config) {
  if (!file) return null
  if (!file.name.toLowerCase().endsWith('.pptx')) return '.pptx 파일만 올릴 수 있습니다'
  if (config && file.size > config.max_upload_mb * 1024 * 1024) {
    return `파일이 업로드 상한(${config.max_upload_mb}MB)을 넘습니다 (${formatBytes(file.size)})`
  }
  return null
}

// 서버 오류 코드 → 사용자 문구 (모르는 코드는 식별자를 그대로 보여 준다)
const ERROR_TEXT = {
  busy: '다른 작업이 실행 중입니다, 잠시 후 다시 시도하세요',
  rate_limited: '요청이 너무 잦습니다, 잠시 후 다시 시도하세요',
  bad_extension: '.pptx 파일만 올릴 수 있습니다',
  file_too_large: '파일이 업로드 상한을 넘습니다',
  not_a_pptx: '올바른 PPTX 파일이 아닙니다',
  too_many_slides: '슬라이드 수가 상한을 넘습니다',
  zip_too_large: '압축을 풀면 너무 큽니다',
  storage_full: '저장된 작업이 너무 많습니다, 관리자에게 알려 주세요',
  job_not_found: '작업을 찾을 수 없습니다',
  network_error: '서버에 연결할 수 없습니다',
}
export const errorText = (code) => ERROR_TEXT[code] || `오류: ${code}`

// 작업 응답 → 단계 4개의 표시용 목록. 서버가 단계를 주지 않아도 항상 4개를 돌려준다.
export function computeStages(job) {
  const stages = (job && job.stages) || {}
  const progress = job && job.progress
  return STAGE_ORDER.map((key) => {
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
export function lectureElapsedMs(job, nowMs) {
  const s = job && job.stages && job.stages.lecture
  if (!s || !s.started_at) return null
  const start = Date.parse(s.started_at)
  const end = s.finished_at ? Date.parse(s.finished_at) : nowMs
  return Number.isFinite(start) && Number.isFinite(end) ? Math.max(0, end - start) : null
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

// URL 해시 #job=<id> ↔ job_id (32자리 16진수만 받는다)
export function parseJobHash(hash) {
  const m = /^#job=([0-9a-f]{32})$/.exec(hash || '')
  return m ? m[1] : null
}
export const jobHash = (jobId) => (jobId ? `#job=${jobId}` : '')
