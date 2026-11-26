import { useEffect, useRef, useState } from 'react'
import { recommendDocMinutes } from '../api'
import { DOC_AUTO_NOTE, DOC_EXTENSIONS, autoMinutes, docLengthMode, formatBytes, recommendText, splitDocFiles, validateDocFiles } from '../lib/format'
import { REVEAL_DELAY_MS, REVEAL_WAIT_MS, backToTop, revealBelow } from '../lib/revealBelow'

const RECOMMEND_DELAY_MS = 150 // 파일을 연달아 넣고 뺄 때 마지막 한 번만 묻는다
const RECOMMEND_SLOW_MS = 700 // 이보다 오래 걸릴 때만 "계산하고 있어요"를 보인다

// 문서로 만들기 (흐름 B): 문서 파일(1개 이상) → "목차 만들기". 분량은 서버 추천값이 곧 영상 분량 (추천이 없거나 10분을 넘을 때만 분량 칸). 주제 칸은 없다: 서버가 문서를 읽고 정한다 (제목은 목차·결과 화면에서 고칠 수 있다)
// PPT 나 지원하지 않는 형식이 들어오면 목록에 넣지 않고 안내를 띄운다 (PPT 는 "PPT로 만들기"로 옮길 수 있다).
export default function DocPanel({ config, configError, form, onFormChange, onSubmit, submitting, submitError, onBusyRetry, onUsePptx, continued = false, hasWorking = false }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  // 파일을 더 넣어 박스가 길어지면 박스 아래 끝이 보이게 화면을 부드럽게 한 번에 내린다 (뺄 때는 그대로).
  // 넣은 뒤 추천 줄이 펼쳐지며 또 길어지므로, 추천이 오면(늦으면 REVEAL_WAIT_MS 뒤) 다 펼쳐진 다음 한 번만 잰다
  const panelRef = useRef(null)
  const fileCount = form.files.length
  const prevCount = useRef(fileCount)
  const reveal = useRef({ pending: false, timer: null })
  const revealSoon = (delay) => {
    clearTimeout(reveal.current.timer)
    reveal.current.timer = setTimeout(() => { reveal.current.pending = false; revealBelow(panelRef.current) }, delay)
  }
  useEffect(() => {
    const grew = fileCount > prevCount.current
    const emptied = fileCount === 0 && prevCount.current > 0
    prevCount.current = fileCount
    if (emptied) { reveal.current.pending = false; clearTimeout(reveal.current.timer); backToTop(); return } // 다 빼면 맨 위로 (여러 개 중 하나만 빼면 그대로)
    if (!grew) return
    reveal.current.pending = true
    revealSoon(REVEAL_WAIT_MS)
  }, [fileCount]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => clearTimeout(reveal.current.timer), [])
  const [rejected, setRejected] = useState(null) // { pptx: File[], other: File[] }
  const doc = config && config.doc
  const filesError = validateDocFiles(form.files, doc)
  const minutes = doc ? range(doc.min_minutes, doc.max_minutes) : []
  // 추천 분량: 파일이 바뀌면 서버가 읽고 계산한다. 추천이 정상이면 분량 칸을 숨기고 추천값을 그대로 분량으로 보낸다.
  // 추천은 계산한 파일 목록과 함께 둔다: 지금 목록의 추천이 오기 전에는 'loading' 이라 [목차 만들기]를 끈다
  // (분량 칸이 숨은 채 먼저 누르면 기본값 4분이 서버로 갔다). 늦게 온 이전 목록의 응답은 alive 로 버린다
  const [recState, setRecState] = useState(null) // { files, rec } | null. rec: { minutes, points, over } | { minutes: null, reason } | null(요청 실패)
  const [slow, setSlow] = useState(false)
  const files = form.files
  const picked = useRef(false) // 지금 파일들에서 분량 칸을 직접 골랐는가 (over·manual 때만 보인다). 파일이 바뀌면 다시 추천을 따른다
  useEffect(() => {
    setSlow(false)
    picked.current = false
    if (!files.length || filesError) {
      setRecState(null)
      return undefined
    }
    let alive = true
    const slowTimer = setTimeout(() => alive && setSlow(true), RECOMMEND_SLOW_MS)
    const timer = setTimeout(() => {
      recommendDocMinutes(files)
        .then((r) => alive && setRecState({ files, rec: r }))
        .catch(() => alive && setRecState({ files, rec: null })) // 실패하면 분량 칸을 대신 보인다
        .finally(() => { if (alive) { clearTimeout(slowTimer); setSlow(false) } })
    }, RECOMMEND_DELAY_MS)
    return () => { alive = false; clearTimeout(timer); clearTimeout(slowTimer) }
  }, [files, filesError])
  const active = files.length > 0 && !filesError
  const rec = recState && recState.files === files ? recState.rec : null
  const mode = active ? docLengthMode({ ready: Boolean(recState && recState.files === files), rec }) : null
  const recMinutes = rec && rec.minutes ? rec.minutes : null
  // auto 면 분량 칸 값을 늘 추천값으로 (이어 만들기·돌아가기로 채운 이전 분량도), over 면 직접 고르기 전까지 추천값
  useEffect(() => {
    if (!mode) return
    const next = autoMinutes({ mode, rec, picked: picked.current, current: form.minutes })
    if (next != null && minutes.includes(next)) onFormChange({ ...form, minutes: next })
  }, [mode, rec]) // eslint-disable-line react-hooks/exhaustive-deps
  // 분량 칸은 추천이 없거나(manual) 10분을 넘을 때(over)만. 다시 계산하는 동안은 앞 모양을 그대로 둔다 (칸이 깜빡이지 않게)
  const lastPicker = useRef(false)
  if (mode && mode !== 'loading') lastPicker.current = mode === 'manual' || mode === 'over'
  if (!active) lastPicker.current = false
  const showPicker = mode === 'loading' ? lastPicker.current : mode === 'manual' || mode === 'over'
  // 안내 줄: 계산은 보통 0.1초 안에 끝나므로 "계산 중"은 오래 걸릴 때만, 다시 계산하는 동안은 앞 문구를 그대로 둔다
  const lineMode = mode === 'loading' ? (slow ? 'loading' : null) : mode
  const recLine = lineMode ? recommendText(lineMode, rec) : ''
  // 추천이 나오면 연한 브랜드색 (넘칠 때는 문구의 "일부"만 진하게), 오래 걸리면 회색 "계산 중"
  const recTone = lineMode === 'loading' ? 'loading' : 'ok'
  // 안내가 사라질 때도 접히는 동안 마지막 문구와 색을 보여 준다 (글이 먼저 없어지면 빈 상자가 접혀 보인다). 계산 중에는 앞 문구를 둔다
  const lastRec = useRef({ line: '', tone: 'loading', auto: false })
  if (recLine) lastRec.current = { line: recLine, tone: recTone, auto: lineMode === 'auto' }
  const shown = lastRec.current
  const lineOpen = Boolean(recLine) || (mode === 'loading' && Boolean(shown.line))
  // 접혀 있다가 펼쳐질 때는 색을 바로 바꾼다 (접힐 때 남긴 앞 색, 예: 분홍이 회색으로 바뀌며 비치지 않게)
  const wasOpen = useRef(false)
  const recInstant = lineOpen && !wasOpen.current
  useEffect(() => { wasOpen.current = lineOpen })
  // 추천이 도착하면(넣은 뒤 기다리는 중일 때만) 추천 줄이 다 펼쳐진 다음 내린다
  useEffect(() => {
    if (reveal.current.pending) revealSoon(REVEAL_DELAY_MS)
  }, [recState, filesError]) // eslint-disable-line react-hooks/exhaustive-deps

  const set = (key, value) => onFormChange({ ...form, [key]: value })
  function add(list) {
    if (!list || list.length === 0) return
    const { accepted, pptx, other } = splitDocFiles(list, doc ? doc.extensions : DOC_EXTENSIONS)
    setRejected(pptx.length || other.length ? { pptx, other } : null)
    const known = new Set(form.files.map(fileKey))
    if (accepted.length) set('files', [...form.files, ...accepted.filter((f) => !known.has(fileKey(f)))])
  }
  const movable = rejected && rejected.pptx.length === 1 && rejected.pptx[0].name.toLowerCase().endsWith('.pptx') ? rejected.pptx[0] : null
  const remove = (i) => set('files', form.files.filter((_, k) => k !== i))

  // 계산 중에는 끈다. auto 면 분량 칸 값이 추천값으로 바뀐 뒤에만 켠다 (바뀌기 전 한 순간에 눌려 이전 분량이 가지 않게)
  const canSubmit = config && !submitting && active && mode !== 'loading' && (mode !== 'auto' || form.minutes === recMinutes)

  return (
    <section className="panel rise rise-3" aria-labelledby="doc-title" ref={panelRef}>
      <div className="panel-title-row">
        <h2 id="doc-title" className="panel-title">문서로 만들기</h2>
        {hasWorking && <span className="working-pill">작업 중인 영상이 있어요</span>}
      </div>

      {configError && <p className="error-text" role="alert">{configError}</p>}
      {/* 이어 만들기: 목차는 이전 자료 + 추가 자료로 다시 짜고, 추가 자료에서 온 내용에 "새로 추가" 표시 (이전 목차에서 고친 것은 이어지지 않는다) */}
      {continued && <p className="notice notice-strong" role="status">이전 자료를 불러왔어요. 추가 자료 내용은 목차에 '새로 추가'로 표시돼요.</p>}

      <div
        className={`dropzone${dragging ? ' is-active' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); add(e.dataTransfer.files) }}
      >
        <p>참고 문서(.pdf, .txt, .md)를 끌어다 놓거나</p>
        <button type="button" className="hover-primary" onClick={() => inputRef.current && inputRef.current.click()}>파일 선택</button>
        <input
          ref={inputRef}
          className="file-input"
          type="file"
          multiple
          accept={(doc ? doc.extensions : DOC_EXTENSIONS).join(',')}
          aria-label="문서 파일 선택"
          onChange={(e) => { add(e.target.files); e.target.value = '' }}
        />
        {doc && <p className="muted">최대 {doc.max_files}개 · 합계 {doc.max_upload_mb}MB</p>}
      </div>

      {rejected && (
        <div className="guide" role="alert">
          {rejected.pptx.length > 0 && (
            <>
              <p className="guide-title">PPT 파일은 문서로 올릴 수 없어요</p>
              <p>
                {names(rejected.pptx)}은(는) 넣지 않았어요. 슬라이드를 그대로 강의 영상으로 만들려면 <strong>PPT로 만들기</strong>를 써 주세요.
                {rejected.pptx.some((f) => !f.name.toLowerCase().endsWith('.pptx')) && ' 예전 형식(.ppt)은 PowerPoint에서 .pptx로 저장한 뒤 올려 주세요.'}
                {rejected.pptx.length > 1 && ' PPT로 만들기는 한 번에 파일 하나만 받아요.'}
              </p>
            </>
          )}
          {rejected.other.length > 0 && (
            <>
              <p className="guide-title">올릴 수 없는 형식이에요</p>
              <p>{names(rejected.other)}은(는) 넣지 않았어요. Word·한글 문서는 PDF로 저장해서 올려 주세요.</p>
            </>
          )}
          <div className="row">
            {movable && onUsePptx && (
              <button type="button" className="primary" onClick={() => onUsePptx(movable)}>PPT로 만들기로 옮기기</button>
            )}
            <button type="button" onClick={() => setRejected(null)}>닫기</button>
          </div>
        </div>
      )}

      {form.files.length > 0 && (
        <ul className="file-list">
          {form.files.map((f, i) => (
            <li key={fileKey(f)}>
              <span><strong>{f.name}</strong> <span className="muted">({formatBytes(f.size)})</span></span>
              <button type="button" className="chip" aria-label={`${f.name} 빼기`} onClick={() => remove(i)}>빼기</button>
            </li>
          ))}
        </ul>
      )}
      {filesError && <p className="error-text" role="alert">{filesError}</p>}
      {submitError && <p className="error-text" role="alert">{submitError}</p>}
      {onBusyRetry && <p className="actions busy-retry"><button type="button" className="primary" disabled={submitting} onClick={onBusyRetry}>다시 시도</button></p>}

      {/* 분량 안내 줄: 아래 [목차 만들기] 줄 바로 위. 늘 그려 두고 높이를 0 ↔ 내용 높이로 부드럽게 펼친다 (갑자기 생기며 아래가 밀리지 않게).
          추천 정상이면 PPT 화면과 같은 말투로 "약 N분 영상으로 만들어져요" + 회색 글 한 줄 */}
      <div className={`recommend-wrap${lineOpen ? ' is-open' : ''}`} aria-hidden={!lineOpen}>
        <div className="recommend-inner">
          <p className={`recommend-line is-${shown.tone}${recInstant ? ' is-instant' : ''}`} role="status">{shown.auto ? emphasizeLength(shown.line) : emphasizePart(shown.line)}</p>
          {shown.auto && <p className="muted recommend-note">{DOC_AUTO_NOTE}</p>}
        </div>
      </div>

      {/* 분량(추천이 없거나 넘칠 때만)과 [목차 만들기]를 같은 줄에: 분량은 왼쪽 끝, 버튼은 오른쪽 끝. 메뉴는 위로 열린다 */}
      <div className="actions doc-actions">
        {showPicker && (
          <div className="doc-minutes">
            <span id="doc-minutes-label" className="field-label">분량</span>
            <MinutesPicker options={minutes} value={form.minutes} recommended={recMinutes} onChange={(m) => { picked.current = true; set('minutes', m) }} />
          </div>
        )}
        <button type="button" className="primary doc-submit" disabled={!canSubmit} onClick={onSubmit}>
          {submitting ? '올리는 중…' : '목차 만들기'}
        </button>
      </div>
    </section>
  )
}

// 분량 고르기: 브라우저 기본 select 대신 갤러리 [시간순] 메뉴와 같은 모양 (살짝 내려오며 열리고, 고른 것에 체크).
// 바깥을 누르거나 Esc 면 닫고, 위·아래 화살표로 옮겨 다닌다. 추천 분량은 "추천" 글자 없이 버건디 글자로 보인다
function MinutesPicker({ options, value, recommended, onChange }) {
  const [open, setOpen] = useState(false)
  const wrapRef = useRef(null)
  const buttonRef = useRef(null)
  const listRef = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    // 열리면 고른 분량에 초점 (없으면 첫 항목)
    const items = listRef.current ? [...listRef.current.querySelectorAll('[role="option"]')] : []
    const at = Math.max(0, options.indexOf(value))
    if (items[at]) items[at].focus()
    return () => document.removeEventListener('pointerdown', onDown)
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { setOpen(false); if (buttonRef.current) buttonRef.current.focus() }
  const pick = (m) => { onChange(m); close() }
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
    <div className="picker" ref={wrapRef} onKeyDown={open ? onKey : undefined}>
      <button ref={buttonRef} id="doc-minutes" type="button" className="picker-button" aria-haspopup="listbox" aria-expanded={open}
        aria-labelledby="doc-minutes-label doc-minutes" disabled={options.length === 0}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={(e) => { if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); setOpen(true) } }}>
        {/* 추천 분량은 "추천" 글자 대신 버건디 글자로 (화면 낭독기에는 "추천"을 읽어 준다) */}
        <span className={value === recommended ? 'picker-rec' : undefined}>{value}분{value === recommended && <span className="picker-sr"> 추천</span>}</span>
        <svg viewBox="0 0 10 6" width="10" height="6" aria-hidden="true" focusable="false">
          <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      {/* 메뉴는 늘 그려 두고 열고 닫을 때 살짝 내려오며 나타나고 올라가며 사라진다 (갤러리 메뉴와 같은 클래스) */}
      <div ref={listRef} className={open ? 'gallery-menu picker-menu is-open' : 'gallery-menu picker-menu'} role="listbox" aria-labelledby="doc-minutes-label">
        {options.map((m) => (
          <button key={m} type="button" role="option" aria-selected={m === value} aria-checked={m === value} className="gallery-menu-item"
            tabIndex={open ? 0 : -1} onClick={() => pick(m)}>
            <span className={m === recommended ? 'picker-rec' : undefined}>{m}분{m === recommended && <span className="picker-sr"> 추천</span>}</span>
            {m === value && <CheckMark />}
          </button>
        ))}
      </div>
    </div>
  )
}

const CheckMark = () => (
  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
    fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 12l5 5L20 7" />
  </svg>
)

// "약 N분 영상으로 만들어져요"의 "약 N분"을 진하게 (PPT 화면과 같은 모양)
function emphasizeLength(line) {
  const m = /^(약 \d+분)(.*)$/.exec(line)
  return m ? <><strong>{m[1]}</strong>{m[2]}</> : line
}

// "내용이 많아 일부만 담겨요"의 "일부"를 진하게 (넘칠 때 문구에만 있다)
function emphasizePart(line) {
  const at = line.indexOf('일부')
  if (at < 0) return line
  return <>{line.slice(0, at)}<strong>일부</strong>{line.slice(at + 2)}</>
}

const fileKey = (f) => `${f.name}:${f.size}:${f.lastModified}`
const names = (files) => files.map((f) => `'${f.name}'`).join(', ')

function range(from, to) {
  const out = []
  for (let m = from; m <= to; m += 1) out.push(m)
  return out
}
