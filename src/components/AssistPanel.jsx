import { useEffect, useRef, useState } from 'react'
import { applyAssist, suggestAssist } from '../api'
import { ASSIST_MAX_CHARS, ASSIST_NOTICE, ASSIST_PLACEHOLDER, assistErrorText, noticeLines, previewRows, promptState, rerenderText, validProposal } from '../lib/assist'
import { sceneKindName } from '../lib/format'

// AI 도우미 (대본 수정 화면의 장면 제목 옆 ✦): 요청 한 줄 → 전/후 글 미리보기 → [적용] / [버리기].
// 미리보기는 글뿐이다 (영상은 [적용] 뒤에 그 장면만 다시 만든다). 모델·회사 이름은 어디에도 쓰지 않는다.
// 아이콘은 범용 반짝이 모양을 직접 그린 SVG.
const SPARKLE = 'M12 2.5l2.3 6.7 6.7 2.3-6.7 2.3L12 20.5l-2.3-6.7L3 11.5l6.7-2.3z M19 3l.8 2.2L22 6l-2.2.8L19 9l-.8-2.2L16 6l2.2-.8z'

export function SparkleIcon({ size = 18 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" focusable="false" fill="currentColor">
      <path d={SPARKLE} />
    </svg>
  )
}

// scene: 지금 장면(서버 scenes 응답의 한 장면). disabled: 다시 만드는 중이거나 아직 만들지 않은 수정이 있을 때 (why 가 이유)
export default function AssistPanel({ jobId, scene, disabled, why, onApplied }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(false)
  const [proposal, setProposal] = useState(null)
  const [error, setError] = useState('')
  const [applying, setApplying] = useState(false)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const ps = promptState(text)
  const blocked = disabled || loading || applying

  async function ask() {
    if (!ps.ok || blocked) return
    setLoading(true)
    setError('')
    setProposal(null)
    try {
      const p = await suggestAssist(jobId, scene.n, text.trim())
      if (!alive.current) return
      if (validProposal(p)) setProposal(p)
      else setError(assistErrorText('assist_unavailable'))
    } catch (e) {
      if (alive.current) setError(assistErrorText(e.code))
    } finally {
      if (alive.current) setLoading(false)
    }
  }

  async function apply() {
    if (!proposal || blocked) return
    setApplying(true)
    setError('')
    try {
      await applyAssist(jobId, scene.n, proposal.proposal_id)
      if (!alive.current) return
      setProposal(null)
      setOpen(false)
      setText('')
      onApplied(scene.n)
    } catch (e) {
      if (alive.current) setError(assistErrorText(e.code))
    } finally {
      if (alive.current) setApplying(false)
    }
  }

  const discard = () => { setProposal(null); setError('') }
  const rows = proposal ? previewRows(proposal.before, proposal.after, sceneKindName) : []
  const notices = proposal ? noticeLines(proposal) : []

  return (
    <div className="assist">
      <button
        type="button" className="ghost assist-toggle" aria-expanded={open} aria-controls="assist-box"
        aria-label="AI 도우미에게 부탁하기" title={disabled && why ? why : 'AI 도우미에게 이 장면을 부탁하기'}
        disabled={disabled} onClick={() => setOpen((o) => !o)}
      >
        <SparkleIcon />
        <span>도우미</span>
      </button>
      {open && (
        <div className="assist-box" id="assist-box">
          <p className="assist-note">{ASSIST_NOTICE}</p>
          <label className="assist-label" htmlFor="assist-prompt">이 장면을 어떻게 바꿀까요?</label>
          <textarea
            id="assist-prompt" className="assist-input" rows={2} value={text} placeholder={ASSIST_PLACEHOLDER}
            disabled={blocked} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) ask() }}
          />
          <div className="assist-row">
            <span className={`assist-count${ps.over ? ' is-over' : ''}`}>{ps.len}/{ASSIST_MAX_CHARS}자</span>
            <button type="button" className="primary" disabled={!ps.ok || blocked} onClick={ask}>
              {loading ? '도우미가 생각하는 중…' : '부탁하기'}
            </button>
          </div>
          {error && <p className="error-text" role="alert">{error}</p>}
          {proposal && (
            <div className="assist-preview" aria-label="도우미 제안 미리보기">
              <div className="assist-cols" role="table">
                <div className="assist-head" role="row"><span role="columnheader" /><span role="columnheader">지금</span><span role="columnheader">도우미 제안</span></div>
                {rows.map((r) => (
                  <div key={r.key} className={`assist-line${r.changed ? ' is-changed' : ''}`} role="row">
                    <span className="assist-key" role="rowheader">{r.label}</span>
                    <span className="assist-before" role="cell">{r.before || '-'}</span>
                    <span className="assist-after" role="cell">{r.after || '-'}</span>
                  </div>
                ))}
              </div>
              {notices.length > 0 && (
                <ul className="assist-notices">
                  {notices.map((n, i) => <li key={i} className={`is-${n.level}`}>{n.text}</li>)}
                </ul>
              )}
              <p className="assist-rerender" role="status">{rerenderText(proposal.rerender)}</p>
              <div className="assist-row">
                <button type="button" className="ghost" disabled={blocked} onClick={discard}>버리기</button>
                <button type="button" className="primary" disabled={blocked} onClick={apply}>{applying ? '적용하는 중…' : '적용'}</button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
