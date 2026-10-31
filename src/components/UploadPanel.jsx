import { useRef, useState } from 'react'
import { formatBytes, validateFile } from '../lib/format'
import { OFF } from '../lib/subtitles'
import SubtitlesPicker from './SubtitlesPicker'

// 업로드 영역: .pptx 선택(드래그 앤 드롭 포함), 즉시 검사, "영상 만들기"
export default function UploadPanel({ config, configError, file, onFileChange, onSubmit, submitting, submitError }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [subtitles, setSubtitles] = useState(OFF) // 자막 선택 (기본 자막 없음)
  const fileError = validateFile(file, config)

  function pick(files) {
    onFileChange(files && files[0] ? files[0] : null)
  }

  return (
    <section className="panel rise rise-3" aria-labelledby="upload-title">
      <h2 id="upload-title" className="panel-title">PPT 올리기</h2>

      {configError && <p className="error-text" role="alert">{configError}</p>}
      {config && config.mode !== 'mock' && <p className="notice">서버 모드: {config.mode}</p>}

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

      {file && (
        <p className="file-info">
          선택한 파일: <strong>{file.name}</strong> ({formatBytes(file.size)})
        </p>
      )}
      {fileError && <p className="error-text" role="alert">{fileError}</p>}
      {submitError && <p className="error-text" role="alert">{submitError}</p>}

      <div className="actions">
        <SubtitlesPicker value={subtitles} onChange={setSubtitles} disabled={submitting} />
        <button type="button" className="primary" disabled={!file || !!fileError || submitting || !config} onClick={() => onSubmit(subtitles)}>
          {submitting ? '올리는 중…' : '영상 만들기'}
        </button>
      </div>
    </section>
  )
}
