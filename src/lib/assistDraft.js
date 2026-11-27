// AI 도우미와 고친 대본(아직 [이대로 만들기]로 만들지 않은 수정)을 함께 쓰는 규칙. 순수 계산만 둔다 (화면은 AssistPanel·SceneEditor).
// drafts: {장면 번호: 고친 대본} — 저장된 대본과 같은 장면은 들어 있지 않다 (SceneEditor 의 allDrafts·drafts)
//
// - [부탁하기]: 대상 장면에 고친 대본이 있으면 그 글을 base_script 로 보낸다 (도우미가 그 글을 바탕으로 제안하고, 미리보기 "지금"에 보인다)
// - 제안을 받은 뒤 그 장면을 더 고치면 제안은 무효 (다시 부탁해야 한다)
// - [적용] 성공: 그 장면의 고친 대본을 지운다 (도우미 결과가 대신한다). 실패: 남긴다
// - [되돌리기]: 그 장면에 고친 대본이 있으면 막는다. 성공하면 서버가 돌려준 draft(고친 대본을 바탕으로 적용했을 때)를 다시 살린다

export const ASSIST_BASE_LABEL = '지금 (고친 대본)'
export const ASSIST_BASE_HINT = '이 장면의 고친 대본을 바탕으로 부탁해요'
export const ASSIST_DRAFT_STALE = '장면을 더 고쳤어요. 도우미에게 다시 부탁해 주세요'
export const ASSIST_UNDO_DRAFT_WHY = '이 장면에 고친 대본이 있어 되돌릴 수 없어요. 고친 문장을 되돌리거나 [이대로 만들기]로 반영해 주세요'

// 그 장면의 고친 대본 (없으면 null)
export function assistBase(drafts, n) {
  const v = drafts && Object.prototype.hasOwnProperty.call(drafts, n) ? drafts[n] : undefined
  return typeof v === 'string' ? v : null
}

// 제안이 지금 고친 대본과 맞는지: 제안을 받은 뒤 그 장면을 더 고쳤거나(또는 고친 대본을 되돌렸으면) false
export function proposalFresh(proposal, drafts, n) {
  if (!proposal) return false
  const base = typeof proposal.base === 'string' ? proposal.base : null
  return base === assistBase(drafts, n)
}

// [되돌리기]를 막을 이유 (막지 않으면 '')
export const undoBlockedWhy = (drafts, n) => (assistBase(drafts, n) !== null ? ASSIST_UNDO_DRAFT_WHY : '')

// 도우미 적용·되돌리기가 끝난 뒤의 고친 대본 묶음. 바뀌지 않으면 같은 객체를 돌려준다
// ok: 다시 만들기 성공, undo: 되돌리기였는가, base: 적용한 제안의 바탕 글(없으면 null), restore: 되돌리기 응답의 draft (없으면 null)
export function draftsAfterAssist(drafts, n, { ok, undo = false, base = null, restore = null } = {}) {
  const now = drafts || {}
  if (!ok) return now // 실패: 고친 대본은 그대로
  if (!undo) {
    if (typeof base !== 'string' || assistBase(now, n) !== base) return now // 그 사이 다른 글이면 지우지 않는다
    const out = { ...now }
    delete out[n]
    return out
  }
  if (typeof restore !== 'string' || !restore.trim() || assistBase(now, n) !== null) return now // 이미 고친 대본이 있으면 덮어쓰지 않는다
  return { ...now, [n]: restore }
}
