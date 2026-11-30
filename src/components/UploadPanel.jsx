import { useEffect, useRef, useState } from 'react'
import { estimateDeck } from '../api'
import { deckLengthLine, formatBytes, validateFile } from '../lib/format'
import { REVEAL_DELAY_MS, REVEAL_WAIT_MS, backToTop, revealBelow } from '../lib/revealBelow'

const ESTIMATE_SLOW_MS = 700 // 이보다 오래 걸릴 때만 "계산하고 있어요"를 보인다 (보통 0.2초 안, 그 전에는 안내 그대로)

// 업로드 영역: .pptx 선택(드래그 앤 드롭 포함), 즉시 검사, "영상 만들기"
export default function UploadPanel({ config, configError, file, onFileChange, onSubmit, submitting, submitError, onBusyRetry, hasWorking = false }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  // 파일을 넣어 박스가 길어지면 박스 아래 끝이 보이게 화면을 부드럽게 한 번에 내린다 (뺄 때는 그대로).
  // 넣은 뒤 예상 길이 줄이 펼쳐지며 또 길어지므로, 예상 길이가 오면(늦으면 REVEAL_WAIT_MS 뒤) 한 번만 잰다
  const panelRef = useRef(null)
  const reveal = useRef({ pending: false, timer: null })
  const revealSoon = (delay) => {
    clearTimeout(reveal.current.timer)
    reveal.current.timer = setTimeout(() => { reveal.current.pending = false; revealBelow(panelRef.current) }, delay)
  }
  const hadFile = useRef(Boolean(file))
  useEffect(() => {
    const removed = !file && hadFile.current
    hadFile.current = Boolean(file)
    if (removed) { reveal.current.pending = false; clearTimeout(reveal.current.timer); backToTop(); return } // [빼기]: 맨 위로
    if (!file) return
    reveal.current.pending = true
    revealSoon(REVEAL_WAIT_MS)
  }, [file]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => clearTimeout(reveal.current.timer), [])
  const fileError = validateFile(file, config)
  // 예상 영상 길이: 파일이 바뀌면 서버가 장면 구성으로 어림한다. 실패하면 안내 없이 (만들기는 그대로 된다)
  const [estState, setEstState] = useState(null) // { file, est } | null. est: { slides, minutes } | null(실패)
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    setSlow(false)
    if (!file || fileError) {
      setEstState(null)
      return undefined
    }
    let alive = true
    const slowTimer = setTimeout(() => alive && setSlow(true), ESTIMATE_SLOW_MS)
    estimateDeck(file)
      .then((r) => alive && setEstState({ file, est: r }))
      .catch(() => alive && setEstState({ file, est: null }))
      .finally(() => { if (alive) { clearTimeout(slowTimer); setSlow(false) } })
    return () => { alive = false; clearTimeout(slowTimer) }
  }, [file, fileError])
  const active = Boolean(file) && !fileError
  const est = active && estState && estState.file === file ? estState.est : null
  const estimating = active && !(estState && estState.file === file)
  useEffect(() => {
    if (reveal.current.pending && est) revealSoon(REVEAL_DELAY_MS) // 예상 길이 줄이 다 펼쳐진 뒤 내린다
  }, [est]) // eslint-disable-line react-hooks/exhaustive-deps
  // 예상 길이 줄 (문서 화면의 분량 안내 줄과 같은 자리·모양: [영상 만들기] 바로 위, 접혀 있다가 펼쳐진다).
  // 길이가 나오면 "약 N분 영상으로 만들어져요"(연분홍, "약 N분"만 진하게). 계산이 오래 걸릴 때만 회색 "계산하고 있어요".
  // 파일을 넣기 전·길이를 어림하지 못하면 접는다. 다른 파일로 다시 계산하는 동안은 앞 문구를 그대로 둔다 (깜빡이지 않게)
  const lastLine = useRef(null)
  const { shown, open: lineOpen } = deckLengthLine({ est, estimating, slow, last: lastLine.current })
  lastLine.current = shown
  // 접혀 있다가 펼쳐질 때는 색을 바로 바꾼다 (접힐 때 남긴 앞 색이 비치지 않게. 문서 화면 recInstant 와 같다)
  const wasOpen = useRef(false)
  const lineInstant = lineOpen && !wasOpen.current
  useEffect(() => { wasOpen.current = lineOpen })

  function pick(files) {
    onFileChange(files && files[0] ? files[0] : null)
  }

  return (
    <section className="panel rise rise-3" aria-labelledby="upload-title" ref={panelRef}>
      <div className="panel-title-row">
        <h2 id="upload-title" className="panel-title">PPT로 만들기</h2>
        {hasWorking && <span className="working-pill">작업 중인 영상이 있어요</span>}
      </div>

      {configError && <p className="error-text" role="alert">{configError}</p>}

      <div
        className={`dropzone${dragging ? ' is-active' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files) }}
      >
        <p>여기에 .pptx 파일을 끌어다 놓거나</p>
        <button type="button" className="hover-primary" onClick={() => inputRef.current && inputRef.current.click()}>파일 선택</button>
        <input
          ref={inputRef}
          className="file-input"
          type="file"
          accept=".pptx"
          aria-label="PPTX 파일 선택"
          onChange={(e) => { pick(e.target.files); e.target.value = '' }}
        />
        {config && (
          <p className="muted">
            확장자 {config.extensions.join(', ')} · 최대 {config.max_upload_mb}MB · 슬라이드 {config.max_slides}장 이하
          </p>
        )}
      </div>

      {/* 넣은 파일: 문서 화면과 같은 흰 줄 + [빼기], 펼치며 나타난다 (key 가 파일마다 달라 바꿔 넣어도 다시 펼쳐진다) */}
      {file && (
        <ul className="file-list">
          <li key={`${file.name}:${file.size}:${file.lastModified}`}>
            <span><strong>{file.name}</strong> <span className="muted">({formatBytes(file.size)})</span></span>
            <button type="button" className="chip" aria-label={`${file.name} 빼기`} onClick={() => onFileChange(null)}>빼기</button>
          </li>
        </ul>
      )}
      {fileError && <p className="error-text" role="alert">{fileError}</p>}
      {submitError && <p className="error-text" role="alert">{submitError}</p>}
      {onBusyRetry && <p className="actions busy-retry"><button type="button" className="primary" disabled={submitting} onClick={onBusyRetry}>다시 시도</button></p>}

      {/* 예상 길이 줄: 문서 화면처럼 [영상 만들기] 바로 위. 늘 그려 두고 높이를 0 ↔ 내용 높이로 부드럽게 펼친다 */}
      <div className={`recommend-wrap${lineOpen ? ' is-open' : ''}`} aria-hidden={!lineOpen}>
        <div className="recommend-inner">
          <p className={`recommend-line is-${shown.tone}${lineInstant ? ' is-instant' : ''}`} role="status">
            {shown.minutes ? <><strong>약 {shown.minutes}분</strong> 영상으로 만들어져요</> : shown.text}
          </p>
        </div>
      </div>

      <div className="actions">
        <button type="button" className="primary" disabled={!file || !!fileError || submitting || !config} onClick={onSubmit}>
          {submitting ? '올리는 중…' : '영상 만들기'}
        </button>
      </div>
    </section>
  )
}
