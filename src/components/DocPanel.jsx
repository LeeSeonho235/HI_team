import { useEffect, useRef, useState } from 'react'
import { recommendDocMinutes } from '../api'
import { DOC_EXTENSIONS, formatBytes, realAutoNotice, recommendText, splitDocFiles, validateDocFiles } from '../lib/format'

const RECOMMEND_DELAY_MS = 400 // 파일을 연달아 넣고 뺄 때 마지막 한 번만 묻는다

// 문서로 만들기 (흐름 B): 문서 파일(1개 이상) + 주제(선택, 비우면 문서에서 정한다) · 분량 → "목차 만들기"
// PPT 나 지원하지 않는 형식이 들어오면 목록에 넣지 않고 안내를 띄운다 (PPT 는 "PPT로 만들기"로 옮길 수 있다).
export default function DocPanel({ config, configError, form, onFormChange, onSubmit, submitting, submitError, onUsePptx, continued = false }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [rejected, setRejected] = useState(null) // { pptx: File[], other: File[] }
  const doc = config && config.doc
  const filesError = validateDocFiles(form.files, doc)
  const topicMax = doc ? doc.topic_max_len : 100
  const minutes = doc ? range(doc.min_minutes, doc.max_minutes) : []
  // 추천 분량: 파일이 바뀌면 서버가 읽고 계산한다. 안내만 하고 고른 분량은 바꾸지 않는다
  const [rec, setRec] = useState(null)
  const files = form.files
  useEffect(() => {
    if (!files.length || filesError) {
      setRec(null)
      return undefined
    }
    let alive = true
    setRec('loading')
    const timer = setTimeout(() => {
      recommendDocMinutes(files).then((r) => alive && setRec(r)).catch(() => alive && setRec(null)) // 실패하면 안내 없이 (만들기는 그대로 된다)
    }, RECOMMEND_DELAY_MS)
    return () => { alive = false; clearTimeout(timer) }
  }, [files, filesError])
  const recMinutes = rec && rec !== 'loading' ? rec.minutes : null
  const recLine = recommendText(rec)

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

  const canSubmit = config && !submitting && form.files.length > 0 && !filesError

  return (
    <section className="panel rise rise-3" aria-labelledby="doc-title">
      <h2 id="doc-title" className="panel-title">문서로 만들기</h2>

      {configError && <p className="error-text" role="alert">{configError}</p>}
      {continued && <p className="notice" role="status">이전 자료를 불러왔어요. 자료를 더 올린 뒤 목차를 만들어 보세요. 목차는 새로 만들어져요.</p>}
      {realAutoNotice(config) && <p className="notice">{realAutoNotice(config)}</p>}

      <div className="field">
        <label htmlFor="doc-topic">주제 선택</label>
        <input
          id="doc-topic" type="text" value={form.topic} maxLength={topicMax} placeholder="비워 두면 문서를 읽고 정해요"
          onChange={(e) => set('topic', e.target.value)}
        />
      </div>

      <div className="field-row">
        <div className="field field-narrow">
          <label htmlFor="doc-minutes">분량</label>
          <select id="doc-minutes" value={form.minutes} onChange={(e) => set('minutes', Number(e.target.value))}>
            {minutes.map((m) => <option key={m} value={m}>{m}분{m === recMinutes ? ' (추천)' : ''}</option>)}
          </select>
        </div>
      </div>
      {recLine && <p className="muted recommend-line" role="status">{recLine}</p>}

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
        {/* 스캔본인지는 서버가 문서를 읽을 때에야 알 수 있어 미리 알려만 준다 */}
        <p className="muted">글자가 그림으로만 들어 있는 PDF는 읽지 못할 수 있어요. 그럴 땐 PPT 파일을 그대로 올리거나 'PDF 내보내기'로 다시 만들어 올려 주세요.</p>
      </div>

      {rejected && (
        <div className="guide" role="alert">
          {rejected.pptx.length > 0 && (
            <>
              <p className="guide-title">PPT 파일은 문서로 올릴 수 없어요</p>
              <p>
                {names(rejected.pptx)}은(는) 넣지 않았어요. 슬라이드를 그대로 강의 영상으로 만들려면 <strong>PPT로 만들기</strong>를 쓰세요.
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

      <div className="actions">
        <button type="button" className="primary" disabled={!canSubmit} onClick={onSubmit}>
          {submitting ? '올리는 중…' : '목차 만들기'}
        </button>
      </div>
    </section>
  )
}

const fileKey = (f) => `${f.name}:${f.size}:${f.lastModified}`
const names = (files) => files.map((f) => `'${f.name}'`).join(', ')

function range(from, to) {
  const out = []
  for (let m = from; m <= to; m += 1) out.push(m)
  return out
}
