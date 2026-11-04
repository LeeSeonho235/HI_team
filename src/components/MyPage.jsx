import Gallery from './Gallery'

const STATE_LABELS = { pending: '대기 중', running: '만드는 중', review: '목차 확인 대기', failed: '실패' }

// 마이페이지: 내가 만든 작업 (관리자는 모두의 작업). 다 만든 영상은 갤러리 카드로, 만드는 중이거나 실패한 작업은 아래 목록으로.
// 영상 파일 다운로드는 결과 화면에서 그대로 (여기는 목록만).
export default function MyPage({ jobs, email, onSelect }) {
  const others = jobs.some((j) => j.scope === 'other')
  const unfinished = jobs.filter((j) => j.kind !== 'example' && j.state !== 'done')
  return (
    <>
      <section className="panel mypage-head" aria-labelledby="mypage-title">
        <h2 id="mypage-title" className="panel-title">마이페이지</h2>
        <p className="muted">{email}{others ? ' · 관리자: 다른 사용자의 작업도 함께 보여요' : ''}</p>
      </section>
      <Gallery jobs={jobs} onSelect={onSelect} title={others ? '전체 영상' : '내 영상'} emptyText="아직 만든 영상이 없어요" />
      {unfinished.length > 0 && (
        <section className="mypage-unfinished" aria-labelledby="mypage-unfinished-title">
          <h2 id="mypage-unfinished-title" className="section-title">진행 중이거나 끝나지 못한 작업</h2>
          <ul className="mypage-list">
            {unfinished.map((j) => (
              <li key={j.job_id}>
                <button type="button" className="chip" onClick={() => onSelect(j.job_id)}>
                  {j.name || j.job_id.slice(0, 8)} · {STATE_LABELS[j.state] || j.state}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
