import { useRef, useState } from 'react'
import { errorText } from '../lib/format'

const CONFIRM_GAP_MS = 500 // 묻기 시작하고 이 시간 안에 다시 누른 것(더블클릭)은 지우지 않는다

const TRASH = (
  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" />
  </svg>
)

// 마이페이지 휴지통 고르기 (끝나지 못한 작업·내 영상이 함께 쓴다).
// 제목 옆 회색 휴지통 하나: 누르면 그 자리에 버건디 휴지통(지우기)·✕(그만두기)와 오른쪽 안내가 나오고, 항목을 눌러 고른다.
// 버건디 휴지통을 누르면 "N개를 지울까요? 휴지통을 한 번 더 누르면 지워져요"로 한 번 더 묻고, 다시 누르면 하나씩 지운다 (서버는 한 번에 한 작업).
// 끝나면 onDeleted 로 목록을 다시 받는다. 못 지운 작업은 고른 채로 남기고 이유를 보여 준다.
// ids: 지금 목록의 작업 id 전부 (쪽을 넘겨도 고른 것은 이어진다). extra: 휴지통 오른쪽에 둘 것 (쪽 넘기기 등). noun: 안내에 쓰는 말 (작업 | 영상)
export function useDeletePick({ ids, onDelete, onDeleted, extra = null, noun = '작업' }) {
  const [picking, setPicking] = useState(false)
  const [picked, setPicked] = useState(() => new Set())
  const [confirming, setConfirming] = useState(false) // 버건디 휴지통을 누른 뒤 "지울까요?" 묻는 중
  const askedAt = useRef(0)
  const [progress, setProgress] = useState(null) // 지우는 중: { done, total }
  const [error, setError] = useState('')

  const deleting = progress !== null
  const chosen = ids.filter((id) => picked.has(id)) // 목록에서 이미 빠진 작업은 세지 않는다

  function stopPicking() {
    setPicking(false)
    setConfirming(false)
    setPicked(new Set())
    setError('')
  }

  function toggle(jobId) {
    setError('')
    setConfirming(false) // 고른 것이 바뀌면 묻기 전으로
    setPicked((s) => {
      const next = new Set(s)
      if (next.has(jobId)) next.delete(jobId)
      else next.add(jobId)
      return next
    })
  }

  function pressTrash() {
    setError('')
    if (!confirming) {
      askedAt.current = Date.now()
      setConfirming(true)
    } else if (Date.now() - askedAt.current >= CONFIRM_GAP_MS) {
      removePicked()
    }
  }

  async function removePicked() {
    setError('')
    const failed = []
    let code = null
    setProgress({ done: 0, total: chosen.length })
    for (const [i, jobId] of chosen.entries()) {
      try {
        await onDelete(jobId)
      } catch (e) {
        if (e.code !== 'job_not_found') { // 이미 없어진 작업은 지운 것으로 친다
          failed.push(jobId)
          code = code ?? e.code
        }
      }
      setProgress({ done: i + 1, total: chosen.length })
    }
    setProgress(null)
    setConfirming(false)
    if (onDeleted) onDeleted()
    if (failed.length === 0) {
      stopPicking()
    } else {
      setPicked(new Set(failed))
      setError(`${failed.length}개는 지우지 못했어요. ${errorText(code)}`)
    }
  }

  const controls = !onDelete ? extra : !picking ? (
    <>
      <button type="button" className="mypage-icon" onClick={() => setPicking(true)} aria-label={`지울 ${noun} 고르기`} title={`지울 ${noun} 고르기`}>
        {TRASH}
      </button>
      {extra}
    </>
  ) : (
    <div className="mypage-pick-bar">
      <button type="button" className={`mypage-icon mypage-icon-confirm${confirming && !deleting ? ' is-asking' : ''}`} disabled={deleting || chosen.length === 0} onClick={pressTrash}
        aria-label={confirming ? `고른 ${chosen.length}개 정말 지우기` : chosen.length > 0 ? `고른 ${chosen.length}개 지우기` : '지우기'} title="지우기">
        {TRASH}
      </button>
      <button type="button" className="mypage-icon" disabled={deleting} onClick={() => (confirming ? setConfirming(false) : stopPicking())}
        aria-label={confirming ? '지우지 않기' : '지우기 그만두기'} title="그만두기">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg>
      </button>
      {extra}
      <span className="mypage-pick-hint" role="status">
        {deleting ? `지우는 중… (${progress.done}/${progress.total})`
          : confirming ? <><strong>{chosen.length}개</strong>를 지울까요? 휴지통을 한 번 더 누르면 지워져요</>
            : chosen.length > 0 ? <>{noun}을 <strong>{chosen.length}개</strong> 골랐어요</> : `지울 ${noun}을 골라 주세요`}
      </span>
    </div>
  )

  const errorLine = error ? <p className="error-text mypage-job-error" role="alert">{error}</p> : null
  return { picking, picked, deleting, toggle, controls, errorLine }
}
