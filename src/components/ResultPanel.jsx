import { useEffect, useRef, useState } from 'react'
import { fetchDownload, renameJob, setVisibility } from '../api'
import { VISIBILITY_OPTIONS, canCopyLink, errorText, formatDuration, isLinkViewer, shareLink, showNewButton, videoKeyOf, visibilityOption } from '../lib/format'
import CopyLink from './CopyLink'
import SceneEditor from './SceneEditor'
import ScriptView from './ScriptView'
import VideoPlayer from './VideoPlayer'
import LearningLayer from './LearningLayer'
import { lecturePreview } from '../lib/playerPreview'

const PENCIL = 'M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4'
const CHECK = 'M5 12l5 5L20 7'
const titleKey = (jobId) => `title:${jobId}`
const readTitle = (jobId) => { try { return window.localStorage.getItem(titleKey(jobId)) } catch { return null } }
const clearTitle = (jobId) => { try { window.localStorage.removeItem(titleKey(jobId)) } catch { /* 지우지 못해도 화면은 그대로 */ } }

// 결과 영역: 강의 목록, HTML5 video 재생. PPT로 만든 결과도 문서로 만든 결과와 같은 모양 (요약 상자 없음). 예시(kind: example)는 웹이 만든 게 아니라는 배지를 반드시 붙인다.
// 문서로 만든 작업(flow: doc)은 만든 PPT 받기 링크를 보여 준다.
// [대본 수정하기]는 이 자리를 페이지 폭의 대본 수정 화면(SceneEditor)으로 바꾼다. 고칠 수 있는지는 그 화면이 서버에 묻는다.
// 대본 수정 화면에서 [이대로 만들기]가 끝나면 최종 영상 화면이 된다: 모양은 결과 화면과 같고 [대본 수정하기] 자리에 [최종 영상] 받기가 있다.
// [최종 영상]을 누르면 받기를 시작하고, 그 자리에 "받기를 시작했어요" 안내와 [새로 만들기]를 보여 준다 (첫 화면으로 보내지 않는다).
// 최종 영상 화면은 제목이 영상 아래에 작게 있고 연필로 고칠 수 있다. 고친 제목은 서버(POST /api/jobs/{id}/name)에 저장하고, 받는 파일 이름에도 쓴다.
// 예전에 이 브라우저의 localStorage(title:<job id>)에만 남긴 제목은 서버 저장이 없던 작업의 표시용으로만 읽는다.
// 씬을 다시 만들면 onRefresh(작업 상태 다시 읽기)를 부르고, 서명 없는 주소는 같으므로 ?v= 를 붙여 새 영상을 받는다 (서명 주소는 exp 가 바뀌어 새 주소).
// 대본 수정·최종 영상 화면인지는 view/onView 로 App 이 주소(#job=…&view=edit|final)에 남긴다. onView 가 없으면 (main.jsx 미리 보기) 여기서만 기억한다.
// onDirtyChange: 대본 수정 화면에 만들지 않은 수정이 있는지 (App 의 새로고침 경고)
// onContinue: [자료 추가해서 새로 만들기] (문서로 만든 내 작업이라 job.can_continue 일 때만 App 이 넘긴다). 받지 못하면 던진다
// 공개 범위 (docs/visibility/README.md, 로그인이 켜진 서버만 job.visibility 가 온다): 만든 사람·관리자(job.can_edit)는 공개 범위 토글,
// 다른 사람은 "전체 공개(또는 링크 공개) · 만든 사람" 표시만. 다른 사람에게는 [대본 수정하기] 대신 [대본 보기](읽기 전용 ScriptView)가 같은 자리(view=edit)에 열린다.
// 공개 범위는 [🔒 나만 보기 | 🔗 링크 공개 | 🌐 전체 공개] 세 칸이고, 링크 공개·전체 공개일 때 만든 사람·관리자에게 [링크 복사](#job=… 만, CopyLink).
// 링크로 받은 사람(isLinkViewer: 링크 공개 + 고칠 수 없음)은 영상·자막·확인 문제만: 영상·PPT 받기, [대본 보기], [새로 만들기], 대본 수정·최종 영상 화면(주소의 view=…)은 없다 (서버도 막는다)
export default function ResultPanel({ job, onNew, onRefresh, initialFinal = false, view = null, onView, onDirtyChange, onContinue, onRenamed }) {
  const [titleError, setTitleError] = useState('')
  const [continuing, setContinuing] = useState(false)
  const [continueError, setContinueError] = useState(false)
  const [pptxBusy, setPptxBusy] = useState(false) // PPT 받는 중 (서버가 만드는 데 몇 초 걸린다: 그동안 또 눌러도 한 번만 받는다)
  const [pptxError, setPptxError] = useState('')
  const [saveStarted, setSaveStarted] = useState(false) // [최종 영상]을 눌렀다
  const [selected, setSelected] = useState(0)
  const [localView, setLocalView] = useState(initialFinal ? 'final' : null)
  const linkViewer = isLinkViewer(job)
  const shown = linkViewer ? null : onView ? view : localView // 링크로 받은 사람은 늘 결과 화면
  const setShown = onView || setLocalView
  const editing = shown === 'edit'
  const final = shown === 'final' // 최종 영상 화면
  const [title, setTitle] = useState(() => readTitle(job.job_id) || job.name || '')
  const [titleDraft, setTitleDraft] = useState(null) // 제목을 고치는 중이면 입력 값
  const titleInput = useRef(null)
  const videoRef = useRef(null) // 우리 재생바(10초 이동·배속)가 조절할 영상
  const titleOpen = titleDraft !== null
  // 연필로 열면 커서는 제목 맨 끝에
  useEffect(() => {
    const el = titleInput.current
    if (titleOpen && el) el.setSelectionRange(el.value.length, el.value.length)
  }, [titleOpen])
  const canEdit = job.can_edit !== false // 로그인이 꺼진 서버는 can_edit 가 없다 (예전처럼 누구나 고친다)
  const sharing = 'visibility' in job // 로그인이 켜진 서버만
  const [vis, setVis] = useState(job.visibility)
  const [visSaving, setVisSaving] = useState(false)
  const [visError, setVisError] = useState('')
  useEffect(() => { setVis(job.visibility) }, [job.visibility])
  const result = job.result
  const lectures = (result && result.lectures) || []
  // PPT로 만든 영상의 PPT는 영상 화면을 사진으로 넣은 것 (글자는 못 고치고 노트의 대본만 고칠 수 있다)
  const pptxLabel = result && result.pptx
    ? (job.flow === 'doc' ? `PPT 받기 (슬라이드 ${result.pptx.slides}장)` : `PPT 받기 (영상 화면 그대로, 노트에 대본 · 슬라이드 ${result.pptx.slides}장)`)
    : ''
  const lecture = lectures[selected] || lectures[0]
  const isExample = job.kind === 'example'
  // 공개 범위 (로그인이 켜진 서버만): 영상 바로 아래 왼쪽. 제목 줄에 두면 머리 부분이 세 줄이 되어 제목 위아래가 벌어져서 옮겼다
  const shareBar = sharing && !isExample ? (
    <div className={canEdit ? 'share-bar' : 'share-bar is-view'}>
      {canEdit ? (
        // 첫 화면 [문서로|PPT로]처럼 미끄러지는 스위치 (고른 쪽은 흰 바탕 + 진한 글자). 만든 사람은 공개 범위와 상관없이 그 아래, 스위치 왼쪽 끝에 맞춘다
        <>
          <div className="share-toggle" role="group" aria-label="공개 범위" data-active={VISIBILITY_OPTIONS.indexOf(visibilityOption(vis))}>
            <span className="share-indicator" aria-hidden="true" />
            {VISIBILITY_OPTIONS.map((o) => (
              <button key={o.value} type="button" aria-pressed={visibilityOption(vis).value === o.value} disabled={visSaving} onClick={() => changeVisibility(o.value)}>
                <span className="share-icon" aria-hidden="true">{o.icon}</span>{o.label}
              </button>
            ))}
          </div>
          {/* 고른 공개 범위가 무슨 뜻인지 한 줄 */}
          <span className="muted share-text share-hint">{visibilityOption(vis).hint}</span>
          {canCopyLink(job, vis) && <CopyLink url={shareLink(window.location.origin, window.location.pathname, job.job_id)} />}
          <span className="muted share-text share-text-under">
            만든 사람 {job.owner || '알 수 없음'}
          </span>
        </>
      ) : (
        <>
          <span className="share-pill">{vis === 'link' ? '🔗 링크 공개' : '🌐 전체 공개'}</span>
          <span className="muted share-text">만든 사람 {job.owner || '알 수 없음'}</span>
        </>
      )}
      {visError && <span className="error-text" role="alert">공개 범위를 바꾸지 못했어요. {visError}</span>}
    </div>
  ) : null
  if (editing && !canEdit) {
    return <ScriptView jobId={job.job_id} title={job.name} onClose={() => setShown(null)} />
  }
  if (editing) {
    return (
      <SceneEditor
        jobId={job.job_id}
        title={title.trim() || job.name}
        onClose={() => setShown(null)}
        onFinish={() => setShown('final')}
        onSaved={onRefresh} // 새로 받은 응답의 video_version 이 바뀌어 새 영상으로 바뀐다
        onDirtyChange={onDirtyChange}
      />
    )
  }
  // 빈 제목은 받지 않고 원래대로 둔다
  // 고친 제목은 서버에 저장한다 (둘러보기·다른 PC 에서도 보이게). 실패하면 원래 제목으로 돌리고 안내한다
  // 예전에 이 브라우저에만 남긴 제목(localStorage)은 서버 저장이 없던 작업의 표시용으로만 읽는다
  async function finishTitle() {
    const next = titleDraft.trim()
    setTitleDraft(null)
    if (!next || next === title) return
    const before = title
    setTitle(next)
    setTitleError('')
    try {
      const saved = await renameJob(job.job_id, next)
      setTitle(saved.name)
      clearTitle(job.job_id) // 서버 값이 기준이 된다 (옛 브라우저 값이 나중에 덮어 보이지 않게)
      if (onRenamed) onRenamed(saved.name)
    } catch (e) {
      setTitle(before)
      setTitleError(`제목을 저장하지 못했어요. ${errorText(e.code)}`)
    }
  }
  async function changeVisibility(next) {
    if (next === vis || visSaving) return
    // 전체 공개도 묻지 않고 바로 바꾼다 (잘못 눌러도 [🔒 나만 보기]로 바로 되돌릴 수 있다)
    setVisSaving(true)
    setVisError('')
    try {
      const res = await setVisibility(job.job_id, next)
      setVis(res.visibility)
      onRefresh()
    } catch (e) {
      setVisError(errorText(e.code))
    } finally {
      setVisSaving(false)
    }
  }
  async function startContinue() {
    setContinuing(true)
    setContinueError(false)
    try {
      await onContinue()
    } catch {
      setContinueError(true) // 이 화면에 그대로 남는다 (이전 작업은 읽기만 했으므로 영향 없음)
      setContinuing(false)
    }
  }
  // PPT 받기: 끝까지 받은 뒤 한 번만 저장한다 (파일 이름은 영상과 같은 제목)
  async function downloadPptx(e) {
    e.preventDefault()
    if (pptxBusy) return
    setPptxBusy(true)
    setPptxError('')
    try {
      const blob = await fetchDownload(result.pptx.url)
      const href = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = href
      a.download = `${title.trim() || '강의'}.pptx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(href), 60000)
    } catch (err) {
      setPptxError(`PPT를 받지 못했어요. ${errorText(err.code)}`)
    } finally {
      setPptxBusy(false)
    }
  }
  // 주소는 서버가 준 그대로 (서명 주소, 로그인이 꺼지면 ?v=버전). <video key> 는 경로 + 영상 버전이라 서명만 바뀌면(45분마다 다시 받음) 새로 만들지 않는다
  const videoUrl = lecture && lecture.video_url
  const videoKey = lecture ? videoKeyOf(lecture.video_url, lecture.video_version) : ''

  return (
    <section className={final ? 'panel result-panel is-final' : 'panel result-panel'} aria-labelledby="result-title">
      {/* 결과 화면과 같은 틀: 왼쪽 위 제목, 오른쪽 위 받기 버튼. 최종 영상 화면은 제목을 연필로 고칠 수 있다 */}
      <div className="result-head">
        {!final && <h2 id="result-title" className="panel-title">{job.name || '결과'}</h2>}
        {final && (
          <div className="final-head-title">
            <div className="final-title">
              {titleDraft === null ? (
                <>
                  <h2 id="result-title" className="panel-title">{title || '결과'}</h2>
                  <button type="button" className="final-title-edit" aria-label="제목 고치기" title="제목 고치기"
                    onClick={() => setTitleDraft(title)}>
                    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d={PENCIL} />
                    </svg>
                  </button>
                </>
              ) : (
                <>
                  <input
                    ref={titleInput} id="result-title" type="text" autoFocus value={titleDraft} aria-label="영상 제목"
                    onChange={(e) => setTitleDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing) return
                      if (e.key === 'Enter') { e.preventDefault(); finishTitle() }
                      if (e.key === 'Escape') { e.preventDefault(); setTitleDraft(null) }
                    }}
                  />
                  <button type="button" className="final-title-edit" aria-label="제목 고치기 완료" title="고치기 완료"
                    onClick={finishTitle}>
                    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d={CHECK} />
                    </svg>
                  </button>
                </>
              )}
            </div>
            <p className="final-title-hint">영상을 받기 전에 제목을 정해 주세요</p>
            {titleError && <p className="error-text" role="alert">{titleError}</p>}
          </div>
        )}
        {/* 오른쪽 묶음: 받기 버튼 (공개 범위는 영상 아래로 옮김) */}
        <div className="result-head-side">
          {/* 고르지 않고도 받을 수 있게: 선택한 강의의 영상 받기 (파일 이름은 최종 영상과 같은 규칙) */}
          <div className="row">
            {!final && !isExample && lecture && !linkViewer && (
              <a className="button-link pptx-download" href={videoUrl} download={`${title.trim() || '강의'}_${lecture.n}강.mp4`}
                title={`영상 받기 (${lecture.n}강)`} aria-label={`영상 받기 (${lecture.n}강)`}>
                영상
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                  fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 4v11M7 10l5 5 5-5M5 17v3h14v-3" />
                </svg>
              </a>
            )}
            {result && result.pptx && !linkViewer && (
              <a className="button-link pptx-download" href={result.pptx.url} download onClick={downloadPptx}
                title={pptxLabel} aria-label={pptxBusy ? 'PPT 만드는 중' : pptxLabel} aria-busy={pptxBusy}
                style={pptxBusy ? { opacity: 0.7, cursor: 'progress' } : undefined}>
                {pptxBusy ? 'PPT 만드는 중…' : 'PPT'}
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                  fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 4v11M7 10l5 5 5-5M5 17v3h14v-3" />
                </svg>
              </a>
            )}
          </div>
          {pptxError && <p className="error-text" role="alert">{pptxError}</p>}
        </div>
      </div>
      {isExample && (
        <p>
          <span className="badge">예시 영상이에요 (미리 만들어 둔 영상)</span>
        </p>
      )}

      {!lecture && <p className="muted">재생할 강의가 없어요</p>}
      {lecture && (
        <>
          <div className="lecture-list" role="group" aria-label="강의 목록">
            {lectures.map((lec, i) => (
              <button key={lec.n} type="button" aria-pressed={lec === lecture} onClick={() => setSelected(i)}>
                {/* 길이·씬 수만 (섹션 이름은 넣지 않는다). 강의가 여러 개면 구분하려고 몇 강인지 붙인다 */}
                {lectures.length > 1 && `${lec.n}강 · `}{formatDuration(lec.duration_sec)} · 장면 {lec.scene_count}개
              </button>
            ))}
          </div>
          {/* 수강 기능 (필수 강의·확인 문제·수강 기록, LearningLayer.jsx): 예시 영상은 빼고. 강의·영상이 바뀌면 새로 (key) */}
          {(() => {
            const player = (learn) => (
              <VideoPlayer videoRef={videoRef} videoKey={videoKey} src={videoUrl} onRetry={onRefresh} {...learn}
                chapters={lecture && lecture.chapters} preview={lecturePreview(lecture)}>
                이 브라우저는 영상 재생을 지원하지 않아요.
              </VideoPlayer>
            )
            return isExample ? player() : (
              <LearningLayer key={`${job.job_id}:${lecture.n}:${lecture.video_version || ''}`} jobId={job.job_id} lecture={lecture} chapters={lecture.chapters}
                visibility={vis} owner={job.owner}>
                {player}
              </LearningLayer>
            )
          })()}
          {/* 최종 영상 화면: 영상 아래 왼쪽에 공개 범위, 오른쪽에 [대본 수정하기] [최종 영상] (제목·안내는 위로 옮김) */}
          {final && (
            <div className="final-foot">
              <div className="final-foot-row">
              {shareBar}
              {!isExample && canEdit && (
                <div className="row final-actions">
                {/* 최종 영상 화면에서도 대본 수정 화면으로 돌아갈 수 있게: [최종 영상] 왼쪽, 연분홍 */}
                <button type="button" className="final-edit" onClick={() => setShown('edit')}>대본 수정하기</button>
                <a className="button-link result-final" href={videoUrl} download={`${title.trim() || '강의'}_${lecture.n}강.mp4`}
                  aria-label={`최종 영상 받기 (${lecture.n}강)`}
                  onClick={() => setSaveStarted(true)}>
                  최종 영상
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 4v11M7 10l5 5 5-5M5 17v3h14v-3" />
                  </svg>
                </a>
                </div>
              )}
              </div>
              {saveStarted && (
                <div className="final-saved" role="status">
                  <p className="muted">받기를 시작했어요. 브라우저의 받은 파일을 확인해 주세요.</p>
                  <button type="button" className="result-new" onClick={onNew}>새로 만들기</button>
                </div>
              )}
            </div>
          )}
        </>
      )}


      {/* 결과 화면 영상 아래 줄: 왼쪽 공개 범위, 오른쪽 버튼들 (공개 범위가 없으면 버튼만 오른쪽) */}
      {!final && (
        <div className="result-foot-row">
        {lecture && shareBar}
        <p className="row result-actions">
          {/* [자료 추가해서 새로 만들기]가 있으면 [새로 만들기]는 뺀다 (버튼이 셋이면 많다). 없을 때(PPT·예시 작업)만 남긴다 */}
          {/* 링크로 받은 사람에게는 [새로 만들기]도 없다 (영상만 보러 온 사람, format.js showNewButton) */}
          {showNewButton(job, Boolean(onContinue)) && <button type="button" className="result-new" onClick={onNew}>새로 만들기</button>}
          {onContinue && !isExample && (
            <button type="button" className="primary result-continue" disabled={continuing} onClick={startContinue}>
              {continuing ? '자료 불러오는 중…' : '자료 추가해서 새로 만들기'}
            </button>
          )}
          {!isExample && lecture && !linkViewer && <button type="button" className="primary result-edit" onClick={() => setShown('edit')}>{canEdit ? '대본 수정하기' : '대본 보기'}</button>}
        </p>
        </div>
      )}
      {!final && onContinue && !isExample && continueError && (
        <p className="error-text result-actions-note" role="alert">자료를 불러오지 못했어요. 이전 영상은 그대로 있어요. 잠시 뒤 다시 눌러 주세요.</p>
      )}
    </section>
  )
}
