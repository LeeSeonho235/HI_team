import { useEffect, useRef, useState } from 'react'
import { changeOutlineMinutes, getOutline, getOutlineEdit, saveOutline } from '../api'
import { NEW_SOURCE_LABEL, errorText, lengthHintText, showLengthHint, pointMarkLabel, pointMarks, sentenceEnd, sourceLabel } from '../lib/format'

// 분량 안내 상자 ("…분에는 다 담기지 않아요" + [N분으로 바꾸기]): 잠시 끈다 (2026-11-26 윤서).
// 목차를 만들 때는 핵심 내용을 목표 + 1개까지 허용하는데(2분이면 4개), 안내는 그 개수를 2분 한도 초과로 계산해
// (서버가 over_budget 으로 알리는 "만들 때 허용 개수 초과"는 이 값과 상관없이 보인다: showLengthHint)
// 처음 목차부터 늘 "3분으로 바꾸기"가 떴다. 두 기준을 맞춘 뒤 true 로 되살린다 (서버 length_hint·분량 바꾸기 API 는 그대로)
const SHOW_LENGTH_HINT = false
import { draftFromView, draftToBody, moveTo } from '../lib/outlineEdit'
import OutlineEditor from './OutlineEditor'
import useSectionDrag from './useSectionDrag'
import BackIcon from './BackIcon'

// 입력 처리 중 조용히 일어난 일의 안내 문구 (서버는 {code, files}만 보낸다)
const names = (files) => files.map((f) => `'${f}'`).join(', ')
const NOTICE_TEXT = {
  total_chars_truncated: (f) => `${names(f)}은(는) 올린 글이 너무 길어서(모든 파일 합계 약 5만 자까지 파일마다 나눠 읽어요) 앞쪽만 썼어요. 뒤쪽 내용은 이 목차에 없어요.`,
  source_skipped_limit: (f) => `${names(f)}은(는) 글자 수 한도에 걸려 읽지 못했어요.`,
  duplicate_source: (f) => `'${f[0]}'은(는) '${f[1]}'와 내용이 같아서 한 번만 읽었어요.`,
  empty_source: (f) => `${names(f)}은(는) 읽을 글이 없어서 쓰지 않았어요.`,
  file_too_large: (f) => `${names(f)}은(는) 파일이 너무 커서(글 파일 2MB, PDF 30MB 이하) 쓰지 않았어요.`,
  pdf_read_by_ai: (f) => `${names(f)}은(는) AI가 그림에서 글자를 읽어 옮겼어요. 틀린 글자가 있을 수 있으니, 목차를 확인할 때 중요한 숫자와 이름은 원본과 맞춰 보세요.`,
  outline_single_heading: (f) => `${names(f)}은(는) 큰 제목이 하나뿐이라 내용을 순서대로 나눠서 섹션을 만들었어요. 섹션 이름이 어색하면 고쳐 주세요.`,
  outline_no_heading: (f) => `${names(f)}은(는) 제목이 없어서 내용을 순서대로 나눠서 섹션을 만들었어요. 섹션 이름이 어색하면 고쳐 주세요.`,
  outline_ai_fallback: () => 'AI로 목차를 만들지 못해서 문서의 제목과 문장으로 목차를 만들었어요. 내용을 꼼꼼히 확인하고 필요하면 고쳐 주세요.',
  table_pipes: (f) => `${names(f)}에 표가 있어요. 표의 칸 구분선(|)이 글에 그대로 보일 수 있으니 확인해 주세요.`,
}
function noticeText(n) {
  const make = NOTICE_TEXT[n.code]
  return make ? make(n.files || []) : null
}

// 목차 확인 (흐름 B): 문서로 만든 목차를 보여 주고, 사람이 승인해야 영상과 PPT를 만든다.
// 승인하거나, 박스(학습 목표·섹션) 오른쪽 위 연필로 화면에서 고친 뒤 다시 확인한다 (연필을 누른 박스로 바로 간다). 사람이 고친 핵심 내용에는 표시(수정됨·직접 추가)를 붙인다.
// 섹션 순서는 이 화면에서 카드 왼쪽 세로 가운데 손잡이(⋮⋮)를 끌어 바로 바꾼다 (놓으면 저장).
// editing·onEditOpen·onEditClose: 목차 수정 화면은 주소(#job=…&view=outline)에 기록을 남긴다 (App 이 정한다: 브라우저 뒤로가기와 [취소]가 같은 동작)
export default function OutlinePanel({ job, onApprove, approving, approveError, onBusyRetry, onRestart, editing = false, onEditOpen, onEditClose, onDirtyChange }) {
  const [outline, setOutline] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [editView, setEditView] = useState(null) // GET /outline/edit: 표시와 편집 가능 여부 (못 읽어도 확인·승인은 그대로)
  const [editLoadFailed, setEditLoadFailed] = useState(false)
  const [editNotice, setEditNotice] = useState('') // 저장하려는데 그사이 목차가 바뀌었을 때의 안내
  const [showSources, setShowSources] = useState(false) // 출처 표시는 [출처 보기]를 눌렀을 때만
  const [editFocus, setEditFocus] = useState(null) // 연필을 누른 박스: 'objectives' 또는 섹션 번호(0부터)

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
      .catch(() => { if (!cancelled) setEditLoadFailed(true) })
    return () => { cancelled = true }
  }, [job.job_id])

  // 새로고침으로 주소의 목차 수정 화면에 들어왔는데 고칠 수 없으면 (못 읽음, 잠김) 목차 확인 화면으로 돌려보낸다
  useEffect(() => {
    if (editing && (editLoadFailed || (editView && !editView.editable))) onEditClose()
  }, [editing, editLoadFailed, editView]) // eslint-disable-line react-hooks/exhaustive-deps -- onEditClose 는 App 이 안정된 함수로 준다

  const marks = pointMarks(editView)
  const canEdit = Boolean(outline && editView && editView.editable && editView.base_sha256 && !approving)
  const editLoading = Boolean(outline && !editView && !editLoadFailed)

  // 저장 뒤·그사이 바뀐 뒤: 목차와 편집 표시를 함께 다시 읽는다. 못 읽으면 옛 목차를 승인하지 않게 목차를 비운다.
  const reloadOutline = () => Promise.all([getOutline(job.job_id), getOutlineEdit(job.job_id)])
    .then(([o, v]) => { setOutline(o); setEditView(v); setEditLoadFailed(false); setLoadError(''); return true })
    .catch((e) => { setOutline(null); setEditView(null); setLoadError(errorText(e.code)); return false })
  const startEdit = (focus) => { setEditNotice(''); setEditFocus(focus); onEditOpen() }
  const pencil = (focus, label) => (
    <button type="button" className="outline-block-edit" aria-label={label} title={editLoading ? '불러오는 중…' : label}
      disabled={!canEdit} onClick={() => startEdit(focus)}>
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
        fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4" />
      </svg>
    </button>
  )
  // 분량 안내의 [N분으로 바꾸기]: 편집 중에는 이 화면(보기 모드)이 아니라서 저장 안 된 변경과 겹치지 않는다. 그사이 목차가 바뀌었으면 다시 불러온다.
  const [minutesBusy, setMinutesBusy] = useState(false)
  const applyMinutes = async (minutes) => {
    if (!editView || !editView.base_sha256) return
    setMinutesBusy(true)
    setEditNotice('')
    try {
      await changeOutlineMinutes(job.job_id, { base_sha256: editView.base_sha256, minutes })
      await reloadOutline()
    } catch (e) {
      if (e.code === 'outline_changed') {
        if (await reloadOutline()) setEditNotice(errorText('outline_changed'))
      } else {
        setEditNotice(errorText(e.code))
      }
    } finally {
      setMinutesBusy(false)
    }
  }
  // 섹션 카드를 마우스로 끌어 순서 바꾸기: 화면은 바로 바꾸고(옮긴 카드 잠깐 강조) 서버에 목차 전체를 저장한 뒤 다시 읽는다.
  // 글은 그대로 보내므로 핵심 내용 표시(수정됨·직접 추가)와 출처도 그대로다. 실패하면 다시 읽어 원래 순서로 돌리고 안내한다.
  const [moving, setMoving] = useState(false)
  const [flashIndex, setFlashIndex] = useState(null)
  const flashTimer = useRef(null)
  useEffect(() => () => clearTimeout(flashTimer.current), [])
  const moveSection = async (from, to) => {
    if (!editView || !editView.base_sha256) return
    const draft = draftFromView(editView)
    const body = draftToBody({ ...draft, sections: moveTo(draft.sections, from, to) }, editView.base_sha256)
    setOutline((o) => ({ ...o, sections: moveTo(o.sections, from, to) }))
    setEditView((v) => ({ ...v, sections: moveTo(v.sections, from, to) }))
    setFlashIndex(to)
    clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => setFlashIndex(null), 300)
    setMoving(true)
    setEditNotice('')
    try {
      await saveOutline(job.job_id, body)
      await reloadOutline()
    } catch (e) {
      if (await reloadOutline()) setEditNotice(errorText(e.code))
    } finally {
      setMoving(false)
    }
  }
  const sectionDrag = useSectionDrag({ enabled: canEdit && !moving && !minutesBusy, onMove: moveSection })

  const handleSaved = () => reloadOutline().then(() => onEditClose())
  const handleChanged = () => reloadOutline().then((ok) => {
    if (ok) setEditNotice(errorText('outline_changed'))
    onEditClose()
  })

  // 수정하기: 같은 "목차 확인" 화면 안에서 카드의 글이 입력 칸으로 바뀌고 버튼 줄은 [취소] [저장]이 된다.
  // 위 두 줄(제목·안내 문구)은 아래 보기 화면과 같다. 취소하면 고친 내용을 버리고 편집 직전 목차로 돌아간다.
  if (editing && editView) {
    return (
      <section className="panel" aria-labelledby="outline-title">
        <h2 id="outline-title" className="panel-title">목차 확인</h2>
        <p className="muted">이 목차대로 장면·대본·영상과 PPT를 만들어요. 내용과 출처를 확인한 뒤 [영상 만들기]를 눌러 주세요.</p>
        <OutlineEditor
          jobId={job.job_id} view={editView} focus={editFocus} onCancel={onEditClose} onSaved={handleSaved} onChanged={handleChanged} onDirtyChange={onDirtyChange}
        />
      </section>
    )
  }

  return (
    <section className="panel" aria-labelledby="outline-title">
      <h2 id="outline-title" className="panel-title">목차 확인</h2>
      <p className="muted">이 목차대로 장면·대본·영상과 PPT를 만들어요. 내용과 출처를 확인한 뒤 [영상 만들기]를 눌러 주세요.</p>
      {editNotice && <p className="notice" role="status">{editNotice}</p>}

      {loadError && <p className="error-text" role="alert">{loadError}</p>}
      {!outline && !loadError && <p className="muted" role="status">목차를 불러오는 중…</p>}

      {outline && (
        <>
          {outline.scanned_files && outline.scanned_files.length > 0 && (
            <div className="guide" role="alert">
              <p className="guide-title">읽지 못한 PDF가 있어요</p>
              <p>
                {outline.scanned_files.map((n) => `'${n}'`).join(', ')}은(는) 글자가 그림으로만 들어 있어 읽지 못해서 이 목차에 쓰지 않았어요.
                <br />
                <strong>돌아가기</strong>를 눌러 PPT 파일을 그대로 올리거나 'PDF 내보내기'로 다시 만들어 올려 주세요.
              </p>
            </div>
          )}
          {outline.new_file_unused && outline.new_file_unused.length > 0 && (
            <div className="guide" role="note">
              <p className="guide-title">알아 두세요</p>
              <ul>
                <li>새로 올린 파일 {names(outline.new_file_unused)}의 내용이 이번 목차에 들어가지 못했어요. 분량을 늘려 보세요.</li>
              </ul>
            </div>
          )}
          {showLengthHint(outline.length_hint, SHOW_LENGTH_HINT) && (() => {
            const hint = lengthHintText(outline.length_hint)
            return hint && (
              <div className="guide" role="note">
                <p>{hint.text}</p>
                {hint.minutes && (
                  <button type="button" className="chip" disabled={!canEdit || minutesBusy} onClick={() => applyMinutes(hint.minutes)}>
                    {hint.button}
                  </button>
                )}
              </div>
            )
          })()}
          {outline.notices && outline.notices.length > 0 && (
            <div className="guide" role="note">
              <p className="guide-title">알아 두세요</p>
              <ul>
                {outline.notices.map((n, i) => noticeText(n) && <li key={i}>{noticeText(n)}</li>)}
              </ul>
            </div>
          )}
          {outline.grounding !== 'sources' && (
            <p className="notice">참고 문서 없이 AI 지식으로 만든 목차예요. 사실이 맞는지 특히 꼼꼼히 확인해 주세요.</p>
          )}
          <h3 className="outline-heading">{outline.title}</h3>
          <div className="outline-meta">
            <p className="muted">
              분량 {outline.minutes}분 · 섹션 {outline.sections.length}개
              {outline.warning_count > 0 && ` · 확인할 점 ${outline.warning_count}개`}
            </p>
            <button type="button" className="chip outline-source-toggle" aria-pressed={showSources} onClick={() => setShowSources((v) => !v)}>
              {showSources ? '출처 숨기기' : '출처 보기'}
            </button>
          </div>

          {outline.objectives.length > 0 && (
            <div className="outline-block">
              <h4 className="outline-label">학습 목표</h4>
              {pencil('objectives', '학습 목표 고치기')}
              <ul className="outline-points">
                {outline.objectives.map((o, i) => <li key={i}>{sentenceEnd(o)}</li>)}
              </ul>
            </div>
          )}

          <ol className="outline-sections">
            {outline.sections.map((sec, si) => {
              const drag = sectionDrag.cardProps(si)
              return (
              <li key={si} {...drag} className={`outline-block${flashIndex === si ? ' is-just-moved' : ''}${drag.className}`}>
                <button type="button" className="outline-grip" aria-label={`섹션 ${si + 1} 옮기기 (끌거나 ↑↓ 키)`}
                  title="끌어서 섹션 순서 바꾸기" {...sectionDrag.handleProps(si, outline.sections.length)}>
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">
                    <path d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" />
                  </svg>
                </button>
                <h4 className="outline-label">{si + 1}. {sec.title}</h4>
                {pencil(si, `섹션 ${si + 1} 고치기`)}
                <ul className="outline-points">
                  {sec.points.map((p, pi) => (
                    <li key={pi}>
                      {p.text}
                      {showSources && p.sources.length > 0 && (
                        <span className="source-tag">
                          {p.sources.map((s, k) => `${sourceLabel(s)}${p.sources_new && p.sources_new[k] ? ' (새 파일)' : ''}`).join(', ')}
                        </span>
                      )}
                      {p.is_new && <span className="mark-tag is-added">{NEW_SOURCE_LABEL}</span>}
                      {pointMarkLabel(marks[si]?.[pi]) && (
                        <span className={`mark-tag${marks[si][pi] === 'added' ? ' is-added' : ''}`}>{pointMarkLabel(marks[si][pi])}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </li>
              )
            })}
          </ol>
        </>
      )}

      {outline && (
        <button type="button" className="outline-edit-add" disabled={!canEdit} onClick={() => startEdit('new-section')}>+ 섹션 추가</button>
      )}

      {approveError && <p className="error-text" role="alert">{approveError}</p>}
      {onBusyRetry && <p className="actions busy-retry"><button type="button" className="primary" disabled={approving} onClick={onBusyRetry}>다시 시도</button></p>}
      <div className="actions">
        <button type="button" className="ghost back-button" onClick={onRestart}><BackIcon />돌아가기</button>
        <button type="button" className="primary" disabled={!outline || approving} onClick={onApprove}>
          {approving ? '시작하는 중…' : '영상 만들기'}
        </button>
      </div>
    </section>
  )
}
