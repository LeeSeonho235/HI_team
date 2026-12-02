import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { applyAssist, suggestAssist, syncAssistScript, undoAssist } from '../api'
import { ASSIST_BASIC, ASSIST_CANT, ASSIST_MAX_CHARS, ASSIST_UNDO_CONFIRM, ASSIST_UNDO_LABEL, ASSIST_MARKS_CHANGED, ASSIST_SYNC_LABEL, draftMarks, sameProposal, sameText, applyEdit, syncEdit, syncErrorText, syncKey, assistErrorText, cellMark, marksKept, changedRows, sentenceDiff, tableOf, noticeLines, photoHint, photoNoteText, previewRows, promptState, rerenderText, showRemovePhoto, undoInfo, validProposal } from '../lib/assist'
import { assistPlaceholder, assistSupport, checkPhotoFile, exampleSentences, sceneCanBeTable, sceneHasNumber, namedPhoto, movedNoteApplies, movedNoteText, parseSceneNumber, sceneMoveTarget, targetLine, targetProblem } from '../lib/assistTarget'
import { ASSIST_BASE_LABEL, ASSIST_DRAFT_STALE, assistBase, proposalFresh, undoBlockedWhy } from '../lib/assistDraft'
import { sceneKindName } from '../lib/format'
import { markersToCircled, removeCueTitle } from '../lib/sceneScript'
import { useConfirm } from './ConfirmDialog'

// AI 도우미 (대본 수정 화면의 장면 목록 위): "[장면 n ▾] 어떻게 바꿀까요?" + 요청 한 줄(+사진 한 장) → 전/후 글 미리보기 → [적용] / [버리기]. 예시·안내는 상자 맨 아래.
// 특정 장면에 붙어 있지 않다: 대상 장면은 질문 속 장면 번호 메뉴(ScenePicker)이고, 요청 속의 "3번 장면" 같은 말로도 바뀐다. 한 번에 한 장면씩만 다룬다.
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

// [자세히 보기] 안 한 줄: "바꿀 수 있는 것: …"의 앞부분(콜론까지)만 굵게. 뒷부분은 따로 칸이라
// 줄이 바뀌어도(\n 또는 폭이 모자랄 때) 첫 항목과 같은 세로선에서 이어진다
function HelpLine({ text }) {
  const at = text.indexOf(': ')
  if (at < 0) return <p className="assist-note">{text}</p>
  return (
    <p className="assist-note assist-help-line">
      <strong>{text.slice(0, at + 1)}</strong>
      <span>{text.slice(at + 2)}</span>
    </p>
  )
}

// 상자 맨 위 "[장면 1 ▾] 어떻게 바꿀까요?"의 장면 고르기: 누르면(또는 ↓ 키) 장면 목록이 열린다 (마우스를 올리기만 해서는 안 열린다).
// 바깥을 누르거나 Esc·Tab, 다시 누르면 닫힌다. 메뉴 모양은 갤러리·분량 메뉴(.gallery-menu)와 같다
function ScenePicker({ scenes, value, disabled, onPick }) {
  const [open, setOpen] = useState(false)
  const wrapRef = useRef(null)
  const buttonRef = useRef(null)
  const listRef = useRef(null)
  const focusList = useRef(false) // 열면 고른 장면에 초점 (키보드로 바로 위아래 이동)
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])
  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    if (focusList.current) {
      const items = listRef.current ? [...listRef.current.querySelectorAll('[role="option"]')] : []
      const at = Math.max(0, scenes.findIndex((x) => x.n === value))
      if (items[at]) items[at].focus()
    }
    focusList.current = false
    return () => document.removeEventListener('pointerdown', onDown)
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { setOpen(false); if (buttonRef.current) buttonRef.current.focus() }
  const pick = (n) => { onPick(n); close() }
  const onKey = (e) => {
    if (e.key === 'Escape') { e.preventDefault(); close(); return }
    if (e.key === 'Tab') { setOpen(false); return }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Home' && e.key !== 'End') return
    e.preventDefault()
    const items = [...listRef.current.querySelectorAll('[role="option"]')]
    const now = items.indexOf(document.activeElement)
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1
      : Math.min(items.length - 1, Math.max(0, now + (e.key === 'ArrowDown' ? 1 : -1)))
    if (items[next]) items[next].focus()
  }
  return (
    <span className="assist-pick" ref={wrapRef} onKeyDown={open ? onKey : undefined}>
      <button
        ref={buttonRef} type="button" className="assist-pick-button" aria-haspopup="listbox" aria-expanded={open}
        aria-label={`대상 장면 ${value} (바꾸려면 누르세요)`} disabled={disabled}
        onClick={() => { focusList.current = !open; setOpen((o) => !o) }}
        onKeyDown={(e) => { if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); focusList.current = true; setOpen(true) } }}
      >
        장면 {value}
        <svg viewBox="0 0 10 6" width="10" height="6" aria-hidden="true" focusable="false">
          <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      <span ref={listRef} className={open ? 'gallery-menu assist-pick-menu is-open' : 'gallery-menu assist-pick-menu'} role="listbox" aria-label="대상 장면">
        {scenes.map((x) => (
          <button key={x.n} type="button" role="option" aria-selected={x.n === value} aria-checked={x.n === value} className="gallery-menu-item"
            tabIndex={open ? 0 : -1} title={`장면 ${x.n} · ${x.title}`} onClick={() => pick(x.n)}>
            <span className="assist-pick-label">장면 {x.n} · {x.title}</span>
            {x.n === value && (
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M5 12.5l4.5 4.5L19 7.5" />
              </svg>
            )}
          </button>
        ))}
      </span>
    </span>
  )
}

// scenes: 서버 scenes 응답의 장면들. currentN: 지금 보고 있는 장면 번호 (대상 장면의 기본값).
// undoList: 서버가 알려 준 되돌릴 수 있는 장면 [{n, changed}] (도우미로 바뀐 장면). onUndone(n): 되돌리기를 시작했다 (이동·강조는 호출한 쪽이 한다)
// disabled: 다시 만드는 중일 때 (why 가 이유). onApplied(n, {photo}): 적용을 시작했다 (그 장면으로 이동·강조는 호출한 쪽이 한다. photo: 사진을 넣는 제안)
// drafts: {장면 번호: 고친 대본} (아직 만들지 않은 수정, 지금 입력 중인 글 포함). 대상 장면에 있으면 [부탁하기]가 그 글을 바탕으로 보내고, [되돌리기]는 막는다.
// onPrepare(): 입력 중인 줄을 마치고 고친 대본 묶음을 돌려준다 (줄을 마칠 수 없으면 null: 보내지 않는다). lib/assistDraft.js
// onUndoDraft(n, draft): 되돌리기 응답의 draft (고친 대본을 바탕으로 적용했던 장면이면 그 글, 아니면 null). onUndone 바로 앞에 부른다
// onPickScene(n): 장면을 옮겨 달라는 요청 — 창 맨 위 [장면 n ▾]에서 골랐거나, 요청 글에서 다른 장면 번호를 읽었다 (영상·장면 목록을 그 장면으로 옮기는 건 호출한 쪽이 한다).
//   옮기지 못했으면 false 를 돌려준다 (그러면 도우미 대상도 바꾸지 않는다)
// 대본을 문장마다 이어 보이고, 바뀐 문장은 진하게 (비어 있으면 -)
// 입력 칸 높이를 글에 맞춘다 (처음 그릴 때와 글을 고칠 때 잰다)
const fitHeight = (el) => {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight + 2}px` // 위아래 테두리 1px 씩
}

// 표 화면 미리보기: 열 이름 줄 + 행마다 (행 이름, 칸들). edit 이면 칸이 입력 칸 (행·열 개수는 그대로). 표시 칸 표(cells, ✓ 같은 표시)는 칸만 글로 보인다
function TableBox({ table, draft, edit = false, disabled = false, onChange = () => {} }) {
  if (!table) return '-'
  const columns = (draft && draft.columns) || table.columns
  const names = (draft && draft.bullets) || table.rows.map((r) => r.name)
  const texts = (draft && draft.texts) || table.rows.map((r) => r.cells)
  // 입력 칸은 글이 길면 잘리지 않고 줄을 바꿔 높이가 늘어난다 (CSS field-sizing). 칸 글은 한 줄이라 Enter·줄바꿈은 넣지 않는다
  const field = (value, label, set) => (edit
    ? <textarea className="assist-table-input" rows={1} value={value} aria-label={label} disabled={disabled} ref={fitHeight}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) e.preventDefault() }}
        onChange={(e) => { fitHeight(e.target); set(e.target.value.replace(/[\r\n]+/g, ' ')) }} />
    : value)
  const setAt = (list, i, v) => list.map((x, k) => (k === i ? v : x))
  // 표시 칸 표(✓ / ✗ / -)는 칸이 한 글자라 행 이름 칸을 넓게 잡는다 (11/27)
  return (
    <table className={`assist-table${edit ? ' is-edit' : ''}${table.editable ? '' : ' is-marks'}`}>
      <thead>
        <tr>
          <th aria-label="행 이름" />
          {columns.map((c, j) => <th key={j}>{field(c, `열 ${j + 1} 이름`, (v) => onChange({ columns: setAt(columns, j, v) }))}</th>)}
        </tr>
      </thead>
      <tbody>
        {names.map((name, i) => (
          <tr key={i}>
            <th>{field(name, `행 ${i + 1} 이름`, (v) => onChange({ bullets: setAt(names, i, v) }))}</th>
            {(texts[i] || []).map((cell, j) => (
              <td key={j}>{table.editable
                ? field(cell, `행 ${i + 1} 열 ${j + 1}`, (v) => onChange({ texts: texts.map((row, k) => (k === i ? setAt(row, j, v) : row)) }))
                : cellMark(cell)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Sentences({ parts }) {
  if (!parts.length) return '-'
  return parts.map((p, k) => (
    <span key={k}>{k > 0 && ' '}{p.changed ? <strong className="assist-changed">{p.text}</strong> : p.text}</span>
  ))
}

export default function AssistPanel({
  jobId, scenes, currentN, disabled, why, onApplied, undoList = [], onUndone = () => {}, onPickScene = () => {},
  drafts = {}, onPrepare = () => drafts, onUndoDraft = () => {},
  noCueFor = () => undefined, // (장면 번호, 고친 대본) → 그 고친 대본에서 일부러 뺀 강조 (대본 수정 화면이 안다)
}) {
  const [askConfirm, confirmDialog] = useConfirm() // 미리보기에서 강조를 뺐을 때 "③ 강조를 뺄까요?"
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
  const [same, setSame] = useState('') // 방금 받은 제안이 지금 장면과 똑같았을 때 보일 안내 (요청이 표면 ASSIST_SAME_TABLE, 아니면 ASSIST_SAME)
  const [applying, setApplying] = useState(false)
  const [undoing, setUndoing] = useState(false)
  const [undoAsk, setUndoAsk] = useState(false) // 그 뒤에 직접 고친 장면: 되돌릴지 한 번 더 묻는 중
  const [undoError, setUndoError] = useState('')
  const alive = useRef(true)
  const [moved, setMoved] = useState(null) // 글에서 읽은 번호로 방금 옮긴 장면 번호: 그 장면에 있는 동안만 "한 번 더 눌러 주세요" 안내
  const fileInput = useRef(null)
  const inputRef = useRef(null) // 입력란: 글이 늘면 높이도 늘어난다 (손으로 크기 조절은 막음)
  const toggleRef = useRef(null) // [✕]로 닫으면 초점을 [✦ 도우미]로 돌려준다
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => { setOverride(null) }, [currentN]) // 다른 장면을 고르면 대상도 그 장면을 따라간다

  const total = scenes.length
  const targetN = override !== null && scenes.some((s) => s.n === override) ? override : currentN
  const target = scenes.find((s) => s.n === targetN) || scenes[0] || null
  const support = assistSupport(target)
  const ps = promptState(text)
  const parsed = useMemo(() => parseSceneNumber(text, total), [text, total])
  const problem = targetProblem(parsed, total) // 여러 장면·전체·범위 밖: 서버에 보내지 않는다
  const [syncing, setSyncing] = useState(false) // [대본도 맞추기] 기다리는 중
  const [synced, setSynced] = useState('') // 마지막으로 대본을 맞춘 표 (syncKey)
  const blocked = disabled || loading || applying || undoing || syncing
  const undo = undoInfo(undoList, targetN)
  const undoWhy = undoBlockedWhy(drafts, targetN) // 그 장면에 고친 대본이 있으면 되돌리기를 막는다 (되돌린 장면이 고친 대본에 가려진다)

  useEffect(() => { setProposal(null); setError(''); setSame(''); setUndoAsk(false); setUndoError(''); setMoved((m) => (m === targetN ? m : null)) }, [targetN])
  // 미리보기에서 고친 칸 (도우미 제안의 대본·표). 새 제안을 받거나 버리면 비운다
  const [draft, setDraft] = useState({}) // { script?(①② 보이는 글), title?, bullets?, columns?, texts? }
  const [scriptEditing, setScriptEditing] = useState(false)
  const [lineEditing, setLineEditing] = useState(null) // 표가 아닌 화면에서 지금 고치는 줄: 'title' | 'bullets' | null (대본처럼 눌러서 연다, 11/29)
  useEffect(() => { setDraft({}); setScriptEditing(false); setLineEditing(null); setSynced('') }, [proposal && proposal.proposal_id]) // eslint-disable-line react-hooks/exhaustive-deps
  // 대본 입력 칸 높이를 글 높이에 맞춘다 (줄어들지 않고, 길면 늘어나 안쪽 스크롤 없음). 열릴 때·글이 바뀔 때·화면 폭이 바뀔 때 잰다
  const scriptRef = useRef(null)
  const scriptValue = typeof draft.script === 'string' ? draft.script : null
  useLayoutEffect(() => {
    if (!scriptEditing) return undefined
    const fit = () => fitHeight(scriptRef.current)
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [scriptEditing, scriptValue])
  // 제안을 받은 뒤 그 장면을 더 고치면 (또는 고친 대본을 되돌리면) 제안은 무효: 다시 부탁해야 한다
  const stale = Boolean(proposal) && !proposalFresh(proposal, drafts, targetN)
  useEffect(() => { if (stale) { setProposal(null); setError(ASSIST_DRAFT_STALE) } }, [stale])
  // 입력란 높이를 글에 맞춘다: 한 번 줄였다가 내용 높이(scrollHeight)로. 너무 길면 CSS max-height 에서 멈추고 칸 안에서 스크롤
  useLayoutEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [text, open]) // 대상이 바뀌면 이전 미리보기는 버린다

  useEffect(() => {
    if (!file) { setFileUrl(''); return undefined }
    const url = URL.createObjectURL(file)
    setFileUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  function changeText(v) {
    setText(v)
    setMoved(null)
    // 미리보기를 보는 중에만 예전처럼 글을 쓰는 대로 대상 번호를 따라간다. 아니면 [부탁하기]를 눌렀을 때 장면을 옮긴다 (ask)
    const p = parseSceneNumber(v, total)
    if (proposal && p.status === 'single') setOverride(p.n)
  }

  // 요청한 장면으로 영상·장면 목록·드롭다운을 옮긴다. 옮기지 못했으면 (대본 확인 중, 만드는 중) 대상은 그대로
  function moveTo(n) {
    if (onPickScene(n) === false) return false
    setOverride(n)
    setMoved(n)
    return true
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
    const moveN = sceneMoveTarget(parsed, currentN, Boolean(proposal))
    if (moveN !== null) { moveTo(moveN); return } // 다른 장면을 말했다: 서버로 보내지 않고 옮기기만 한다
    const latest = onPrepare() // 입력 중인 줄을 마친 고친 대본 (마칠 수 없으면 보내지 않는다: 그 줄에 오류가 보인다)
    if (!latest) return
    const base = assistBase(latest, target.n)
    setLoading(true)
    setError('')
    setSame('')
    setProposal(null)
    try {
      const prompt = ps.ok ? text.trim() : '사진을 빼 주세요'
      const p = await suggestAssist(jobId, target.n, prompt, { image: removeImage ? null : file, removeImage, baseScript: base,
        baseNoCue: typeof base === 'string' ? noCueFor(target.n, base) : undefined })
      if (!alive.current) return
      if (validProposal(p) && sameProposal(p)) setSame(sameText(prompt)) // 지금과 똑같은 제안: 미리보기·[적용] 없이 안내 한 줄만
      else if (validProposal(p)) setProposal({ ...p, base }) // base: 이 제안의 바탕 글 (그 뒤에 더 고쳤는지 본다)
      else setError(assistErrorText('assist_unavailable'))
    } catch (e) {
      if (alive.current) setError(assistErrorText(e.code))
    } finally {
      if (alive.current) setLoading(false)
    }
  }

  async function apply() {
    if (!proposal || blocked || !target) return
    const latest = onPrepare()
    if (!latest) return
    if (!proposalFresh(proposal, latest, target.n)) { setProposal(null); setError(ASSIST_DRAFT_STALE); return }
    // 강조 표시: 순서만 바뀌면 그대로, 뺐으면 확인창 ([되돌리기]면 적용하지 않는다), 뺄 수 없는 화면·새 번호는 오류
    const marks = typeof draft.script === 'string' ? draftMarks(proposal.after, draft.script) : {}
    if (marks.error) { setError(marks.error); return }
    if (marks.removed && !(await askConfirm({
      title: removeCueTitle(marks.removed), text: '그 항목은 말할 때 강조되지 않아요. 적용하면 다시 만들어도 강조 없이 나와요.',
      confirmLabel: '강조 빼고 적용', cancelLabel: '되돌리기',
    }))) return
    if (!alive.current) return
    setApplying(true)
    setError('')
    try {
      await applyAssist(jobId, target.n, proposal.proposal_id, applyEdit(proposal.after, draft, marks.removed || [])) // 미리보기에서 고친 칸만 함께
      if (!alive.current) return
      const n = target.n
      const photo = Boolean(proposal.image && proposal.image.thumb) // 사진을 넣은 제안 (빼는 제안은 thumb 가 없다)
      setProposal(null)
      setOpen(false)
      setText('')
      setFile(null)
      setMoved(null)
      onApplied(n, { photo })
    } catch (e) {
      if (alive.current) setError(assistErrorText(e.code))
    } finally {
      if (alive.current) setApplying(false)
    }
  }

  // [이전 모습으로 되돌리기]: 적용 뒤에 직접 고친 장면(changed)은 먼저 한 번 묻고, 확인하면 force 로 보낸다
  async function runUndo(force) {
    if (blocked || !target || !undo || undoWhy) return
    if (undo.changed && !force) { setUndoAsk(true); return }
    setUndoing(true)
    setUndoError('')
    try {
      const res = await undoAssist(jobId, target.n, force)
      if (!alive.current) return
      const n = target.n
      setUndoAsk(false)
      setProposal(null)
      setError('')
      onUndoDraft(n, res && typeof res.draft === 'string' ? res.draft : null) // 고친 대본을 바탕으로 적용했던 장면: 되돌린 뒤 그 글을 다시 살린다
      onUndone(n)
    } catch (e) {
      if (!alive.current) return
      if (e.code === 'assist_undo_changed' && !force) setUndoAsk(true) // 목록은 낡았고 그 사이 고쳤다: 묻는다
      else { setUndoAsk(false); setUndoError(assistErrorText(e.code)) }
    } finally {
      if (alive.current) setUndoing(false)
    }
  }

  // [대본도 맞추기]: 고친 표를 보내 대본만 다시 받아 도우미 제안 대본 칸에 넣는다 (적용 전이라 영상은 그대로. 마음에 안 들면 대본을 눌러 고친다)
  async function syncScript() {
    const edit = syncEdit(proposal && proposal.after, draft)
    if (!edit || blocked || !target) return
    if (typeof draft.script === 'string' && !marksKept(proposal.after.script, draft.script)) { setError(ASSIST_MARKS_CHANGED); return }
    const pid = proposal.proposal_id
    setSyncing(true)
    setError('')
    try {
      const res = await syncAssistScript(jobId, target.n, pid, edit)
      if (!alive.current) return
      if (res && typeof res.script === 'string') {
        setDraft((d) => ({ ...d, script: markersToCircled(res.script) }))
        setSynced(syncKey(edit))
        setScriptEditing(false)
      } else setError(syncErrorText('assist_unavailable'))
    } catch (e) {
      if (alive.current) setError(syncErrorText(e.code))
    } finally {
      if (alive.current) setSyncing(false)
    }
  }

  const discard = () => { setProposal(null); setError('') }
  const beforeHead = proposal && typeof proposal.base === 'string' ? ASSIST_BASE_LABEL : '지금' // 고친 대본을 바탕으로 한 제안이면 "지금 (고친 대본 포함)"
  // 바뀐 줄만. 단 고칠 수 있는 줄(대본, 표 화면이면 표)은 바뀌지 않았어도 보인다
  const allRows = proposal ? previewRows(proposal.before, proposal.after, sceneKindName) : []
  const afterTable = proposal ? tableOf(proposal.after) : null
  // 표 화면으로 새로 바꾸는 제안 (11/27): 화면 종류 줄과 표 줄의 '지금'(예전 화면 글)은 빼고 도우미 제안 표만 보인다
  const madeTable = Boolean(afterTable) && !(proposal && tableOf(proposal.before))
  const shownKeys = new Set([...changedRows(allRows).map((r) => r.key), 'script', ...(afterTable ? ['bullets'] : [])])
  if (madeTable) shownKeys.delete('template')
  const rows = allRows.filter((r) => shownKeys.has(r.key))
  const notices = proposal ? noticeLines(proposal) : []
  const examples = exampleSentences(target ? target.n : 1, Boolean(file), sceneHasNumber(target), sceneCanBeTable(target, scenes))
  const needsPhoto = support.kind === 'photo' && !file // 사진이 있는 장면은 [사진 빼기]나 새 사진으로만 바꾼다
  const canAsk = !blocked && !problem && support.kind !== 'none' && !needsPhoto && ps.ok

  return (
    <section className="assist" aria-label="도우미">
      {confirmDialog}
      <button
        ref={toggleRef} type="button" className="ghost assist-toggle" aria-expanded={open} aria-controls="assist-box"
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
                <button type="button" className="primary" disabled={blocked || Boolean(undoWhy)} onClick={() => runUndo(true)}>{undoing ? '되돌리는 중…' : '되돌리기'}</button>
              </span>
            </>
          ) : (
            <button type="button" className="ghost assist-undo-btn" disabled={blocked || Boolean(undoWhy)} title={undoWhy || (disabled && why ? why : undefined)} onClick={() => runUndo(false)}>
              {undoing ? '되돌리는 중…' : ASSIST_UNDO_LABEL}
            </button>
          )}
          {undoWhy && !undoing && <p className="assist-note" role="status">{undoWhy}</p>}
          {undoError && <p className="error-text" role="alert">{undoError}</p>}
        </div>
      )}
      {open && target && (
        <div className="assist-box" id="assist-box">
          {/* 오른쪽 위 [✕]: 도우미 창 닫기 (적던 글·사진·미리보기는 그대로 두어 다시 열면 이어서) */}
          <button type="button" className="assist-close" aria-label="도우미 창 닫기" title="닫기"
            onClick={() => { setOpen(false); if (toggleRef.current) toggleRef.current.focus() }}>
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
              fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
          {/* 입력란을 맨 위에: "[장면 1 ▾] 어떻게 바꿀까요?" — 장면 번호를 누르면 장면 목록이 열려 거기서 바꾼다 */}
          <div className="assist-ask">
            <ScenePicker scenes={scenes} value={target.n} disabled={blocked} onPick={(n) => { if (onPickScene(n) !== false) { setOverride(n); setMoved(null) } }} />
            <label className="assist-label" htmlFor="assist-prompt">어떻게 바꿀까요?</label>
            {/* 같은 줄 오른쪽 끝 ([✕] 바로 왼쪽): [사진 빼기] [부탁하기] */}
            <span className="assist-actions">
              {showRemovePhoto(support, undo) && (
                <button type="button" className="ghost" disabled={blocked || Boolean(problem)} onClick={() => ask(true)}>사진 빼기</button>
              )}
              <button type="button" className="primary" disabled={!canAsk} onClick={() => ask(false)}>
                {loading ? '도우미가 생각하는 중…' : '부탁하기'}
              </button>
            </span>
          </div>
          {/* 글 쓰는 칸 (사진을 끌어다 놓거나 붙여넣어도 아래 사진 칸에 들어간다) */}
          <div
            className={`assist-composer${blocked ? ' is-disabled' : ''}`}
            onDragOver={(e) => { e.preventDefault(); if (!blocked) setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <textarea
              // writingsuggestions="false": Edge 의 "재작성을 도와 달라고 Edge에게 부탁하기"(Copilot 다시 쓰기) 같은 브라우저 글쓰기 도우미를 이 칸에서는 띄우지 않는다
              ref={inputRef} id="assist-prompt" className="assist-input" rows={2} writingsuggestions="false" value={text} placeholder={assistPlaceholder()}
              disabled={blocked} onChange={(e) => changeText(e.target.value)} onPaste={onPaste}
              onKeyDown={(e) => {
                // Enter = [부탁하기], Shift+Enter = 줄바꿈 (11/27). 한글 조합 중의 Enter 는 건드리지 않는다 (마지막 글자가 빠지거나 두 번 간다).
                // 보낼 수 없을 때(빈 글·글자 수 초과·다시 만드는 중)도 줄바꿈은 넣지 않는다
                if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing || e.keyCode === 229) return
                e.preventDefault()
                if (canAsk) ask()
              }}
            />
          </div>
          {/* 입력칸 바로 아래 한 줄: 왼쪽 이미지 칸(점선, 누르거나 끌어다 놓기·붙여넣기), 오른쪽 글자 수. [부탁하기]는 맨 위 질문 줄 오른쪽 */}
          <div className="assist-row is-count">
            <div
              className={`assist-photo${dragging ? ' is-dragging' : ''}${blocked ? ' is-disabled' : ''}`}
              onDragOver={(e) => { e.preventDefault(); if (!blocked) setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              {file ? (
                <div className="assist-attached">
                  <img src={fileUrl} alt="올린 이미지 미리보기" className="assist-thumb" />
                  <span className="assist-file-name">{file.name}</span>
                  <button type="button" className="assist-remove" aria-label="이미지 지우기" disabled={blocked} onClick={clearFile}>×</button>
                </div>
              ) : (
                <button type="button" className="assist-attach" aria-label="이미지 넣기 (png, jpg, webp)" title="이미지 넣기 · 끌어다 놓기 · 붙여넣기" disabled={blocked} onClick={() => fileInput.current && fileInput.current.click()}>
                  {/* 클립 아이콘: 다른 아이콘들(다운로드·연필)처럼 선으로 그린 SVG (이모지 대신) */}
                  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
                  </svg>
                  <span>이미지 넣기</span>
                </button>
              )}
              <input ref={fileInput} type="file" accept={PHOTO_ACCEPT} hidden onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
            </div>
            <span className={`assist-count${ps.over ? ' is-over' : ''}`}>{ps.len}/{ASSIST_MAX_CHARS}자</span>
          </div>
          {fileError && <p className="error-text" role="alert">{fileError}</p>}
          {support.kind === 'none' && <p className="assist-note" role="status">이 장면은 도우미로 바꿀 수 없어요 (원본 슬라이드 그림이 들어간 장면)</p>}
          {needsPhoto && <p className="assist-note" role="status">{photoHint(Boolean(undo))}</p>}
          {problem && <p className="error-text" role="alert">{problem}</p>}
          {!problem && moved === target.n && movedNoteApplies(support, Boolean(file)) && <p className="assist-note" role="status">{movedNoteText(target.n)}</p>}

          {error && <p className="error-text" role="alert">{error}</p>}
          {same && !error && <p className="assist-same" role="status">{same}</p>}

          {proposal && (
            <div className="assist-preview" aria-label="도우미 제안 미리보기">
              <p className="assist-target-line"><strong>{targetLine(target)}</strong></p>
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
                {/* 지금 / 도우미 제안은 각각 하얀 상자. 머리글은 첫 줄 상자 맨 위에 보이고, 표 머리글 줄은 화면 읽기 프로그램용으로만 둔다 (11/27) */}
                <div className="assist-head" role="row"><span role="columnheader" /><span role="columnheader">{beforeHead}</span><span role="columnheader">도우미 제안</span></div>
                {rows.map((r, i) => {
                  // 머리글(지금 / 도우미 제안)은 첫 줄에, 그리고 위아래로 쌓인 표 줄 바로 다음 줄에도 (나란한 두 칸이 다시 시작된다)
                  const afterStacked = i > 0 && rows[i - 1].key === 'bullets' && Boolean(afterTable)
                  const head = (text) => (i === 0 || afterStacked) && <span className="assist-col-head" aria-hidden="true">{text}</span>
                  if (r.key === 'bullets' && afterTable) { // 표 화면: 행 이름·열 이름·글 칸을 칸에서 바로 고친다
                    // 표는 지금 / 도우미 제안을 위아래로 쌓아 줄 전체 너비를 쓴다. 그래서 머리글도 첫 줄이 아니어도 늘 보인다
                    const head = (text) => <span className="assist-col-head" aria-hidden="true">{text}</span>
                    const beforeTable = tableOf(proposal.before)
                    return (
                      <div key={r.key} className="assist-line is-table" role="row">
                        <span className="assist-key" role="rowheader">표</span>
                        {!madeTable && <span className="assist-before" role="cell">{head(beforeHead)}{beforeTable ? <TableBox table={beforeTable} /> : r.beforeText || '-'}</span>}
                        <span className="assist-after" role="cell">{head('도우미 제안')}
                          <TableBox table={afterTable} draft={draft} edit disabled={blocked} onChange={(part) => setDraft((d) => ({ ...d, ...part }))} />
                          {(() => { // 표 칸을 고쳤고 아직 그 표에 대본을 맞추지 않았을 때만
                            const edit = syncEdit(proposal.after, draft)
                            return edit && syncKey(edit) !== synced && (
                              <button type="button" className="chip assist-sync" disabled={blocked} onClick={syncScript}>{syncing ? '대본 맞추는 중…' : ASSIST_SYNC_LABEL}</button>
                            )
                          })()}
                        </span>
                      </div>
                    )
                  }
                  if (r.key === 'script') { // 대본: 바뀐 문장만 진하게, 도우미 제안 쪽은 누르면 고칠 수 있다
                    const afterNow = typeof draft.script === 'string' ? draft.script : r.afterText
                    const diff = sentenceDiff(r.beforeText, afterNow)
                    return (
                      <div key={r.key} className={`assist-line${r.changed || draft.script !== undefined ? ' is-changed' : ''}`} role="row">
                        <span className="assist-key" role="rowheader">{r.label}</span>
                        <span className="assist-before" role="cell">{head(beforeHead)}<Sentences parts={diff.before} /></span>
                        <span className="assist-after" role="cell">{head('도우미 제안')}
                          {scriptEditing
                            ? <textarea ref={scriptRef} className="assist-edit-script" value={afterNow} disabled={blocked} aria-label="도우미 제안 대본 고치기" autoFocus
                              onChange={(e) => setDraft((d) => ({ ...d, script: e.target.value }))} onBlur={() => setScriptEditing(false)} />
                            : <button type="button" className="assist-edit-open" title="눌러서 대본 고치기" disabled={blocked} onClick={() => setScriptEditing(true)}><Sentences parts={diff.after} /></button>}
                        </span>
                      </div>
                    )
                  }
                  if (r.key === 'title' || r.key === 'bullets') { // 제목·화면 글: 대본처럼 도우미 제안 쪽을 누르면 고칠 수 있다 (화면 글은 개수 그대로, 11/29)
                    const items = r.key === 'bullets' ? (draft.bullets || proposal.after.bullets || []) : null
                    const afterNow = r.key === 'title' ? (typeof draft.title === 'string' ? draft.title : r.afterText) : items.join(' / ')
                    const edited = draft[r.key] !== undefined
                    const oneLine = (v) => v.replace(/[\r\n]+/g, ' ')
                    const noEnter = (e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) e.preventDefault() }
                    const close = (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setLineEditing(null) }
                    return (
                      <div key={r.key} className={`assist-line${r.changed || edited ? ' is-changed' : ''}`} role="row">
                        <span className="assist-key" role="rowheader">{r.label}</span>
                        <span className="assist-before" role="cell">{head(beforeHead)}{r.beforeText || '-'}</span>
                        <span className="assist-after" role="cell">{head('도우미 제안')}
                          {lineEditing !== r.key
                            ? <button type="button" className="assist-edit-open" title={`눌러서 ${r.label} 고치기`} disabled={blocked} onClick={() => setLineEditing(r.key)}>{afterNow || '-'}</button>
                            : r.key === 'title'
                              ? <textarea className="assist-edit-script" rows={1} value={afterNow} disabled={blocked} aria-label="도우미 제안 제목 고치기" autoFocus ref={fitHeight}
                                onKeyDown={noEnter} onChange={(e) => { fitHeight(e.target); setDraft((d) => ({ ...d, title: oneLine(e.target.value) })) }} onBlur={close} />
                              : <span className="assist-edit-items" onBlur={close}>
                                {items.map((x, i) => (
                                  <textarea key={i} className="assist-table-input" rows={1} value={x} disabled={blocked} aria-label={`도우미 제안 화면 글 ${i + 1} 고치기`} autoFocus={i === 0} ref={fitHeight}
                                    onKeyDown={noEnter} onChange={(e) => { fitHeight(e.target); const v = oneLine(e.target.value); setDraft((d) => ({ ...d, bullets: items.map((y, k) => (k === i ? v : y)) })) }} />
                                ))}
                              </span>}
                        </span>
                      </div>
                    )
                  }
                  return (
                    <div key={r.key} className={`assist-line${r.changed ? ' is-changed' : ''}`} role="row">
                      <span className="assist-key" role="rowheader">{r.label}</span>
                      <span className="assist-before" role="cell">{head(beforeHead)}{r.beforeText || '-'}</span>
                      <span className="assist-after" role="cell">{head('도우미 제안')}{r.afterText || '-'}</span>
                    </div>
                  )
                })}
              </div>
              {notices.length > 0 && (
                <ul className="assist-notices">
                  {notices.map((n, i) => <li key={i} className={`is-${n.level}`}>{n.text}</li>)}
                </ul>
              )}
              {photoNoteText(proposal) && <p className="assist-photo-note" role="note">{photoNoteText(proposal)}</p>}
              {rerenderText(proposal.rerender) && <p className="assist-rerender" role="status">{rerenderText(proposal.rerender)}</p>}
              {/* [버리기] [적용]은 오른쪽에 나란히, [부탁하기]와 같은 작은 크기 (11/27) */}
              <div className="assist-row is-decide">
                <button type="button" className="ghost" disabled={blocked} onClick={discard}>버리기</button>
                <button type="button" className="primary" disabled={blocked} onClick={apply}>{applying ? '적용하는 중…' : '적용'}</button>
              </div>
            </div>
          )}

          {/* 예시는 [자세히 보기]처럼 접어 둔다 (기본 접힘). 누르면 펼쳐진다 */}
          <details className="assist-examples">
            <summary className="assist-examples-title">이렇게 해볼 수 있어요</summary>
            <div className="assist-chips">
              {examples.map((x) => (
                <button key={x.key} type="button" className="ghost assist-chip" disabled={blocked || !x.enabled} title={x.enabled ? undefined : '먼저 사진을 올려 주세요'} onClick={() => changeText(x.text)}>
                  {x.text}
                </button>
              ))}
            </div>
          </details>

          {/* 할 수 있는 것·안 되는 것은 [자세히 보기] 안에 */}
          <details className="assist-help">
            <summary>자세히 보기</summary>
            <HelpLine text={ASSIST_BASIC} />
            <HelpLine text={ASSIST_CANT} />
          </details>
        </div>
      )}
    </section>
  )
}
