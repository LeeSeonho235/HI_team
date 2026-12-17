// 창을 내리거나 다른 탭을 보는 동안 브라우저는 타이머를 늦춘다 (Chrome: 숨긴 지 5분쯤 지나면 약 1분에 한 번).
// 그래서 영상은 서버에서 계속 만들어지는데 화면의 진행·남은 시간은 멈춘 것처럼 보이고, 돌아와도 다음 타이머까지 늦게 바뀐다.
// onPageVisible: 화면이 다시 보이면 바로 fn 을 부른다 (진행을 새로 묻고 시계를 맞추게). 끄는 함수를 돌려준다.
// doc 은 테스트용 (기본: 브라우저의 document. 없으면 아무것도 하지 않는다)
export function onPageVisible(fn, doc = globalThis.document) {
  if (!doc || typeof doc.addEventListener !== 'function') return () => {}
  const handler = () => { if (doc.visibilityState === 'visible') fn() }
  doc.addEventListener('visibilitychange', handler)
  return () => doc.removeEventListener('visibilitychange', handler)
}
