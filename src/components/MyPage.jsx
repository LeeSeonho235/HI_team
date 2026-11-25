import Gallery from './Gallery'
import UnfinishedJobs from './UnfinishedJobs'

// 마이페이지: 내가 만든 작업 (관리자는 모두의 작업). 다 만든 영상은 갤러리 카드로, 만드는 중이거나 실패한 작업은 아래 목록으로.
// 영상 파일 다운로드는 결과 화면에서 그대로. 두 칸 모두 제목 옆 휴지통으로 골라 지운다 (관리자는 남의 영상도, 서버가 can_edit 로 확인).
export default function MyPage({ jobs, admin, email, onSelect, onDelete, onDeleted }) {
  const others = admin
  const unfinished = jobs.filter((j) => j.kind !== 'example' && j.state !== 'done')
  return (
    <>
      <section className="panel mypage-head" aria-labelledby="mypage-title">
        <h2 id="mypage-title" className="panel-title">마이페이지</h2>
        <p className="muted">{email}{others ? ' · 관리자: 다른 사용자의 작업도 함께 보여요' : ''}</p>
      </section>
      <Gallery jobs={jobs} onSelect={onSelect} title={others ? '전체 영상' : '내 영상'} emptyText="아직 만든 영상이 없어요" mode="mine" onDelete={onDelete} onDeleted={onDeleted} />
      <UnfinishedJobs jobs={unfinished} title="진행 중이거나 끝나지 못한 작업" id="mypage-unfinished-title" onSelect={onSelect} onDelete={onDelete} onDeleted={onDeleted} />
    </>
  )
}
