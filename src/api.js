// 서버 호출은 모두 이 파일에서만 한다. 경로는 항상 /api/... (개발 서버의 Vite proxy가 FastAPI로 넘긴다).

export class ApiError extends Error {
  constructor(code, status) {
    super(code)
    this.code = code // 서버의 짧은 오류 식별자(busy, bad_extension ...) 또는 network_error
    this.status = status
  }
}

async function request(path, options) {
  let res
  try {
    res = await fetch(path, options)
  } catch {
    throw new ApiError('network_error', 0)
  }
  let body = null
  try {
    body = await res.json()
  } catch {
    // JSON이 아닌 응답은 아래에서 상태 코드로만 판단한다
  }
  if (!res.ok) throw new ApiError((body && body.error) || 'bad_response', res.status)
  return body
}

export const getConfig = () => request('/api/config')
export const listJobs = () => request('/api/jobs').then((b) => b.jobs)
export const getJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}`)
export const createJob = (file) => {
  const form = new FormData()
  form.append('file', file) // 서버는 file 필드 하나만 받는다
  return request('/api/jobs', { method: 'POST', body: form })
}
// 흐름 B: 문서 파일 1개 이상 + 주제·분량(선택) → 목차까지 만들고 확인을 기다린다 (audience 는 API 만 받고 화면은 보내지 않는다)
export const createDocJob = ({ topic, audience, minutes, files }) => {
  const form = new FormData()
  if (topic) form.append('topic', topic) // 비우면 서버가 문서에서 정한다
  if (audience) form.append('audience', audience)
  if (minutes) form.append('minutes', String(minutes))
  for (const f of files || []) form.append('files', f)
  return request('/api/doc-jobs', { method: 'POST', body: form })
}
export const getOutline = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline`)
export const approveJob = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/approve`, { method: 'POST' })
// 목차 확인 화면의 표시(수정됨·직접 추가)와 편집용: GET /outline 내용 + 섹션·핵심 내용 id, mark, editable, base_sha256
export const getOutlineEdit = (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline/edit`)
// 목차 확인 화면의 수정하기 저장: {base_sha256, title, objectives, sections}. 승인은 하지 않는다 (승인은 approveJob 그대로)
export const saveOutline = (jobId, body) => request(`/api/jobs/${encodeURIComponent(jobId)}/outline`, {
  method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})
