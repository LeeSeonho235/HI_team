// 메인 화면 맨 아래 "나만의 용어 사전" 영역의 순수 판단 (React 없음). 테스트: glossarySection.test.js (node --test)
// 상단 바 [나만의 용어 사전]: 메인에 영역이 보이면 그 자리로 부드럽게 내려가고, 다른 화면이면 메인으로 간 뒤 내려간다.
// 예전 용어 사전 페이지 주소(#glossary)로 들어와도 메인의 이 영역으로 연결한다 (즐겨찾기·링크가 깨지지 않게)
import { GLOSSARY_HASH } from './glossaryEdit.js'

// 영역 요소의 id. 주소 해시(#glossary)와 같은 이름이면 브라우저가 스스로 점프하므로 다르게 둔다
export const GLOSSARY_SECTION_ID = 'glossary-section'

// 영역을 보여 줄지: 로그인한 사람이 메인(첫 화면)에 있을 때만
export const showGlossarySection = ({ loggedIn, home }) => Boolean(loggedIn && home)

// 버튼을 눌렀을 때: 영역이 이미 보이면 'scroll', 아니면 'home' (메인으로 간 뒤 영역이 그려지면 내려간다)
export const glossaryAction = (visible) => (visible ? 'scroll' : 'home')

// 주소 해시 → 화면. #glossary 는 메인으로 열고 영역으로 내려가기를 기다린다 (jump)
export function viewFromHash(hash, parsedView = null) {
  if (parsedView === 'mine') return { view: 'mine', jump: false }
  return { view: 'home', jump: hash === GLOSSARY_HASH }
}

// 영역으로 내려간다. 움직임 줄이기를 켠 사람에게는 바로 이동. 영역이 없으면 false
export function scrollToGlossary(doc, win) {
  const el = doc && doc.getElementById(GLOSSARY_SECTION_ID)
  if (!el) return false
  const reduce = Boolean(win && win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches)
  el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  return true
}
