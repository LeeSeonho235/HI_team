import { useLayoutEffect, useRef, useState } from 'react'

// 쪽 넘기기 목록의 높이를 꽉 찬 쪽에 맞춰 둔다: 마지막 쪽에 항목이 적으면 목록이 짧아져
// 아래 쪽 넘기기 버튼·다음 칸이 위로 당겨지고, 페이지 맨 아래에서는 화면 전체가 튀었다.
// full(지금 쪽이 꽉 찼다)일 때 잰 높이를 기억해 min-height 로 쓴다. key(한 쪽 항목 수 등)가 바뀌면 다시 잰다.
// on 이 false 면(쪽이 하나뿐) 높이를 잡지 않는다.
export function useKeepHeight(on, full, key) {
  const ref = useRef(null)
  const [height, setHeight] = useState(0)
  const [prevKey, setPrevKey] = useState(key)
  if (prevKey !== key) { // 화면 폭이 바뀌어 한 쪽 항목 수가 달라지면 예전 높이는 버린다
    setPrevKey(key)
    setHeight(0)
  }
  useLayoutEffect(() => {
    const el = ref.current
    if (!on || !full || !el) return
    const h = el.offsetHeight
    if (h > 0 && h !== height) setHeight(h)
  })
  return [ref, on && height > 0 ? { minHeight: `${height}px` } : undefined]
}
