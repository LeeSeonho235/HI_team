import { useEffect, useMemo, useRef, useState } from 'react'
import { applyAssist, suggestAssist, undoAssist } from '../api'
import { ASSIST_BASIC, ASSIST_CANT, ASSIST_MAX_CHARS, ASSIST_PHOTO_RIGHTS, ASSIST_UNDO_CONFIRM, ASSIST_UNDO_LABEL, assistErrorText, noticeLines, photoHint, photoNoteText, previewRows, promptState, rerenderText, showRemovePhoto, undoInfo, validProposal } from '../lib/assist'
import { assistPlaceholder, assistSupport, checkPhotoFile, exampleSentences, namedPhoto, parseSceneNumber, sceneOptionLabel, targetProblem } from '../lib/assistTarget'
import { sceneKindName } from '../lib/format'

// AI 도우미 (대본 수정 화면의 영상 위쪽): 대상 장면 고르기 → 요청 한 줄(+사진 한 장) → 전/후 글 미리보기 → [적용] / [버리기].
// 특정 장면에 붙어 있지 않다: 대상 장면은 드롭다운이고, 요청 속의 "3번 장면" 같은 말로도 바뀐다. 한 번에 한 장면씩만 다룬다.
// 미리보기는 글과 사진 썸네일뿐이다 (영상은 [적용] 뒤에 그 장면만 다시 만든다). 모델·회사 이름은 어디에도 쓰지 않는다.
// 아이콘은 범용 반짝이 모양을 직접 그린 SVG.
const SPARKLE = 'M12 2.5l2.3 6.7 6.7 2.3-6.7 2.3L12 20.5l-2.3-6.7L3 11.5l6.7-2.3z M19 3l.8 2.2L22 6l-2.2.8L19 9l-.8-2.2L16 6l2.2-.8z'
const PHOTO_ACCEPT = '.png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp'

export function SparkleIcon({ size = 18 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" focusable="false" fill="currentColor">
      <path d={SPARKLE} />
    </svg>
  )
}

// scenes: 서버 scenes 응답의 장면들. currentN: 지금 보고 있는 장면 번호 (대상 장면의 기본값).
// undoList: 서버가 알려 준 되돌릴 수 있는 장면 [{n, changed}] (도우미로 바뀐 장면). onUndone(n): 되돌리기를 시작했다 (이동·강조는 호출한 쪽이 한다)
// disabled: 다시 만드는 중이거나 아직 만들지 않은 수정이 있을 때 (why 가 이유). onApplied(n): 적용을 시작했다 (그 장면으로 이동·강조는 호출한 쪽이 한다)
export default function AssistPanel({ jobId, scenes, currentN, disabled, why, onApplied, undoList = [], onUndone = () => {} }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [override, setOverride] = useState(null) // 사용자가 고르거나 요청 글의 번호로 바뀐 대상 (null 이면 지금 보는 장면을 따라간다)
  const [file, setFile] = useState(null)
  const [fileUrl, setFileUrl] = useState('')
  const [fileError, setFileError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [loading, setLoading] = useState(false)
  const [proposal, setProposal] = useState(null)
  const [error, setError] = useState('')
  const [applying, setApplying] = useState(false)
  const [undoing, setUndoing] = useState(false)
  const [undoAsk, setUndoAsk] = useState(false) // 그 뒤에 직접 고친 장면: 되돌릴지 한 번 더 묻는 중
  const [undoError, setUndoError] = useState('')
  const alive = useRef(true)
  const lastParsed = useRef(null)
  const fileInput = useRef(null)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => { setOverride(null) }, [currentN]) // 다른 장면을 고르면 대상도 그 장면을 따라간다

  const total = scenes.length
  const targetN = override !== null && scenes.some((s) => s.n === override) ? override : currentN
  const target = scenes.find((s) => s.n === targetN) || scenes[0] || null
  const support = assistSupport(target)
  const ps = promptState(text)
  const parsed = useMemo(() => parseSceneNumber(text, total), [text, total])
  const problem = targetProblem(parsed, total) // 여러 장면·전체·범위 밖: 서버에 보내지 않는다
  const blocked = disabled || loading || applying || undoing
  const undo = undoInfo(undoList, targetN)

  useEffect(() => { setProposal(null); setError(''); setUndoAsk(false); setUndoError('') }, [targetN]) // 대상이 바뀌면 이전 미리보기는 버린다

  useEffect(() => {
    if (!file) { setFileUrl(''); return undefined }
    const url = URL.createObjectURL(file)
    setFileUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  function changeText(v) {
    setText(v)
    const p = parseSceneNumber(v, total)
    if (p.status === 'single') {
      if (p.n !== lastParsed.current) { lastParsed.current = p.n; setOverride(p.n) } // 드롭다운이 바뀌는 것이 보인다
    } else {
      lastParsed.current = null
    }
  }

  function addFiles(list) {
    const files = Array.from(list || []).filter((f) => f)
    if (files.length === 0) return
    if (files.length > 1) { setFileError(assistErrorText('assist_photo_count')); return }
    const f = namedPhoto(files[0])
    const code = checkPhotoFile(f)
    if (code) { setFileError(assistErrorText(code)); return }
    setFileError('')
    setError('')
    setProposal(null)
    setFile(f)
  }

  function clearFile() { setFile(null); setFileError(''); setProposal(null) }

  function onPaste(e) {
    const files = Array.from((e.clipboardData && e.clipboardData.files) || []).filter((f) => f.type.startsWith('image/'))
    if (files.length > 0) { e.preventDefault(); addFiles(files) }
  }

  function onDrop(e) {
    e.preventDefault()
    setDragging(false)
    if (!blocked) addFiles(e.dataTransfer && e.dataTransfer.files)
  }

  async function ask(removeImage = false) {
    if (blocked || !target) return
    if (problem) { setError(problem); return }
    if (!removeImage && !ps.ok) return
    setLoading(true)
    setError('')
    setProposal(null)
    try {
      const prompt = ps.ok ? text.trim() : '사진을 빼 주세요'
      const p = await suggestAssist(jobId, target.n, prompt, { image: removeImage ? null : file, removeImage })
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
    if (!proposal || blocked || !target) return
    setApplying(true)
    setError('')
    try {
      await applyAssist(jobId, target.n, proposal.proposal_id)
      if (!alive.current) return
      const n = target.n
      setProposal(null)
      setOpen(false)
      setText('')
      setFile(null)
      lastParsed.current = null
      onApplied(n)
    } catch (e) {
      if (alive.current) setError(assistErrorText(e.code))
    } finally {
      if (alive.current) setApplying(false)
    }
  }

  // [이전 모습으로 되돌리기]: 적용 뒤에 직접 고친 장면(changed)은 먼저 한 번 묻고, 확인하면 force 로 보낸다
  async function runUndo(force) {
    if (blocked || !target || !undo) return
    if (undo.changed && !force) { setUndoAsk(true); return }
    setUndoing(true)
    setUndoError('')
    try {
      await undoAssist(jobId, target.n, force)
      if (!alive.current) return
      const n = target.n
      setUndoAsk(false)
      setProposal(null)
      setError('')
      onUndone(n)
    } catch (e) {
      if (!alive.current) return
      if (e.code === 'assist_undo_changed' && !force) setUndoAsk(true) // 목록은 낡았고 그 사이 고쳤다: 묻는다
      else { setUndoAsk(false); setUndoError(assistErrorText(e.code)) }
    } finally {
      if (alive.current) setUndoing(false)
    }
  }

  const discard = () => { setProposal(null); setError('') }
  const rows = proposal ? previewRows(proposal.before, proposal.after, sceneKindName) : []
  const notices = proposal ? noticeLines(proposal) : []
  const examples = exampleSentences(target ? target.n : 1, Boolean(file))
  const needsPhoto = support.kind === 'photo' && !file // 사진이 있는 장면은 [사진 빼기]나 새 사진으로만 바꾼다
  const canAsk = !blocked && !problem && support.kind !== 'none' && !needsPhoto && ps.ok

  return (
    <section className="assist" aria-label="도우미">
      <button
        type="button" className="ghost assist-toggle" aria-expanded={open} aria-controls="assist-box"
        aria-label="AI 도우미에게 부탁하기" title={disabled && why ? why : 'AI 도우미에게 장면 하나를 부탁하기'}
        disabled={disabled} onClick={() => setOpen((o) => !o)}
      >
        <SparkleIcon />
        <span>도우미</span>
      </button>
      {undo && (
        <div className="assist-undo">
          {undoAsk ? (
            <>
              <p className="assist-undo-ask" role="alert">{ASSIST_UNDO_CONFIRM}</p>
              <span className="assist-actions">
                <button type="button" className="ghost" disabled={blocked} onClick={() => setUndoAsk(false)}>취소</button>
                <button type="button" className="primary" disabled={blocked} onClick={() => runUndo(true)}>{undoing ? '되돌리는 중…' : '되돌리기'}</button>
              </span>
            </>
          ) : (
            <button type="button" className="ghost assist-undo-btn" disabled={blocked} title={disabled && why ? why : undefined} onClick={() => runUndo(false)}>
              {undoing ? '되돌리는 중…' : ASSIST_UNDO_LABEL}
            </button>
          )}
          {undoError && <p className="error-text" role="alert">{undoError}</p>}
        </div>
      )}
      {open && target && (
        <div className="assist-box" id="assist-box">
          <p className="assist-note">{ASSIST_BASIC}</p>
          <details className="assist-help">
            <summary>자세히 보기</summary>
            <p className="assist-note">{ASSIST_CANT}</p>
          </details>

          <div className="assist-target">
            <label className="assist-label" htmlFor="assist-target">대상 장면</label>
            <select id="assist-target" className="assist-select" value={target.n} disabled={blocked} onChange={(e) => { setOverride(Number(e.target.value)); lastParsed.current = null }}>
              {scenes.map((s) => <option key={s.n} value={s.n}>{sceneOptionLabel(s)}</option>)}
            </select>
          </div>

          <div className="assist-examples">
            <p className="assist-examples-title">이렇게 해볼 수 있어요</p>
            <div className="assist-chips">
              {examples.map((x) => (
                <button key={x.key} type="button" className="ghost assist-chip" disabled={blocked || !x.enabled} title={x.enabled ? undefined : '먼저 사진을 올려 주세요'} onClick={() => changeText(x.text)}>
                  {x.text}
                </button>
              ))}
            </div>
          </div>

          <label className="assist-label" htmlFor="assist-prompt">{target.n}번 장면을 어떻게 바꿀까요?</label>
          <div
            className={`assist-composer${dragging ? ' is-dragging' : ''}${blocked ? ' is-disabled' : ''}`}
            onDragOver={(e) => { e.preventDefault(); if (!blocked) setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            {file && (
              <div className="assist-attached">
                <img src={fileUrl} alt="올린 사진 미리보기" className="assist-thumb" />
                <span className="assist-file-name">{file.name}</span>
                <button type="button" className="assist-remove" aria-label="사진 지우기" disabled={blocked} onClick={clearFile}>×</button>
              </div>
            )}
            <textarea
              id="assist-prompt" className="assist-input" rows={2} value={text} placeholder={assistPlaceholder(target.n)}
              disabled={blocked} onChange={(e) => changeText(e.target.value)} onPaste={onPaste}
              onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && canAsk) ask() }}
            />
            <div className="assist-composer-bar">
              <button type="button" className="assist-attach" aria-label="사진 올리기 (png, jpg, webp)" title="사진 올리기 · 끌어다 놓기 · 붙여넣기" disabled={blocked} onClick={() => fileInput.current && fileInput.current.click()}>
                <span aria-hidden="true">📎</span>
              </button>
              <input ref={fileInput} type="file" accept={PHOTO_ACCEPT} hidden onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
              <span className="assist-rights">{ASSIST_PHOTO_RIGHTS}</span>
            </div>
          </div>
          {fileError && <p className="error-text" role="alert">{fileError}</p>}
          {support.kind === 'none' && <p className="assist-note" role="status">이 장면은 도우미로 바꿀 수 없어요 (원본 슬라이드 그림이 들어간 장면)</p>}
          {needsPhoto && <p className="assist-note" role="status">{photoHint(Boolean(undo))}</p>}
          {problem && <p className="error-text" role="alert">{problem}</p>}

          <div className="assist-row">
            <span className={`assist-count${ps.over ? ' is-over' : ''}`}>{ps.len}/{ASSIST_MAX_CHARS}자</span>
            <span className="assist-actions">
              {showRemovePhoto(support, undo) && (
                <button type="button" className="ghost" disabled={blocked || Boolean(problem)} onClick={() => ask(true)}>사진 빼기</button>
              )}
              <button type="button" className="primary" disabled={!canAsk} onClick={() => ask(false)}>
                {loading ? '도우미가 생각하는 중…' : '부탁하기'}
              </button>
            </span>
          </div>
          {error && <p className="error-text" role="alert">{error}</p>}

          {proposal && (
            <div className="assist-preview" aria-label="도우미 제안 미리보기">
              <p className="assist-target-line"><strong>{target.n}번 장면 &apos;{target.title}&apos;을 바꿔요</strong></p>
              {proposal.image && (proposal.image.thumb || proposal.image.before_thumb) && (
                <div className="assist-photos" aria-label="사진 비교">
                  <figure>
                    <figcaption>지금</figcaption>
                    {proposal.image.before_thumb ? <img src={proposal.image.before_thumb} alt="지금 장면의 사진" className="assist-thumb" /> : <span className="muted">사진 없음</span>}
                  </figure>
                  <figure>
                    <figcaption>도우미 제안</figcaption>
                    {proposal.image.thumb ? <img src={proposal.image.thumb} alt="새로 넣을 사진" className="assist-thumb" /> : <span className="muted">사진 빼기</span>}
                  </figure>
                </div>
              )}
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
              {photoNoteText(proposal) && <p className="assist-photo-note" role="note">{photoNoteText(proposal)}</p>}
              <p className="assist-rerender" role="status">{rerenderText(proposal.rerender)}</p>
              <div className="assist-row">
                <button type="button" className="ghost" disabled={blocked} onClick={discard}>버리기</button>
                <button type="button" className="primary" disabled={blocked} onClick={apply}>{applying ? '적용하는 중…' : '적용'}</button>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
