import { useRef, useState } from 'react'
import { errorText } from '../lib/format'

const STATE_LABELS = { pending: '대기 중', running: '만드는 중', review: '목차 확인 대기', failed: '실패' }

const CONFIRM_GAP_MS = 500 // 묻기 시작하고 이 시간 안에 다시 누른 것(더블클릭)은 지우지 않는다

const TRASH = (
  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" />
  </svg>
)

// 아직 끝나지 못한 작업 목록 (누르면 그 작업 화면으로). 마이페이지와 첫 화면이 함께 쓴다. 없으면 줄 전체를 숨긴다.
// onDelete 가 있으면(마이페이지만) 제목 옆에 회색 휴지통 하나: 누르면 그 자리(제목 옆)에 버건디 휴지통(지우기)·✕(그만두기)와 그 오른쪽 안내가 나오고,
// 알약을 눌러 지울 작업을 고르고(연분홍 + ✓), 버건디 휴지통을 누르면 "N개를 지울까요? 휴지통을 한 번 더 누르면 지워져요"로 한 번 더 묻고, 휴지통을 다시 누르면 하나씩 지운다 (서버는 한 번에 한 작업). 끝나면 onDeleted 로 목록을 다시 받는다. 못 지운 작업은 고른 채로 남기고 이유를 보여 준다
export default function UnfinishedJobs({ jobs, title, id, onSelect, onDelete, onDeleted }) {
  const [picking, setPicking] = useState(false)
  const [picked, setPicked] = useState(() => new Set())
  const [confirming, setConfirming] = useState(false) // 버건디 휴지통을 누른 뒤 "지울까요?" 묻는 중
  const askedAt = useRef(0)
  const [progress, setProgress] = useState(null) // 지우는 중: { done, total }
  const [error, setError] = useState('')
  if (jobs.length === 0) return null

  const deleting = progress !== null
  const chosen = jobs.filter((j) => picked.has(j.job_id)).map((j) => j.job_id) // 목록에서 이미 빠진 작업은 세지 않는다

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

  return (
    <section className={`mypage-unfinished${picking ? ' is-picking' : ''}`} aria-labelledby={id}>
      <div className="mypage-unfinished-head">
        <h2 id={id} className="section-title">{title}</h2>
        {onDelete && !picking && (
          <button type="button" className="mypage-icon" onClick={() => setPicking(true)} aria-label="지울 작업 고르기" title="지울 작업 고르기">
            {TRASH}
          </button>
        )}
        {picking && (
          <div className="mypage-pick-bar">
            <button type="button" className={`mypage-icon mypage-icon-confirm${confirming && !deleting ? ' is-asking' : ''}`} disabled={deleting || chosen.length === 0} onClick={pressTrash}
              aria-label={confirming ? `고른 ${chosen.length}개 정말 지우기` : chosen.length > 0 ? `고른 ${chosen.length}개 지우기` : '지우기'} title="지우기">
              {TRASH}
            </button>
            <button type="button" className="mypage-icon" disabled={deleting} onClick={() => (confirming ? setConfirming(false) : stopPicking())}
              aria-label={confirming ? '지우지 않기' : '지우기 그만두기'} title="그만두기">
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg>
            </button>
            <span className="mypage-pick-hint" role="status">
              {deleting ? `지우는 중… (${progress.done}/${progress.total})`
                : confirming ? <><strong>{chosen.length}개</strong>를 지울까요? 휴지통을 한 번 더 누르면 지워져요</>
                  : chosen.length > 0 ? <>작업을 <strong>{chosen.length}개</strong> 골랐어요</> : '지울 작업을 골라 주세요'}
            </span>
          </div>
        )}
      </div>
      <ul className="mypage-list">
        {jobs.map((j) => {
          const on = picking && picked.has(j.job_id)
          return (
            <li key={j.job_id}>
              <button type="button" className={`chip${on ? ' is-picked' : ''}`} disabled={picking && deleting}
                aria-pressed={picking ? on : undefined} onClick={() => (picking ? toggle(j.job_id) : onSelect(j.job_id))}>
                {j.name || j.job_id.slice(0, 8)} · {STATE_LABELS[j.state] || j.state}
                {on && <span className="mypage-picked-mark" aria-hidden="true">✓</span>}
              </button>
            </li>
          )
        })}
      </ul>
      {error && <p className="error-text mypage-job-error" role="alert">{error}</p>}
    </section>
  )
}
