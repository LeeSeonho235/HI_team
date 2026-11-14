// 대본 수정 화면 맨 아래 "나만의 용어 사전" 영역의 순수 판단 (React 없음). 테스트: glossarySection.test.js (node --test)
// 영역과 상단 바 [나만의 용어 사전] 버튼은 로그인한 사람이 대본 수정 화면에 있을 때만 있다. 버튼을 누르면 그 영역으로 부드럽게 내려간다.
// 예전 용어 사전 페이지 주소(#glossary)로 들어오면 메인 화면을 보여 준다 (즐겨찾기·링크가 깨지지 않게)

// 영역 요소의 id. 주소 해시(#glossary)와 같은 이름이면 브라우저가 스스로 점프하므로 다르게 둔다
export const GLOSSARY_SECTION_ID = 'glossary-section'

// 대본 수정 화면인지: 끝난 작업(done)을 view=edit 로 열었을 때 (App 이 ResultPanel 에 view 로 넘기고, ResultPanel 이 SceneEditor 를 그린다)
export const isEditScreen = ({ jobId, job, jobView, forbidden = false }) =>
  Boolean(jobId && job && job.state === 'done' && jobView === 'edit' && !forbidden)

// 영역과 버튼을 보여 줄지: 로그인한 사람이 대본 수정 화면에 있을 때만
export const showGlossarySection = ({ loggedIn, editScreen }) => Boolean(loggedIn && editScreen)

// 주소 해시 → 화면 (마이페이지가 아니면 메인). #glossary 도 메인이다 (내려가기 없이)
export const viewFromHash = (parsedView = null) => (parsedView === 'mine' ? 'mine' : 'home')

// 영역으로 내려간다. 움직임 줄이기를 켠 사람에게는 바로 이동. 영역이 없으면 false
export function scrollToGlossary(doc, win) {
  const el = doc && doc.getElementById(GLOSSARY_SECTION_ID)
  if (!el) return false
  const reduce = Boolean(win && win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches)
  el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  return true
}
