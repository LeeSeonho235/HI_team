// 끌어 옮기는 중 가장자리 자동 스크롤의 속도 계산 (순수 함수).
// y: 포인터 세로 위치, top·bottom: 스크롤 영역(화면)의 위·아래 가장자리 (같은 좌표계).
// 가장자리에서 zone(px) 안이면 가까울수록 빠르게, 가장자리 밖이면 최대 속도. 위쪽은 음수(위로), 아래쪽은 양수(아래로), 그 밖은 0.
export const EDGE_ZONE = 60
export const MAX_SPEED = 24

export function autoScrollSpeed(y, top, bottom, { zone = EDGE_ZONE, max = MAX_SPEED } = {}) {
  if (![y, top, bottom, zone, max].every(Number.isFinite) || zone <= 0 || max <= 0 || bottom <= top) return 0
  const toTop = y - top
  const toBottom = bottom - y
  const fromTop = toTop < zone
  const fromBottom = toBottom < zone
  if (!fromTop && !fromBottom) return 0
  // 영역이 아주 좁아 양쪽 구역이 겹치면 더 가까운 쪽
  const up = fromTop && (!fromBottom || toTop <= toBottom)
  const dist = up ? toTop : toBottom
  const ratio = Math.min(1, Math.max(0, (zone - dist) / zone))
  const speed = Math.max(1, Math.round(ratio * max))
  return up ? -speed : speed
}
