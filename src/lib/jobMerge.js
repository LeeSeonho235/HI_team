// 작업 상태(GET /api/jobs/{id}) 응답을 화면 상태에 넣을 때의 규칙 (화면 그리기와 떨어진 순수 함수, 2026-11-26)

// 장면 다시 만들기(대본 수정·발음 교정) 중인 작업: 서버는 작업 전체 state 를 running 으로 보내고 result(영상 주소)를 빼며 edit.state 가 running 이다
export const isRebuilding = (job) => Boolean(job && job.state === 'running' && job.edit && job.edit.state === 'running')

// 지금 화면의 작업(cur)에 새 응답(next)을 넣은 결과.
// - 결과 화면을 보던 작업이 장면 다시 만들기 중이면, 이미 있던 결과를 남기고 done 으로 둔다:
//   그대로 넣으면 결과·대본 수정 화면이 진행 화면으로 바뀌어 고친 대본과 남은 장면 대기열이 사라진다 (대본 수정 화면이 진행을 따로 본다)
// - 그 밖에는 새 응답 그대로
export function mergeJob(cur, next) {
  if (isRebuilding(next) && cur && cur.job_id === next.job_id && cur.result) {
    return { ...next, state: 'done', result: cur.result }
  }
  return next
}
