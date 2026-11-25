import { useState } from 'react'
import { clampPage, pageCount } from '../lib/glossaryEdit'
import { useKeepHeight } from '../lib/useKeepHeight'
import { useDeletePick } from './DeletePick'

const STATE_LABELS = { pending: '대기 중', running: '만드는 중', review: '목차 확인 대기', failed: '실패' }
const PAGE_SIZE = 10 // 한 쪽에 알약 10개. 넘으면 목록 아래 가운데에 ‹ 1 / 3 › (내 영상 쪽 넘기기와 같은 자리·모양)

const Arrow = ({ d }) => (
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
)

// 아직 끝나지 못한 작업 목록 (누르면 그 작업 화면으로). 없으면 줄 전체를 숨긴다.
// onDelete 가 있으면(마이페이지) 제목 옆 휴지통으로 골라 지운다 (DeletePick.jsx). 고르는 중에는 알약을 누르면 고른다 (연분홍 + ✓)
export default function UnfinishedJobs({ jobs, title, id, onSelect, onDelete, onDeleted }) {
  const [page, setPage] = useState(0)
  // 쪽 넘기기: 지워서 쪽 수가 줄면 마지막 쪽으로. 고르기는 쪽을 넘겨도 이어진다 (다른 쪽에서 고른 것도 함께 지운다)
  const pages = pageCount(jobs.length, PAGE_SIZE)
  const current = clampPage(page, jobs.length, PAGE_SIZE)
  const pageJobs = jobs.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)
  const [listRef, listStyle] = useKeepHeight(pages > 1, pageJobs.length === PAGE_SIZE, PAGE_SIZE) // 마지막 쪽에 알약이 적어도 목록 높이 그대로
  const pager = pages > 1 && (
    <nav className="gallery-pager" aria-label="끝나지 못한 작업 쪽 넘기기">
      <button type="button" className="gallery-pager-btn" disabled={current === 0} onClick={() => setPage(current - 1)} aria-label="이전 쪽" title="이전 쪽">
        <Arrow d="m15 18-6-6 6-6" />
      </button>
      <span className="gallery-pager-count" aria-live="polite">{current + 1} / {pages}</span>
      <button type="button" className="gallery-pager-btn" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} aria-label="다음 쪽" title="다음 쪽">
        <Arrow d="m9 18 6-6-6-6" />
      </button>
    </nav>
  )
  const { picking, picked, deleting, toggle, controls, errorLine } = useDeletePick({ ids: jobs.map((j) => j.job_id), onDelete, onDeleted })
  if (jobs.length === 0) return null

  return (
    <section className={`mypage-unfinished${picking ? ' is-picking' : ''}`} aria-labelledby={id}>
      <div className="mypage-unfinished-head">
        <h2 id={id} className="section-title">{title}</h2>
        {controls}
      </div>
      <ul className="mypage-list" ref={listRef} style={listStyle}>
        {pageJobs.map((j) => {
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
      {pager}
      {errorLine}
    </section>
  )
}
