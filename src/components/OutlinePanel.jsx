import { useEffect, useState } from 'react'
import { getOutline, getOutlineEdit } from '../api'
import { errorText, pointMarkLabel, pointMarks } from '../lib/format'

// 목차 확인 (흐름 B): 문서로 만든 목차를 보여 주고, 사람이 승인해야 영상과 PPT를 만든다.
// 승인하거나, 수정하기로 화면에서 고친 뒤 다시 확인한다. 사람이 고친 핵심 내용에는 표시(수정됨·직접 추가)를 붙인다.
export default function OutlinePanel({ job, onApprove, approving, approveError, onRestart }) {
  const [outline, setOutline] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [editView, setEditView] = useState(null) // GET /outline/edit: 표시와 편집 가능 여부 (못 읽어도 확인·승인은 그대로)
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    let cancelled = false
    getOutline(job.job_id)
      .then((o) => { if (!cancelled) setOutline(o) })
      .catch((e) => { if (!cancelled) setLoadError(errorText(e.code)) })
    return () => { cancelled = true }
  }, [job.job_id])

  useEffect(() => {
    let cancelled = false
    getOutlineEdit(job.job_id)
      .then((v) => { if (!cancelled) setEditView(v) })
      .catch(() => { if (!cancelled) setEditView(null) })
    return () => { cancelled = true }
  }, [job.job_id])

  const marks = pointMarks(editView)
  const canEdit = Boolean(outline && editView && editView.editable && !approving)

  // 편집 화면 자리 (OutlineEditor 는 다음 단계). 취소하면 편집 직전 목차 확인 화면으로 돌아간다.
  if (editing) {
    return (
      <section className="panel" aria-labelledby="outline-title">
        <h2 id="outline-title" className="panel-title">목차 수정</h2>
        <p className="muted" role="status">목차 편집 화면을 준비 중입니다.</p>
        <div className="actions">
          <button type="button" onClick={() => setEditing(false)}>취소</button>
        </div>
      </section>
    )
  }

  return (
    <section className="panel" aria-labelledby="outline-title">
      <h2 id="outline-title" className="panel-title">목차 확인</h2>
      <p className="muted">이 목차대로 씬·대본·영상과 PPT를 만듭니다. 내용과 출처를 확인한 뒤 승인하세요.</p>
      <p className="outline-question">이대로 괜찮으신가요?</p>

      {loadError && <p className="error-text" role="alert">{loadError}</p>}
      {!outline && !loadError && <p className="muted" role="status">목차를 불러오는 중…</p>}

      {outline && (
        <>
          {outline.scanned_files && outline.scanned_files.length > 0 && (
            <div className="guide" role="alert">
              <p className="guide-title">읽지 못한 PDF가 있어요</p>
              <p>
                {outline.scanned_files.map((n) => `'${n}'`).join(', ')}은(는) 스캔본이라 글자를 읽지 못해서 이 목차에 쓰지 않았어요.
                넣으려면 Acrobat 같은 프로그램에서 <strong>텍스트 인식(OCR)</strong>을 한 뒤 <strong>처음부터 다시</strong> 만들어 주세요.
              </p>
            </div>
          )}
          {outline.grounding !== 'sources' && (
            <p className="notice">참고 문서 없이 AI 지식으로 만든 목차입니다. 사실이 맞는지 특히 꼼꼼히 확인하세요.</p>
          )}
          <h3 className="outline-heading">{outline.title}</h3>
          <p className="muted">
            대상 {outline.audience || '-'} · 분량 {outline.minutes}분 · 섹션 {outline.sections.length}개
            {outline.warning_count > 0 && ` · 확인할 점 ${outline.warning_count}개`}
          </p>

          {outline.objectives.length > 0 && (
            <div className="outline-block">
              <h4 className="outline-label">학습 목표</h4>
              <ul className="outline-points">
                {outline.objectives.map((o, i) => <li key={i}>{o}</li>)}
              </ul>
            </div>
          )}

          <ol className="outline-sections">
            {outline.sections.map((sec, si) => (
              <li key={si} className="outline-block">
                <h4 className="outline-label">{si + 1}. {sec.title}</h4>
                <ul className="outline-points">
                  {sec.points.map((p, pi) => (
                    <li key={pi}>
                      {p.text}
                      {p.sources.length > 0 && <span className="source-tag">{p.sources.join(', ')}</span>}
                      {pointMarkLabel(marks[si]?.[pi]) && (
                        <span className={`mark-tag${marks[si][pi] === 'added' ? ' is-added' : ''}`}>{pointMarkLabel(marks[si][pi])}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
        </>
      )}

      {approveError && <p className="error-text" role="alert">{approveError}</p>}
      <div className="actions">
        <button type="button" onClick={onRestart}>처음부터 다시</button>
        <button type="button" disabled={!canEdit} onClick={() => setEditing(true)}>수정하기</button>
        <button type="button" className="primary" disabled={!outline || approving} onClick={onApprove}>
          {approving ? '시작하는 중…' : '이 목차로 영상 만들기'}
        </button>
      </div>
    </section>
  )
}
