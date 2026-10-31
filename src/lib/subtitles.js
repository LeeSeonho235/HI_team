// 자막 선택과 결과 화면의 자막 (규칙은 server/api/subtitles.py 와 같다). 화면 파일에는 연결 줄만 둔다.
// 값은 off | file | burn, 기본 off. off 면 서버로 보내는 요청(업로드 FormData, 승인 본문)과 결과 화면이 자막 전과 같다.

export const OFF = 'off'
export const SUBTITLE_OPTIONS = [
  { value: 'off', label: '자막 없음' },
  { value: 'file', label: '자막 파일만' },
  { value: 'burn', label: '영상에 자막 넣기' },
]
const VALUES = SUBTITLE_OPTIONS.map((o) => o.value)

// 목록 밖 값은 off 로 본다 (화면이 고를 수 있는 값만 서버로 간다)
export const subtitleMode = (value) => (VALUES.includes(value) ? value : OFF)

// 흐름 A 업로드: file·burn 일 때만 subtitles 필드를 더한다 (off 면 form 이 그대로)
export function appendSubtitles(form, value) {
  const mode = subtitleMode(value)
  if (mode !== OFF) form.append('subtitles', mode)
  return form
}

// 흐름 B 승인(POST /approve)의 fetch 옵션: off 면 본문 없이 (자막 전과 같은 요청), 아니면 JSON {"subtitles": 값}
export function approveOptions(value) {
  const mode = subtitleMode(value)
  if (mode === OFF) return { method: 'POST' }
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subtitles: mode }) }
}

// 대본 수정 뒤 영상과 같은 ?v= 를 붙인다 (주소가 같아서 새로 받게 하려고)
export const withVersion = (url, version) => (version ? `${url}?v=${version}` : url)

const isApiUrl = (url) => typeof url === 'string' && url.startsWith('/api/')

// 결과 화면의 강의 하나의 자막: 서버가 자막 파일이 있을 때만 lectures[i].subtitles{vtt_url, srt_url}을 준다.
// 없으면 null (화면이 자막 전과 같다). trackUrl 은 result.subtitles 가 file 일 때만 (burn 은 영상에 이미 글자가 있다).
export function lectureSubtitles(result, lecture, version = 0) {
  const subs = lecture && lecture.subtitles
  if (!result || !subs || !isApiUrl(subs.vtt_url) || !isApiUrl(subs.srt_url)) return null
  const vttUrl = withVersion(subs.vtt_url, version)
  return {
    vttUrl,
    srtUrl: withVersion(subs.srt_url, version),
    trackUrl: result.subtitles === 'file' ? vttUrl : null,
  }
}
