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
