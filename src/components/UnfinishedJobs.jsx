const STATE_LABELS = { pending: '대기 중', running: '만드는 중', review: '목차 확인 대기', failed: '실패' }

// 아직 끝나지 못한 작업 목록 (누르면 그 작업 화면으로). 마이페이지와 첫 화면이 함께 쓴다. 없으면 줄 전체를 숨긴다.
export default function UnfinishedJobs({ jobs, title, id, onSelect }) {
  if (jobs.length === 0) return null
  return (
    <section className="mypage-unfinished" aria-labelledby={id}>
      <h2 id={id} className="section-title">{title}</h2>
      <ul className="mypage-list">
        {jobs.map((j) => (
          <li key={j.job_id}>
            <button type="button" className="chip" onClick={() => onSelect(j.job_id)}>
              {j.name || j.job_id.slice(0, 8)} · {STATE_LABELS[j.state] || j.state}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
