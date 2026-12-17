import { useRef, useState } from 'react'
import { useConfirm } from './ConfirmDialog'
import { isRebuilding } from '../lib/jobMerge'
import { computeStages, errorText, failureCode, formatDuration, knownErrorText, lectureElapsedMs, lectureFinishMs, readProgressText, remainingTimeText, stageElapsedMs } from '../lib/format'

const DOING = {
  import: 'PPT 읽는', sources: '문서 읽는', outline: '목차 만드는', review: '목차 확인 기다리는',
  scenes: '장면 만드는', script: '대본 만드는', lecture: '영상 만드는',
}

// 진행 영역: 박스 하나에 지금 하는 일(씬 만드는 중… 대본 만드는 중… 영상 만드는 중…)이 차례로 바뀌어 뜨고,
// 아래 막대가 전체 진행을 채운다 (영상 만들기는 씬 진행만큼 조금씩, 남은 시간 어림도 함께). 실패하면 멈춘 단계와 (아는 오류면) 안내, 오른쪽 아래 [다시 시도]. 오류 식별자는 화면에 보이지 않는다
export default function ProgressPanel({ job, nowMs, onRetry, onNew, onCancel, retryError, retrying = false, disconnected = false }) {
  const [askConfirm, confirmDialog] = useConfirm() // [취소] 확인
  const [cancelling, setCancelling] = useState(false)
  const [cancelError, setCancelError] = useState('')
  // 문서 흐름에서 목차를 승인한 뒤에는 이미 끝난 앞 단계(문서 읽기·목차 만들기·목차 확인)를 빼고 영상 쪽 단계만 보여 준다
  const all = computeStages(job)
  const approved = all.some((s) => s.key === 'review' && s.state === 'done')
  const stages = approved ? all.filter((s) => !['sources', 'outline', 'review'].includes(s.key)) : all
  const failed = job.state === 'failed'
  const code = failureCode(job) || (failed ? 'unknown' : null)
  const cancelled = failed && code === 'cancelled' // 사용자가 취소한 작업: 실패가 아니라 "취소했어요"로 보인다
  const sameAgain = failed && !cancelled && job.retry_count > 0 && job.retry_from === code // 다시 시도했는데 같은 이유로 또 멈췄다: 막다른 길이 되지 않게 자료를 바꾸거나 새로 만들도록 안내한다
  const elapsed = lectureElapsedMs(job, nowMs)
  // 지금 단계: 진행 중 → 실패한 단계 → 아직 시작 안 한 첫 단계 → (다 끝났으면) 마지막
  let index = stages.findIndex((s) => s.state === 'running')
  if (index < 0) index = stages.findIndex((s) => s.state === 'failed')
  if (index < 0) index = stages.findIndex((s) => s.state === 'pending')
  if (index < 0) index = stages.length - 1
  const now = stages[index]
  const readText = now.key === 'sources' && now.state === 'running' ? readProgressText(job) : '' // 글자 없는 PDF를 읽는 동안
  // 새로고침해서 결과를 아직 모르는 채로 장면 다시 만들기 중인 작업을 연 경우: 취소할 수 없는 작업이라 [취소]를 숨기고 그렇게 알린다 (끝나면 결과 화면으로 바뀐다)
  const rebuilding = isRebuilding(job)
  const doingText = rebuilding ? '고친 장면을 다시 만드는 중… 끝나면 영상 화면으로 돌아가요' : readText || (cancelled ? '취소했어요' : now.state === 'failed' ? '영상을 만들지 못했어요' : job.state === 'pending' ? '곧 시작해요…' : `${DOING[now.key] || now.label} 중…`)
  // 진행 막대: 끝난 단계 + 지금 단계의 일부 (영상 만들기는 씬 진행만큼, 나머지는 반쯤으로 본다)
  const done = stages.filter((s) => s.state === 'done').length
  const progress = job.progress
  const partial = now.state !== 'running' ? 0
    : now.key === 'lecture' && progress && progress.scene_count > 0 ? progress.scene / progress.scene_count : 0.5
  const percent = Math.round(Math.min(1, (done + partial) / stages.length) * 100)
  // 영상 만들기의 남은 시간: 씬이 하나 끝날 때마다 끝날 때를 다시 어림하고 (lectureFinishMs: 대본 글자 수로 무게를 단다),
  // 그 사이에는 그 시각까지 초를 세어 내려간다 (경과 시간으로 매번 다시 나누면 숫자가 오르내린다)
  const finishAt = useRef(null) // {scene, ms}: 마지막으로 어림한 씬 수와 끝날 것 같은 경과 ms
  let remaining = null
  if (now.key === 'lecture' && now.state === 'running' && elapsed !== null && progress && progress.stage === 'lecture') {
    if (!finishAt.current || finishAt.current.scene !== progress.scene) {
      const ms = lectureFinishMs(progress, elapsed)
      finishAt.current = ms === null ? null : { scene: progress.scene, ms }
    }
    if (finishAt.current) remaining = Math.max(0, finishAt.current.ms - elapsed) / 1000
  }
  // 대본·씬 단계는 씬 진행을 알려 주지 않는다 (분량이 길면 몇 분 걸린다): 경과 시간을 같이 보여 화면이 멈춘 것처럼 보이지 않게 한다
  const stageElapsed = now.state === 'running' && (now.key === 'script' || now.key === 'scenes' || now.key === 'outline') ? stageElapsedMs(job, now.key, nowMs) : null
  const timeText = stageElapsed !== null ? `${formatDuration(Math.floor(stageElapsed / 1000))} 지났어요`
    : now.key !== 'lecture' || now.state !== 'running' ? ''
    : remainingTimeText(remaining)

  async function cancel() {
    if (!(await askConfirm({ title: '만들기를 취소할까요?', text: '나중에 [다시 시도]를 누르면 멈춘 곳부터 이어서 만들어요.', confirmLabel: '취소하기', cancelLabel: '계속 만들기' }))) return
    setCancelling(true)
    setCancelError('')
    try {
      await onCancel()
    } catch (e) {
      setCancelError(errorText(e.code))
      setCancelling(false)
    }
  }

  return (
    <section className="panel progress-panel" aria-labelledby="progress-title">
      {/* 실패하면 제목은 흐리게: 어떤 작업인지만 알려 준다 */}
      <h2 id="progress-title" className={failed ? 'panel-title progress-title-failed' : 'panel-title'}>
        {job.name || '작업'}
      </h2>

      <div className={failed ? 'progress-now is-failed' : 'progress-now'}>
        {/* key: 단계가 바뀔 때마다 문구가 새로 떠오른다 */}
        <p key={`${now.key}-${now.state}`} className={failed ? 'progress-doing progress-failed' : 'progress-doing'} aria-live="polite">
          {/* 실패: 문구 앞에 경고 삼각형 */}
          {failed && (
            <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true" focusable="false"
              fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 3.5L2.5 20h19L12 3.5zM12 10v4.5M12 17.2v.1" />
            </svg>
          )}
          {doingText}
        </p>
        {/* 실패하면 몇 단계인지는 빼고 [다시 시도] 안내만 */}
        {!failed && (
          <p className="progress-detail muted">
            {/* 좁은 화면에서는 덩어리(단계 / 장면 / 남은 시간) 사이에서만 줄이 바뀐다 */}
            <span className="nowrap">{stages.length}단계 중 {index + 1}단계</span>
            {now.sceneText && <> <span className="nowrap">· 장면 {now.sceneText}</span></>}
            {timeText && <> <span className="nowrap">· {timeText}</span></>}
          </p>
        )}
        {/* 상태를 묻다 실패했다 (다음에 묻기가 성공하면 App 이 지운다) */}
        {!failed && disconnected && <p className="progress-detail error-text" role="status">서버와 연결이 끊겼어요. 다시 연결하는 중이에요…</p>}
        {!failed && (
          <div className="progress-bar" role="progressbar" aria-label="전체 진행" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
            <span className="progress-fill" style={{ width: `${percent}%` }} />
          </div>
        )}
      </div>

      {!failed && onCancel && job.state === 'running' && !rebuilding && (
        <div>
          {cancelError && <p className="error-text" role="alert">{cancelError}</p>}
          <p className="actions progress-retry">
            <button type="button" className="ghost progress-cancel" disabled={cancelling} onClick={cancel}>{cancelling ? '취소하는 중…' : '취소'}</button>
          </p>
        </div>
      )}
      {confirmDialog}

      {failed && (
        <div role="alert">
          <p className="error-text">{sameAgain ? '다시 같은 문제로 멈췄어요. 자료를 바꿔 보세요.' : '다시 시도하면 멈춘 곳부터 이어서 만들어요.'}</p>
          {!cancelled && knownErrorText(code, job.exceeded, job.failed_scene) && <p className="guide">{knownErrorText(code, job.exceeded, job.failed_scene)}</p>}
          {sameAgain && <p className="guide">[새로 만들기]로 자료를 고쳐서 다시 올리거나, 잠시 뒤 다시 시도해 보세요.</p>}
          {retryError && <p className="error-text">{retryError}</p>}
          <p className="actions progress-retry">
            {onNew && <button type="button" className="ghost" onClick={onNew}>새로 만들기</button>}
            <button type="button" className={sameAgain ? 'ghost' : 'primary'} disabled={retrying} onClick={onRetry}>{retrying ? '다시 시도하는 중…' : '다시 시도'}</button>
          </p>
        </div>
      )}
    </section>
  )
}
