import { useEffect, useRef, useState } from 'react'
import { estimateDeck } from '../api'
import { DECK_LENGTH_NOTICE, deckEstimateText, formatBytes, validateFile } from '../lib/format'
import { REVEAL_DELAY_MS, REVEAL_WAIT_MS, backToTop, revealBelow } from '../lib/revealBelow'

const ESTIMATE_SLOW_MS = 700 // 이보다 오래 걸릴 때만 "계산하고 있어요"를 보인다 (보통 0.2초 안, 그 전에는 안내 그대로)

// 업로드 영역: .pptx 선택(드래그 앤 드롭 포함), 즉시 검사, "영상 만들기"
export default function UploadPanel({ config, configError, file, onFileChange, onSubmit, submitting, submitError, onBusyRetry, hasWorking = false }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  // 파일을 넣어 박스가 길어지면 박스 아래 끝이 보이게 화면을 부드럽게 한 번에 내린다 (뺄 때는 그대로).
  // 넣은 뒤 예상 길이 상자가 생기며 또 길어지므로, 예상 길이가 오면(늦으면 REVEAL_WAIT_MS 뒤) 한 번만 잰다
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
  const [est, setEst] = useState(null) // { slides, minutes } | null
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    setSlow(false)
    if (!file || fileError) {
      setEst(null)
      return undefined
    }
    let alive = true
    setEst(null)
    const slowTimer = setTimeout(() => alive && setSlow(true), ESTIMATE_SLOW_MS)
    estimateDeck(file)
      .then((r) => alive && setEst(r))
      .catch(() => alive && setEst(null))
      .finally(() => { if (alive) { clearTimeout(slowTimer); setSlow(false) } })
    return () => { alive = false; clearTimeout(slowTimer) }
  }, [file, fileError])
  useEffect(() => {
    if (reveal.current.pending && est) revealSoon(REVEAL_DELAY_MS) // 예상 길이 상자가 생긴 뒤 내린다
  }, [est]) // eslint-disable-line react-hooks/exhaustive-deps
  // 파일 칸 위 한 줄: 파일을 넣기 전(또는 길이를 어림하지 못하면)에는 분량을 고를 수 없다는 안내(흰 상자),
  // 길이가 나오면 같은 자리에서 "약 N분"(연분홍, "약 N분"만 진하게)으로 색과 글만 바뀐다. 오래 걸리면 그 사이 "계산하고 있어요"
  const estText = deckEstimateText(est)
  const lengthLine = estText || (slow ? deckEstimateText('loading') : DECK_LENGTH_NOTICE)
  const lengthTone = estText ? 'ok' : slow ? 'loading' : 'info'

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

      {/* 예상 영상 길이: 파일 칸 바로 아래. 파일을 넣기 전에는 상자 없는 회색 글 한 줄("분량을 고를 수 없어요"),
          길이가 나오면 같은 자리에서 연분홍 상자 "약 N분"으로 바뀐다 */}
      <p className={`recommend-line deck-length is-${lengthTone}`} role="status">{estText ? <><strong>약 {est.minutes}분</strong> 영상으로 만들어져요</> : lengthLine}</p>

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

      <div className="actions">
        <button type="button" className="primary" disabled={!file || !!fileError || submitting || !config} onClick={onSubmit}>
          {submitting ? '올리는 중…' : '영상 만들기'}
        </button>
      </div>
    </section>
  )
}
