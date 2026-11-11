// 로그아웃·계정 전환 때 화면을 정리하는 순수 함수 (React 없음). 테스트: accountSwitch.test.js (node --test)

// 로그인한 계정을 가리키는 값: 로그인하지 않았으면 null (로그인이 꺼진 서버도 null)
export const accountKey = (session) => (session && session.user && session.user.id) || null

// 이전 계정이 있었고 지금 계정이 다르면 (로그아웃, 만료, 다른 계정으로 로그인) 화면을 정리한다.
// 처음 불러올 때(prev undefined)와 로그인하지 않은 채 들어와 로그인한 경우(prev null)는 정리하지 않는다:
// 로그아웃 상태에서 연 #job 주소는 로그인한 뒤 그대로 연다. 토큰을 새로 받아도(같은 계정) 정리하지 않는다
export const shouldResetForAccount = (prev, next) => Boolean(prev) && prev !== next

// 방문 기록에 남기는 state: #118 의 pushed 표시에 어느 계정에서 쌓은 기록인지(acct)를 덧붙인다
export const historyState = (acct, pushed = false) => (pushed ? { pushed: true, acct } : { acct })

// 뒤로·앞으로 가기로 온 기록이 다른 계정(또는 로그아웃 전후)에서 쌓은 것인지.
// acct 표시가 없는 기록(이 표시를 넣기 전의 기록, 새로 연 탭의 첫 기록)은 판단할 수 없어 그대로 연다
export const isOtherAccountEntry = (state, acct) => Boolean(state) && typeof state === 'object'
  && Object.prototype.hasOwnProperty.call(state, 'acct') && state.acct !== acct

// 로그아웃 때 지울 이 브라우저의 작업별 기록: title:<job id> (고친 제목), docForm:<job id> (보낸 주제·분량).
// 배속(video:rate)과 읽는 법 패널(pron-panel-open)처럼 작업과 상관없는 설정은 남긴다
const JOB_KEY = /^(title|docForm):/
export const jobStorageKeys = (keys) => Array.from(keys || []).filter((k) => typeof k === 'string' && JOB_KEY.test(k))

// storage: window.localStorage 같은 것 (length, key(i), removeItem). 못 지워도 화면은 그대로 (오류를 던지지 않는다)
export function clearJobStorage(storage) {
  try {
    const keys = []
    for (let i = 0; i < storage.length; i += 1) keys.push(storage.key(i))
    for (const k of jobStorageKeys(keys)) storage.removeItem(k)
  } catch { /* 저장소를 못 쓰는 브라우저 */ }
}
