// 로그인이 켜진 서버의 서명 주소(…?exp=초&sig=…)가 곧 만료되는지. 서명이 없는 주소(로그인이 꺼진 서버, ?v=버전)는 만료가 없다.
// nowSec: 지금(초), marginSec: 이만큼 남았으면 미리 새로 받는다
export const URL_REFRESH_MARGIN_SEC = 5 * 60
export const URL_REFRESH_MS = 45 * 60 * 1000 // 화면을 열어 두면 이 간격으로 새로 받는다 (만료 1시간보다 먼저)

export function urlExpiry(url) {
  if (typeof url !== 'string') return null
  const q = url.split('?')[1]
  if (!q) return null
  const m = q.match(/(?:^|&)exp=([0-9]{1,12})(?:&|$)/)
  return m ? Number(m[1]) : null
}

export function expiresSoon(url, nowSec = Date.now() / 1000, marginSec = URL_REFRESH_MARGIN_SEC) {
  const exp = urlExpiry(url)
  return exp !== null && exp - nowSec <= marginSec
}

// 대본 수정 화면: 새로 받은 GET …/scenes 응답에서 강의 목록(영상·미리보기·자막 주소)만 바꿔 끼운다.
// 장면·대본·고쳐 둔 것은 그대로 (주소만 새로 받는 것이라 화면을 다시 그리지 않는다)
export function withFreshLectures(data, fresh) {
  if (!data || !fresh || !Array.isArray(fresh.lectures)) return data
  return { ...data, lectures: fresh.lectures }
}
