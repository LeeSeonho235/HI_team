import { STATE_LABELS } from '../lib/format'

// 최근 작업 목록 (GET /api/jobs 중 직접 올린 것). 선택하면 그 작업 화면으로 돌아간다.
export default function RecentJobs({ jobs, selectedId, onSelect }) {
  return (
    <section className="panel" aria-labelledby="recent-title">
      <h2 id="recent-title" className="panel-title">최근 작업</h2>
      {jobs.length === 0 ? (
        <p className="muted">아직 올린 작업이 없습니다</p>
      ) : (
        <ul className="item-list">
          {jobs.map((j) => (
            <li key={j.job_id} className="row">
              <button type="button" aria-pressed={j.job_id === selectedId} onClick={() => onSelect(j.job_id)}>
                {j.name || j.job_id.slice(0, 8)}
              </button>
              <span className="muted">{STATE_LABELS[j.state] || j.state}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
