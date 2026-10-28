import { computeStages, failureCode, formatElapsed, knownErrorText, lectureElapsedMs } from '../lib/format'

// 진행 영역: 단계 4개의 순서와 상태, 영상 만들기의 씬 진행·경과 시간, 실패 시 오류 식별자와 다시 시도
export default function ProgressPanel({ job, nowMs, onRetry, retryError }) {
  const stages = computeStages(job)
  const failed = job.state === 'failed'
  const code = failureCode(job) || (failed ? 'unknown' : null)
  const elapsed = lectureElapsedMs(job, nowMs)

  return (
    <section className="panel" aria-labelledby="progress-title">
      <h2 id="progress-title" className="panel-title">
        {job.name || '작업'} — {failed ? '실패' : '만드는 중'}
      </h2>

      <ol className="stage-list">
        {stages.map((s, i) => (
          <li key={s.key} className={`stage is-${s.state}`} aria-current={s.state === 'running' ? 'step' : undefined}>
            <span>{i + 1}. {s.label}</span>
            <span className="stage-state">{s.stateLabel}</span>
            {s.sceneText && <span>씬 {s.sceneText}</span>}
            {s.key === 'lecture' && elapsed !== null && s.state !== 'pending' && <span className="muted">경과 {formatElapsed(elapsed)}</span>}
            {s.error && <span className="error-text">({s.error})</span>}
          </li>
        ))}
      </ol>

      {!failed && <progress aria-label="전체 진행" max={stages.length} value={stages.filter((s) => s.state === 'done').length} />}

      {failed && (
        <div role="alert">
          <p className="error-text">작업이 실패했습니다. 오류 식별자: <code>{code}</code></p>
          {knownErrorText(code) && <p className="guide">{knownErrorText(code)}</p>}
          {retryError && <p className="error-text">{retryError}</p>}
          <button type="button" className="primary" onClick={onRetry}>다시 시도</button>
        </div>
      )}
    </section>
  )
}
