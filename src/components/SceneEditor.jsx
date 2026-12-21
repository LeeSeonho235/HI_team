import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  checkPronunciation, checkScene, editScene, getEditState, getPronunciation, getScenes, getStalePronunciation, isSceneEditFake, rebuildStalePronunciation, saveGlossary, savePronunciation, speakSentence, translateLecture,
} from '../api'
import { ASSIST_UNDO_DRAFT_NOTICE, ASSIST_UNDO_NOTICE } from '../lib/assist'
import { assistBase, draftsAfterAssist } from '../lib/assistDraft'
import { eulReul, eunNeun } from '../lib/josa'
import { retryOnBusy } from '../lib/editRetry'
import { editLimitText, errorText, rebuildRemainingText, sceneKindName, sceneRanges, videoKeyOf } from '../lib/format'
import {
  DEFAULT_LIMITS, baseLines, checkMessage, removeSentence, draftStats, editedCount, formatClock, formatDuration, lengthDeltaSec, liveScript,
  reasonText, markersToCircled, nextNoCue, removeCueTitle, replaceSentence, replaceWholeScript, sentenceAt, sentenceTimeline, slotNotes, splitScript,
} from '../lib/sceneScript'
import { editsShortText, splitConfirmText, stalePlan, unsureByScene } from '../lib/pronunciation'
import ConfirmDialog, { useConfirm } from './ConfirmDialog'
import PronunciationPanel from './PronunciationPanel'
import { applyToAll, changedSizes, draftSize, mergeEdits, savedSize, sizeRange } from '../lib/subtitleSize'
import { changedLayouts, draftLayout, layoutBlockedReason, mergeLayouts, samePlacement } from '../lib/sceneLayout'
import { mergeScreens } from '../lib/screenText'
import { speakerState, voiceKey } from '../lib/sentenceVoice'
import { createVoicePlayer, speechClip, wholeClip } from '../lib/voicePlayer'
import AssistPanel from './AssistPanel'
import SubtitlePreview from './SubtitlePreview'
import SubtitleSizeControl from './SubtitleSizeControl'
import EnglishSubtitleLayer from './EnglishSubtitleLayer'
import VideoPlayer from './VideoPlayer'
import { PREVIEW_POLL_MS, PREVIEW_WAIT_MS, lecturePreview, previewPending } from '../lib/playerPreview'
import { onPageVisible } from '../lib/pageVisible'
import { URL_REFRESH_MS, expiresSoon, urlExpiry, withFreshLectures } from '../lib/signedUrl'
import BackIcon from './BackIcon'

// [화면 배치] 편집 화면: 렌더러(@remotion/player)를 함께 불러오므로 누를 때만 따로 받는다 (평소 페이지 크기는 그대로)
const LayoutEditor = lazy(() => import('./LayoutEditor'))
const TOAST_MS = 3400

// 대본 수정 화면 (결과 화면의 [대본 수정하기]): 여러 씬의 대본을 고쳐 두었다가 [이대로 만들기]로 한꺼번에 다시 만든다. 명세: docs/scene_edit/README.md
// 대본 본문은 여기서만 불러온다 (GET /scenes). 작업 목록·상태(App)에는 넣지 않는다.
// 대본은 씬마다 전체 대본 칸 하나로 고친다. 강조 마커는 ①②로 보이고 지우거나 옮길 수 없다 (칸 나누기 parts 는 안에서만 쓴다).
// 다른 씬으로 옮겨 가도 고친 대본은 drafts 에 남는다 (화면에만 있고 서버에는 [이대로 만들기] 때 보낸다).
// [이대로 만들기]: 고친 씬이 없으면 바로 최종 영상 화면(onFinish)으로 가고, 있으면 고친 씬을 모두 검사 → 하나라도 막히면 그 씬을 보여 주고 멈춘다.
// 다 다시 만들면 최종 영상 화면으로 간다. [돌아가기](onClose, 고칠 수 없는 영상 안내)는 만들지 않고 결과 화면으로 돌아가는 길.
// 모두 통과하면 서버가 렌더를 한 번에 하나만 하므로 씬을 하나씩 차례로 다시 만들고(씬마다 30초쯤), 다 끝나면 결과로 돌아간다.
// 다시 만드는 동안은 칸·씬 목록을 잠근다. 끝나면 onSaved (결과 화면이 작업 상태와 영상을 새로 읽는다).
// 영상 아래 따라 읽기: 재생 위치의 문장을 가운데에 강조하며 올린다. 문장을 누르면 그 문장부터 들려주고 그 문장이 든 칸에 테두리를 표시한다.
const POLL_MS = 2000
// 씬 끝 처리(다음 씬으로 넘어가기·마지막 씬에서 멈춤)를 조금 일찍: timeupdate 는 0.25초쯤마다 와서 늦으면 다음 씬 첫 화면이 보인다. 씬 끝 0.8초는 말 없는 여백이다
const SCENE_END_EARLY = 0.3
// 도우미 적용이 끝났다는 안내: 잘 보이게 영상 바로 위에 띄운다 (다른 안내는 그대로 아래)
const ASSIST_DONE_NOTICE = '도우미가 바꾼 내용을 반영했어요. 영상을 확인해 보세요'
// 되돌리기가 끝났다는 안내: 같은 자리(영상 바로 위)에 띄운다
const isTopNotice = (n) => n === ASSIST_DONE_NOTICE || n === ASSIST_UNDO_NOTICE || n === ASSIST_UNDO_DRAFT_NOTICE
// 스크롤: 움직임 줄이기를 켠 사용자는 부드럽게 말고 바로 옮긴다
const scrollPage = (top) => {
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top: Math.max(0, top), behavior: reduce ? 'auto' : 'smooth' })
}
// 새로 뜬 오류가 화면 밖이면 그쪽으로 스크롤한다 (이미 다 보이면 그대로). 고정된 상단 바에 가리지 않게 그 아래로 맞춘다.
// start: 맨 위를 상단 바 바로 아래에, center: 화면 가운데에
function reveal(el, block) {
  if (!el) return
  const nav = document.querySelector('.top-nav')
  const navBottom = nav ? nav.getBoundingClientRect().bottom : 0
  const r = el.getBoundingClientRect()
  if (r.top >= navBottom && r.bottom <= window.innerHeight) return
  scrollPage(window.scrollY + (block === 'start' ? r.top - navBottom - 12 : r.top - (window.innerHeight - r.height) / 2))
}
// 따라 읽기 상자: 다음 대사로 올라가는 시간, 직접 스크롤한 뒤 지금 대사로 돌아오기까지 기다리는 시간
const FOLLOW_SCROLL_MS = 300
const FOLLOW_HOLD_MS = 2000

// 칸 하나: 글 길이에 맞춰 높이가 늘어난다 (높이만 코드가 맞추고 모양은 styles.css)
function SlotField({ id, value, disabled, onChange, onFocus }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [value])
  return (
    <textarea
      ref={ref} id={id} rows={1} spellCheck={false} value={value} disabled={disabled}
      onChange={(e) => onChange(e.target.value)} onFocus={onFocus}
    />
  )
}

const PENCIL = 'M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4'
const CHECK = 'M5 12l5 5L20 7'
const RESET = 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5'
const REMOVE = 'M6 6l12 12M18 6L6 18'
const WARN = 'M12 3L2 20h20L12 3zM12 10v4M12 17h.01'
const SPEAKER = 'M11 5L6 9H3v6h3l5 4V5z'
const WAVES = 'M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13'
const PAUSE = 'M8 5v14M16 5v14'
const SPIN = 'M12 3a9 9 0 1 0 9 9'

// 고친 문장 스피커 (상태: lib/sentenceVoice speakerState). 기본·일시정지는 스피커, 만드는 중은 도는 원, 재생 중은 일시정지 아이콘
const SPEAKER_LABEL = { idle: '고친 문장 들어 보기', loading: '목소리 만드는 중', playing: '일시정지', paused: '이어서 듣기' }
function SpeakerIcon({ state }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      {state === 'loading' && <path className="scene-edit-speaker-spin" d={SPIN} />}
      {state === 'playing' && <path d={PAUSE} />}
      {(state === 'idle' || state === 'paused') && (
        <>
          <path d={SPEAKER} />
          <path d={WAVES} />
        </>
      )}
    </svg>
  )
}

// 대본 아래 안내 한 줄: 앞에 경고 아이콘, sub 는 다음 줄 (글자 수처럼 따로 보여 줄 것)
function Meter({ children, sub }) {
  return (
    <li>
      <svg className="scene-edit-meter-icon" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
        fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d={WARN} />
      </svg>
      <span>{children}</span>
      {sub && <span className="scene-edit-meter-sub">{sub}</span>}
    </li>
  )
}

// 따라 읽기 줄: 지금 대본(고치는 중이면 고친 대본)의 문장들. 지금 문장이 상자 맨 위(영상 쪽)로 올라오고
// 다음 문장들이 그 아래에서 기다린다. 상자 안에서만 스크롤한다 (페이지는 그대로).
// 줄 오른쪽 연필을 누르거나 줄을 두 번 누르면 그 줄이 입력 칸이 된다. 강조 표시는 ①②로 보이고 지우거나 옮기면 onEdit 이 오류 문구를 돌려준다.
// 고친 줄은 연필 옆 되돌리기 아이콘으로 저장된 대사로 돌린다 (origins[i]: 그 줄의 저장된 문장).
// 저장된 대본에 짝이 없는 새 문장은 그 자리에 × 를 두어 문장째 지운다.
// 오른쪽 체크(또는 Enter)로 끝내기, Esc 취소. 고치는 중에 다른 줄이나 연필을 누르면 먼저 완료한다. 한글 조합 중의 Enter 는 건드리지 않는다 (마지막 글자가 두 번 들어가거나 빠진다).
// 조합 중인지는 isComposing 만 믿지 않고 compositionstart/end 와 keyCode 229 도 본다 (브라우저마다 조합을 끝내는 Enter 가 조합 밖 keydown 으로 한 번 더 온다).
// 완료하면 그 줄에 머문다: 초점을 그 줄로 돌리고, 따라 읽기가 지금 대사로 다시 올라가는 것은 FOLLOW_HOLD_MS 동안 미룬다 (줄이 갑자기 위로 밀려 아래 줄로 넘어간 것처럼 보였다).
// 입력하는 동안 onLive(i, 글)로 화면(전체 대본·씬 카드)에 바로 알린다. 끝내거나 취소하면 onLive(-1). 영상 자막은 바꾸지 않는다
// 고친 줄에만 연필 앞 스피커 (고친 문장 음성 듣기는 선택): speakerOf(line) 가 상태를, onSpeak(line) 가 듣기·일시정지·이어 듣기를 맡는다.
// 고치지 않은 줄은 누르면 영상이 그 문장부터 재생된다 (스피커 없음)
function FollowLines({ timeline, offset, current, editedSet, origins, disabled, onPick, onEdit, onStartEdit, onReset, onRemove, onLive, speakerOf, onSpeak, finishRef }) {
  const boxRef = useRef(null)
  const fieldRef = useRef(null)
  const composing = useRef(false)
  const refocus = useRef(-1) // 완료한 뒤 초점을 돌릴 줄
  const [editing, setEditing] = useState(-1)
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const shown = editing >= 0 ? editing : current // 고치는 줄이 있으면 그 줄만 강조한다
  const anim = useRef(0) // 올라가는 중인 애니메이션
  const userAt = useRef(-Infinity) // 마지막으로 직접 스크롤한 때
  const holdTimer = useRef(0)
  const mounted = useRef(false)
  const latest = useRef({ current, editing }) // 기다린 뒤 돌아올 때 그때의 지금 대사로
  latest.current = { current, editing }

  // i 번째 대사를 상자 맨 위로 천천히 올린다 (브라우저 smooth 스크롤보다 느리게. 동작 줄이기 설정이면 바로)
  const scrollToLine = useCallback((i, instant) => {
    const box = boxRef.current
    const el = box && i >= 0 ? box.children[i] : null
    if (!el) return
    cancelAnimationFrame(anim.current)
    const from = box.scrollTop
    const to = Math.min(el.offsetTop - box.firstElementChild.offsetTop, box.scrollHeight - box.clientHeight)
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (instant || reduce || Math.abs(to - from) < 1) {
      box.scrollTop = to
      return
    }
    const t0 = performance.now()
    const step = (now) => {
      const p = Math.min(1, (now - t0) / FOLLOW_SCROLL_MS)
      const e = p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2 // 천천히 시작해서 천천히 멈춘다
      box.scrollTop = from + (to - from) * e
      if (p < 1) anim.current = requestAnimationFrame(step)
    }
    anim.current = requestAnimationFrame(step)
  }, [])

  // 지금 대사가 바뀌면 올린다. 직접 스크롤하고 FOLLOW_HOLD_MS 가 안 지났으면 기다린다 (처음 열 때는 움직임 없이 바로)
  useEffect(() => {
    const first = !mounted.current
    mounted.current = true
    if (editing >= 0 || current < 0) return
    if (performance.now() - userAt.current < FOLLOW_HOLD_MS) return
    scrollToLine(current, first)
  }, [current, editing, scrollToLine])

  // 휠·터치로 직접 스크롤하면 자동 이동을 멈추고, 손을 뗀 뒤 FOLLOW_HOLD_MS 가 지나면 지금 대사로 돌아온다
  useEffect(() => {
    const box = boxRef.current
    if (!box) return undefined
    const onUser = () => {
      cancelAnimationFrame(anim.current)
      userAt.current = performance.now()
      clearTimeout(holdTimer.current)
      holdTimer.current = setTimeout(() => {
        userAt.current = -Infinity
        const { current: c, editing: ed } = latest.current
        if (ed < 0) scrollToLine(c)
      }, FOLLOW_HOLD_MS)
    }
    box.addEventListener('wheel', onUser, { passive: true })
    box.addEventListener('touchmove', onUser, { passive: true })
    return () => {
      box.removeEventListener('wheel', onUser)
      box.removeEventListener('touchmove', onUser)
      clearTimeout(holdTimer.current)
      cancelAnimationFrame(anim.current)
    }
  }, [scrollToLine])
  useEffect(() => {
    if (disabled) {
      setEditing(-1)
      onLive(-1)
    }
  }, [disabled, onLive])
  // 입력 칸 높이를 글에 맞춘다 (긴 문장은 줄바꿈)
  useLayoutEffect(() => {
    const el = fieldRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [value, editing])
  // 완료한 줄로 초점을 돌린다 (페이지는 움직이지 않는다)
  useEffect(() => {
    const i = refocus.current
    if (editing >= 0 || i < 0) return
    refocus.current = -1
    const row = boxRef.current && boxRef.current.children[i]
    const btn = row && row.querySelector('.scene-edit-follow-line')
    if (btn) btn.focus({ preventScroll: true })
  }, [editing])

  function start(i) {
    onStartEdit(timeline[i], i)
    setEditing(i)
    const v = markersToCircled(timeline[i].raw)
    setValue(v)
    setError('')
    onLive(i, v)
  }
  function change(v) {
    const one = v.replace(/\s*\n\s*/g, ' ') // 한 문장: 줄바꿈은 공백으로
    setValue(one)
    setError('')
    onLive(editing, one)
  }
  function cancel() {
    refocus.current = editing
    setEditing(-1)
    onLive(-1)
  }
  // 고치던 줄을 완료한다. 고치던 줄이 없으면 true, 강조 표시가 깨져 완료할 수 없으면 오류를 보여 주고 false
  // stay: Enter·체크로 끝냈을 때 (그 줄에 머문다)
  function finish(stay) {
    if (editing < 0) return true
    const err = onEdit(timeline[editing], value)
    if (err) {
      setError(err)
      return false
    }
    if (stay === true) {
      refocus.current = editing
      userAt.current = performance.now() // 바로 지금 대사로 올라가지 않는다
    }
    setEditing(-1)
    onLive(-1)
    return true
  }
  finishRef.current = finish // 씬을 옮기거나 [이대로 만들기]를 누를 때 고치던 줄을 먼저 완료한다
  return (
    <ol ref={boxRef} className="scene-edit-follow" aria-label="따라 읽기 (누르면 그 문장부터 들어요)">
      {timeline.map((line, i) => {
        const edited = Boolean(editedSet && !editedSet.has(line.raw))
        const speaker = edited ? speakerOf(line) : null
        return (
        <li key={`${i}-${line.from}`} className={editing === i ? 'is-editing' : undefined}>
          {editing === i ? (
            <div className="scene-edit-follow-field">
              <div className="scene-edit-follow-row">
                <textarea
                  ref={fieldRef} rows={1} autoFocus spellCheck={false} value={value} aria-label={`${i + 1}번째 문장 고치기`}
                  aria-invalid={Boolean(error)} aria-describedby={error ? 'scene-follow-error' : undefined}
                  onChange={(e) => change(e.target.value)}
                  onCompositionStart={() => { composing.current = true }}
                  onCompositionEnd={() => { composing.current = false }}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' && e.key !== 'Escape') return
                    if (e.nativeEvent.isComposing || composing.current || e.keyCode === 229) return
                    e.preventDefault()
                    if (e.key === 'Enter') finish(true)
                    else cancel()
                  }}
                />
                <button
                  type="button" className="scene-edit-follow-edit" aria-label={`${i + 1}번째 문장 고치기 완료`} title="고치기 완료"
                  onClick={() => finish(true)}
                >
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d={CHECK} />
                  </svg>
                </button>
              </div>
              {error && <span id="scene-follow-error" className="error-text" role="alert">{error}</span>}
            </div>
          ) : (
            <>
              <button
                type="button" aria-current={i === shown}
                className={`scene-edit-follow-line${shown >= 0 && i < shown ? ' is-past' : ''}`}
                onClick={() => { userAt.current = -Infinity; if (finish()) onPick(line, i) }}
                onDoubleClick={() => !disabled && finish() && start(i)}
              >
                <span className="scene-edit-follow-time">{formatClock(offset + line.start)}</span>
                <span className="scene-edit-follow-text">{line.text}</span>
                {edited && <span className="mark-tag">수정됨</span>}
              </button>
              {edited && (
                <button
                  type="button" className={`scene-edit-follow-edit scene-edit-speaker is-${speaker}`} disabled={disabled}
                  aria-label={`${i + 1}번째 문장 ${SPEAKER_LABEL[speaker]}`} title={SPEAKER_LABEL[speaker]} aria-busy={speaker === 'loading'}
                  onClick={() => finish() && onSpeak(line)}
                >
                  <SpeakerIcon state={speaker} />
                </button>
              )}
              <button
                type="button" className="scene-edit-follow-edit" disabled={disabled}
                aria-label={`${i + 1}번째 문장 고치기`} title="이 문장 고치기" onClick={() => finish() && start(i)}
              >
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
                  fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d={PENCIL} />
                </svg>
              </button>
              {origins[i] !== null ? (
                <button
                  type="button" className="scene-edit-follow-edit" disabled={disabled}
                  aria-label={`${i + 1}번째 문장 되돌리기`} title="원래 대사로 되돌리기" onClick={() => onReset(i, line.raw)}
                >
                  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d={RESET} />
                  </svg>
                </button>
              ) : edited && !/\{\{e\d+\}\}/.test(line.raw) && (
                <button
                  type="button" className="scene-edit-follow-edit" disabled={disabled}
                  aria-label={`${i + 1}번째 문장 지우기`} title="이 문장 지우기" onClick={() => onRemove(i, line.raw)}
                >
                  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
                    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d={REMOVE} />
                  </svg>
                </button>
              )}
            </>
          )}
        </li>
        )
      })}
    </ol>
  )
}

export default function SceneEditor({ jobId, title, onClose, onSaved, onFinish = onClose, onDirtyChange }) {
  const [data, setData] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [sel, setSel] = useState(1)
  const [parts, setParts] = useState([''])
  const [check, setCheck] = useState(null) // {text, result}: 마지막 검사와 그때의 대본
  const [checking, setChecking] = useState(false)
  const [rebuilding, setRebuilding] = useState(null) // {scene, startedAt, queue, done, total, finish}: 다시 만드는 중 (queue: 다음에 만들 씬들)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('') // 안내 한 줄 (처음 대본 불러옴, 다시 만들기 끝남)
  const [drafts, setDrafts] = useState({}) // {씬 번호: 고친 대본}: 지금 보는 씬 말고 고쳐 둔 씬들
  const [staleRes, setStaleRes] = useState(null) // 저장만 해 두고 아직 안 만든 읽는 법의 씬 (GET .../pronunciation/stale)
  const [resetToken, setResetToken] = useState(0) // 바뀌면 발음 교정의 입력줄을 비운다
  const pronRows = useRef({ entries: null, account: null }) // 발음 교정에 적어 두고 아직 저장 안 한 줄 ([이대로 만들기] 때 먼저 저장)
  const [sizeDrafts, setSizeDrafts] = useState({}) // {씬 번호: 고르는 중인 자막 크기 %}: 저장된 값과 같으면 바뀐 게 아니다 (lib/subtitleSize)
  // 영어 자막 (자막 칸의 [English]): {lecture 번호: {cues, srtUrl}}. 고른 언어는 장면·강의를 옮겨도 그대로
  const [subLang, setSubLang] = useState('ko')
  const [enSubs, setEnSubs] = useState({})
  const [enBusy, setEnBusy] = useState(false)
  const [enError, setEnError] = useState('')
  const [sizeOpen, setSizeOpen] = useState(false) // 자막 크기·위치 칸 (재생바의 자막 버튼으로 열고 닫는다. 장면을 옮겨도 그대로)
  const [layoutOpen, setLayoutOpen] = useState(null) // [화면 배치] 편집 화면이 열려 있으면 {pick}: 처음 고를 상자 ('image' 등, 보통 null)
  const [layoutDrafts, setLayoutDrafts] = useState({}) // {씬 번호: 배치 또는 null}: [적용]했지만 아직 만들지 않은 화면 배치 (lib/sceneLayout)
  const [textDrafts, setTextDrafts] = useState({}) // {씬 번호: 바뀐 화면 글 칸}: [적용]했지만 아직 만들지 않은 화면 글 (lib/screenText)
  const [photoNotice, setPhotoNotice] = useState(null) // 도우미로 사진을 넣은 장면 번호: "사진 위치 바꾸기" 안내
  const [toast, setToast] = useState('') // 잠깐 떴다 사라지는 안내 (화면 배치)
  const toastTimer = useRef(null)
  const showToast = useCallback((msg) => {
    clearTimeout(toastTimer.current)
    setToast(msg)
    toastTimer.current = setTimeout(() => setToast(''), TOAST_MS)
  }, [])
  useEffect(() => () => clearTimeout(toastTimer.current), [])
  const [sizeAll, setSizeAll] = useState(true) // [모든 장면에 적용] 켬(기본): 크기·위치를 바꾸면 모든 장면에 같이 들어간다. 끄면 지금 장면만
  const [wholeError, setWholeError] = useState('') // 전체 대본 칸에서 강조 표시를 건드렸을 때
  const [playT, setPlayT] = useState(-1) // 영상 재생 위치 (강의 기준 초)
  const [picked, setPicked] = useState(null) // {i, t}: 누르거나 고치기 시작한 줄. 영상이 그 자리에 있는 동안은 시간 계산 대신 이 줄을 강조한다
  const [leaving, setLeaving] = useState(false) // 돌아가기 확인 상자를 띄웠는지
  const [askConfirm, confirmDialog] = useConfirm() // 여러 번에 나눠 만들기 확인
  const [pron, setPron] = useState(null) // 발음 교정 (GET /pronunciation). 불러오지 못하면 null 이고 발음 교정 칸만 안 보인다
  const [live, setLive] = useState(null) // {i, value}: 따라 읽기에서 고치는 중인 줄과 입력 중인 글 (완료 전). 영상 자막·전체 대본·씬 카드에 바로 보인다
  const onLive = useCallback((i, value) => setLive(i >= 0 ? { i, value } : null), [])
  const videoRef = useRef(null)
  const playOnSeek = useRef(false) // 씬 버튼으로 옮겨 갔을 때: 그 씬 처음으로 옮긴 뒤 재생한다
  const keepPlaying = useRef(false) // 재생하다 같은 영상의 다음 씬으로 넘어갈 때: 위치를 옮기지 않고 그대로 이어 간다 (옮기면 잠깐 검은 화면이 보인다)
  const lastT = useRef(-1) // 씬 끝을 지나가는 순간을 알아보려고 직전 재생 위치를 기억한다
  const alive = useRef(true)
  const savedRef = useRef(onSaved) // 폴링이 부모의 다시 그리기마다 새로 시작하지 않게
  savedRef.current = onSaved
  const finishDoneRef = useRef(onFinish) // 다 다시 만든 뒤 최종 영상 화면으로
  finishDoneRef.current = onFinish
  const dirtyRef = useRef(false) // 만들지 않은 대본·자막 크기가 있는지: 그릴 때마다 부모(onDirtyChange)에 알린다 (새로고침 경고)
  useEffect(() => { if (onDirtyChange) onDirtyChange(dirtyRef.current) })
  useEffect(() => () => { if (onDirtyChange) onDirtyChange(false) }, [onDirtyChange])
  const draftsRef = useRef(drafts) // showScene 이 고쳐 둔 대본을 읽는다
  draftsRef.current = drafts
  const finishRef = useRef(() => true) // 따라 읽기에서 고치던 줄 완료
  const lineScript = useRef(null) // 줄 완료로 바뀐 대본 (setParts 가 반영되기 전에 바로 쓰려고)
  // 일부러 뺀 강조 (장면 번호 → ["e3"]). 저장 전 고친 것만 (없으면 서버가 준 scene.no_cue). 마커를 다시 넣으면 저장할 때 빠진다 (nextNoCue)
  const noCueDrafts = useRef({})
  const removing = useRef(false) // "③ 강조를 뺄까요?" 확인창이 떠 있다 (그동안 저장·장면 옮기기를 멈춘다)

  // 고친 문장 미리듣기 (선택 기능): 플레이어 하나(lib/voicePlayer)로 재생한다. 그 문장 음성만 서버(/speak)에서 받고 (가짜 모드는 브라우저 음성)
  // 글 키(voiceKey) 기준으로 남겨 같은 글이면 다시 받지 않는다. 재생 중에 누르면 일시정지, 다시 누르면 멈춘 곳부터.
  // 다른 문장을 누르거나, 문장을 고치기 시작하거나, 씬을 옮기거나, 영상을 재생하면 멈추고 재생 위치를 버린다
  const [voiceLoading, setVoiceLoading] = useState(null) // 음성을 받는 중인 줄 id (say:글)
  const [voicePlaying, setVoicePlaying] = useState(null) // 재생 중인 줄 id
  const [voicePaused, setVoicePaused] = useState(null) // 일시정지한 줄 id
  const playerRef = useRef(null)
  const newVoices = useRef(new Map()) // 글 키 → Promise<조각> (받는 중인 것도 다시 요청하지 않는다. 실패하면 지운다)
  const voiceToken = useRef(0) // 누를 때마다 바뀐다: 받는 사이 다른 걸 누르거나 멈추면 앞의 음성은 재생하지 않는다
  const mockNoted = useRef(false)
  const player = () => playerRef.current || (playerRef.current = createVoicePlayer())
  const stopVoice = useCallback(() => {
    voiceToken.current += 1
    if (playerRef.current) playerRef.current.stop()
    setVoicePlaying(null)
    setVoicePaused(null)
    setVoiceLoading(null)
  }, [])
  useEffect(() => () => { // 화면을 떠나면 소리를 끈다
    if (playerRef.current) playerRef.current.stop()
  }, [])

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  const assistTarget = useRef(null) // 도우미 적용을 시작한 장면 번호
  const undoDraft = useRef(null) // {n, draft}: 되돌리기 응답의 고친 대본 (되돌리기가 끝나면 그 장면의 고친 대본으로 살린다)

  // 다시 만드는 동안은 아래 진행 문구를 보며 기다리므로, 끝나거나 막히면 결과가 화면 밖일 수 있다: 새로 뜬 것으로 스크롤한다.
  // 도우미 반영(되돌리기) 안내 → 페이지 맨 위 ("대본 수정" 제목부터 안내·영상까지), 오류 문구·빨간 검사 결과 → 그 자리로.
  // 다른 화면으로 나갔으면 이 화면이 없어 아무 일도 없고, 도우미가 바꾼 장면과 다른 장면을 보고 있으면 올리지 않는다
  const errorRef = useRef(null)
  const checksRef = useRef(null)
  useEffect(() => {
    if (isTopNotice(notice) && (assistTarget.current === null || assistTarget.current === sel) && window.scrollY > 0) scrollPage(0)
  }, [notice]) // eslint-disable-line react-hooks/exhaustive-deps -- 안내가 새로 뜰 때만
  useEffect(() => {
    if (actionError) reveal(errorRef.current, 'center')
  }, [actionError])
  useEffect(() => { // 도우미로 사진을 넣었다는 안내도 영상 바로 위라 맨 위로 올린다
    if (photoNotice !== null && window.scrollY > 0) scrollPage(0)
  }, [photoNotice])
  useEffect(() => {
    if (check && check.result && check.result.changed && !check.result.ok) reveal(checksRef.current, 'start')
  }, [check])
  const [flash, setFlash] = useState(null)
  const scenes = data ? data.scenes : []
  const scene = scenes.find((s) => s.n === sel) || scenes[0] || null
  const limits = (data && data.limits) || DEFAULT_LIMITS
  const items = scene ? scene.items : []

  const showScene = useCallback((s) => {
    stopVoice()
    setSel(s.n)
    setParts(splitScript(draftsRef.current[s.n] ?? s.script, s.items.length, noCueDrafts.current[s.n] ?? s.no_cue ?? []))
    setCheck(null)
    setWholeError('')
    setPicked(null)
    setLive(null)
  }, [stopVoice])

  // 처음 열 때와 다시 만들기가 끝났을 때: 대본·영상·기록을 새로 읽는다 (keepScene: 보던 씬을 유지)
  const load = useCallback((keepScene) => Promise.all([getScenes(jobId), getEditState(jobId), getPronunciation(jobId).catch(() => null), getStalePronunciation(jobId).catch(() => null)])
    .then(([d, edit, p, st]) => {
      if (!alive.current) return
      setData(d)
      setPron(p)
      setStaleRes(st)
      setLoadError('')
      const s = d.scenes.find((x) => x.n === keepScene) || d.scenes[0]
      if (s) showScene(s)
      if (s && assistTarget.current === s.n) { // 도우미가 바꾼 장면: 목록에서 잠깐 강조한다
        assistTarget.current = null
        setFlash(s.n)
        setTimeout(() => alive.current && setFlash(null), 4000)
      }
      // 열었을 때 이미 다시 만드는 중이면 끝날 때까지 잠그고 기다린다 (끝나면 결과로 돌아가지 않고 새로 읽는다)
      if (edit && edit.state === 'running') setRebuilding({ scene: edit.scene, startedAt: Date.now(), queue: [], done: 0, total: 1, finish: false })
    })
    .catch((e) => alive.current && setLoadError(errorText(e.code))), [jobId, showScene])

  useEffect(() => { load(null) }, [load])

  // 영상·미리보기·자막 주소만 새로 받는다 (로그인이 켜진 서버의 서명 주소는 1시간 뒤 만료된다). 장면·고쳐 둔 것은 그대로.
  // 같은 영상이면 VideoPlayer 가 <video> 를 새로 만들지 않고 주소만 바꿔 재생 위치를 이어 간다. 실패하면 다음 기회에 (오류 표시는 그대로)
  const refreshUrls = useCallback(() => getScenes(jobId)
    .then((fresh) => { if (alive.current) setData((d) => withFreshLectures(d, fresh)) })
    .catch(() => {}), [jobId])
  // 화면을 열어 두는 동안: 만료되기 전에 주기적으로 (결과 화면의 App 과 같은 간격). 서명이 없는 주소(로그인이 꺼진 서버)는 받지 않는다
  const rebuildingRef = useRef(false) // 다시 만드는 중에는 주소를 새로 받지 않는다 (끝나면 load 가 새로 읽는다)
  rebuildingRef.current = Boolean(rebuilding)
  const signed = Boolean(data && (data.lectures || []).some((l) => urlExpiry(l.video_url) !== null))
  useEffect(() => {
    if (!signed) return undefined
    const timer = setInterval(() => { if (!rebuildingRef.current) refreshUrls() }, URL_REFRESH_MS)
    return () => clearInterval(timer)
  }, [signed, refreshUrls])
  // 재생바 미리보기 그림: 영상이 완성된 직후·장면을 다시 만든 직후에 열면 서버가 아직 만드는 중이다 (강의의 preview_pending).
  // 그동안 몇 초마다 주소만 새로 받아 그림이 생기면 바로 보이게 한다 (결과 화면 App 과 같은 간격·상한). 예전에는 새로고침해야 보였다
  const waitPreview = Boolean(data && previewPending(data.lectures))
  useEffect(() => {
    if (!waitPreview) return undefined
    const since = Date.now()
    const timer = setInterval(() => {
      if (Date.now() - since > PREVIEW_WAIT_MS) clearInterval(timer)
      else if (!rebuildingRef.current) refreshUrls()
    }, PREVIEW_POLL_MS)
    return () => clearInterval(timer)
  }, [waitPreview, refreshUrls])
  const checkPron = useCallback((entries) => checkPronunciation(jobId, entries, true), [jobId]) // 발음 교정의 [검사] (입력마다 새로 만들지 않게)

  // 다시 만드는 진행: 작업 상태의 edit 필드를 폴링한다 (작업 전체 state 도 running 이 되므로 App 은 끝난 뒤에 새로 읽는다)
  useEffect(() => {
    if (!rebuilding) return undefined
    let stopped = false
    // 낡은 씬 한 묶음을 다시 만들기 시작하고 진행을 이어 본다
    const startStaleBatch = (batch, more, base) => rebuildStalePronunciation(jobId, batch)
      .then(() => alive.current && setRebuilding({ ...base, kind: 'stale', scene: null, scenes: batch, queue: [], staleBatches: more, startedAt: Date.now(), done: base.kind === 'stale' ? base.done + 1 : base.done }))
      .catch((e) => {
        if (!alive.current) return
        setRebuilding(null)
        setActionError(`읽는 법을 바꾼 장면을 다시 만들지 못했어요 (${errorText(e.code, e.exceeded)})`)
        savedRef.current()
        load(base.keep ?? base.scene ?? null)
      })
    const tick = () => {
      setNowMs(Date.now())
      getEditState(jobId)
        .then((edit) => {
          if (stopped || !alive.current) return
          if (edit && edit.state === 'running') return
          stopped = true
          if (rebuilding.kind === 'stale') { // 저장만 해 둔 읽는 법을 아직 안 만든 씬에 반영하는 중: 묶음마다 한 번씩, 다 끝나면 마무리
            if (edit && edit.state === 'failed') {
              setRebuilding(null)
              setActionError(`읽는 법을 바꾼 장면을 다시 만들지 못했어요. 영상은 그대로예요 (${errorText(edit.error)})`)
              savedRef.current()
              load(rebuilding.keep)
              return
            }
            const [b, ...more] = rebuilding.staleBatches
            if (b) return startStaleBatch(b, more, rebuilding)
            setRebuilding(null)
            savedRef.current()
            if (rebuilding.finish) finishDoneRef.current()
            else {
              setNotice('읽는 법을 바꿨어요. 반영된 영상을 들어 보세요')
              load(rebuilding.keep)
            }
            return
          }
          if (rebuilding.kind === 'assist') { // 도우미가 바꾼 장면 하나 (다른 장면의 고친 대본은 그대로 둔다)
            setRebuilding(null)
            const failed = Boolean(edit && edit.state === 'failed')
            // 적용 성공: 바탕이 된 고친 대본을 지운다 (도우미 결과가 대신한다). 되돌리기 성공: 그때 고쳤던 대본을 다시 살린다. 실패: 그대로.
            // load 보다 먼저 바꿔야 showScene 이 그 장면을 옛 고친 대본으로 가리지 않는다
            const next = draftsAfterAssist(draftsRef.current, rebuilding.scene, { ok: !failed, undo: rebuilding.undo, base: rebuilding.base, restore: rebuilding.restore })
            const restored = Boolean(rebuilding.undo && next !== draftsRef.current)
            if (next !== draftsRef.current) {
              draftsRef.current = next
              setDrafts(next)
            }
            if (failed) setActionError(`${rebuilding.undo ? '이전 모습으로 되돌리지 못했어요' : '도우미가 바꾼 내용을 만들지 못했어요'}. 영상은 그대로예요 (${errorText(edit.error)})`)
            else if (rebuilding.photo) setPhotoNotice(rebuilding.scene) // 사진을 넣었다: "사진 위치 바꾸기" 안내 (도우미 끝 안내 대신)
            else setNotice(rebuilding.undo ? (restored ? ASSIST_UNDO_DRAFT_NOTICE : ASSIST_UNDO_NOTICE) : ASSIST_DONE_NOTICE)
            if (!failed) { // 도우미가 장면을 바꿨다: 그 장면의 적용해 둔 배치·화면 글은 버린다
              setLayoutDrafts((d) => { const { [rebuilding.scene]: _gone, ...rest } = d; return rest })
              setTextDrafts((d) => { const { [rebuilding.scene]: _gone, ...rest } = d; return rest })
            }
            savedRef.current()
            load(rebuilding.scene)
            return
          }
          if (rebuilding.kind === 'glossary') { // 읽는 법 바꾸기: 그 낱말이 든 씬들을 서버가 한 번에 다시 만들었다
            setRebuilding(null)
            if (edit && edit.state === 'failed') setActionError(`읽는 법을 바꾼 장면을 다시 만들지 못했어요. 영상과 읽는 법은 그대로예요 (${errorText(edit.error)})`)
            else setNotice('읽는 법을 바꿨어요. 반영된 영상을 들어 보세요')
            savedRef.current()
            load(rebuilding.keep)
            return
          }
          if (edit && edit.state === 'failed') {
            setRebuilding(null)
            setActionError(`장면 ${rebuilding.scene}${eulReul(rebuilding.scene)} 다시 만들지 못했어요. 남은 장면도 멈췄어요. 고친 대본은 그대로 있어요 (${errorText(edit.error)})`)
            savedRef.current()
            load(rebuilding.scene)
            return
          }
          // 이 씬은 끝났다: 고쳐 둔 대본에서 빼고 다음 씬으로
          const left = { ...draftsRef.current }
          delete left[rebuilding.scene]
          draftsRef.current = left
          setDrafts(left)
          setTextDrafts((d) => { const { [rebuilding.scene]: _made, ...rest } = d; return rest }) // 만든 장면의 화면 글은 이제 서버에 있다
          const [next, ...rest] = rebuilding.queue
          if (!next && (rebuilding.staleBatches || []).length) { // 고친 씬을 다 만들었다: 이어서 낡은 씬
            const [b, ...more] = rebuilding.staleBatches
            return startStaleBatch(b, more, { ...rebuilding, done: rebuilding.done + 1 })
          }
          if (!next) {
            setRebuilding(null)
            savedRef.current()
            if (rebuilding.finish) finishDoneRef.current()
            else load(rebuilding.scene)
            return
          }
          // 앞 장면이 막 끝난 틈에 서버가 아직 작업 중으로 보면 edit_busy: 잠깐 기다려 다시 시도한다 (처음 누른 장면은 재시도 없이 바로 보여 준다)
          retryOnBusy(() => editScene(jobId, next.n, next.script, next.subtitle, next.no_cue, next.placement, next.screen), { shouldStop: () => !alive.current })
            .then(() => alive.current && setRebuilding({ ...rebuilding, scene: next.n, startedAt: Date.now(), queue: rest, done: rebuilding.done + 1 }))
            .catch((e) => {
              if (!alive.current) return
              setRebuilding(null)
              setActionError(`장면 ${next.n}${eulReul(next.n)} 다시 만들지 못했어요. 고친 대본은 그대로 있어요 (${errorText(e.code)})`)
              savedRef.current()
              load(next.n)
            })
        })
        .catch(() => {}) // 일시적인 네트워크 오류는 다음 주기에 다시 시도한다
    }
    const timer = setInterval(tick, POLL_MS)
    const clock = setInterval(() => setNowMs(Date.now()), 1000)
    const offVisible = onPageVisible(tick) // 창을 내린 동안 늦춰진 타이머 대신 다시 보이면 바로 묻는다 (tick 이 시계도 맞춘다)
    return () => {
      stopped = true
      clearInterval(timer)
      clearInterval(clock)
      offVisible()
    }
  }, [rebuilding, jobId, load])

  // 영상을 고른 씬(또는 칸이 가리키는 강조 순간)으로 옮긴다. 메타데이터를 읽기 전이면 읽은 뒤에 옮긴다
  const seek = useCallback((t) => {
    const v = videoRef.current
    if (!v) return
    if (v.readyState >= 1) v.currentTime = t
    else v.addEventListener('loadedmetadata', () => { v.currentTime = t }, { once: true })
  }, [])
  useEffect(() => {
    if (!scene) return
    if (keepPlaying.current) {
      keepPlaying.current = false
      playOnSeek.current = false
      return
    }
    seek(scene.start_sec)
    if (playOnSeek.current && videoRef.current) videoRef.current.play().catch(() => {})
    playOnSeek.current = false
  }, [scene, seek])

  // 불러오기 실패·고칠 수 없는 영상: 로딩 실패 화면과 같은 모양
  // (흐린 영상 제목, 흰 상자에 ⚠ + 무슨 일인지, 아래 빨간 줄에 이유·할 일, 오른쪽 아래 버튼)
  const stop = (what, why, buttons) => (
    <section className="panel progress-panel" aria-labelledby="scene-edit-title">
      <h2 id="scene-edit-title" className="panel-title progress-title-failed">{title || '대본 수정'}</h2>
      <div className="progress-now is-failed">
        <p className="progress-doing progress-failed" role="alert">
          <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true" focusable="false"
            fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 3.5L2.5 20h19L12 3.5zM12 10v4.5M12 17.2v.1" />
          </svg>
          {what}
        </p>
      </div>
      <p className="error-text">{why}</p>
      <p className="actions progress-retry">{buttons}</p>
    </section>
  )
  if (loadError) {
    return stop(loadError, '잠시 뒤 다시 시도해 주세요.', ( // 흰 상자에 이유 그대로 (서버에 연결할 수 없어요 등)
      <button type="button" className="primary" onClick={() => load(sel)}>다시 시도</button>
    ))
  }
  if (!data) return <p className="muted" role="status">대본을 불러오는 중…</p>
  if (!data.editable || !scene) {
    return stop('대본을 고칠 수 없어요', data.editable ? '고칠 장면이 없어요.' : `${reasonText(data.reason)}.`, (
      <button type="button" className="primary" onClick={onClose}>돌아가기</button>
    ))
  }

  const stats = draftStats(parts, scene, limits)
  const text = stats.text
  const dirty = text !== scene.script
  const busy = Boolean(rebuilding)
  const checkFresh = check && check.text === text
  const lecture = data.lectures.find((l) => l.n === scene.lecture) || data.lectures[0]
  const enKey = lecture ? `${lecture.n}:${lecture.video_version || ''}` : ''
  const enSub = subLang === 'en' ? enSubs[enKey] : null
  // [English]: 이 강의의 영어 자막을 받는다 (서버가 처음 한 번 번역하고 저장한다. 대본이 바뀌어 한국어 자막이 바뀌면 다시 번역)
  async function chooseLang(next) {
    setEnError('')
    if (next !== 'en') { setSubLang('ko'); return }
    if (!lecture) return
    if (enSubs[enKey]) { setSubLang('en'); return }
    setEnBusy(true)
    try {
      const r = await translateLecture(jobId, lecture.n, 'en')
      setEnSubs((m) => ({ ...m, [enKey]: { cues: r.cues, srtUrl: r.srt_url } }))
      setSubLang('en')
    } catch (e) {
      setEnError(errorText(e.code))
    } finally {
      setEnBusy(false)
    }
  }
  const total = data.lectures.reduce((sum, l) => sum + (l.duration_sec || 0), 0)
  const ranges = sceneRanges(scenes)
  const version = data.edits ? data.edits.history.length : 0 // 다시 만든 뒤 같은 주소의 예전 영상을 쓰지 않게
  // <video key>: 경로 + 서버의 영상 버전(파일 수정 시각) + 수정 횟수. 서명 주소만 바뀌면 그대로라 <video> 를 새로 만들지 않는다
  const videoKey = lecture ? `${videoKeyOf(lecture.video_url, lecture.video_version)}#${version}` : ''
  // 따라 읽기는 지금 대본(고친 내용 포함)으로. 저장된 대본에 없는 문장은 "수정됨" (아직 음성에 반영 안 됨)
  const timeline = sentenceTimeline(text, scene.duration_sec, scene.cues)
  const baseTimeline = sentenceTimeline(scene.script, scene.duration_sec, scene.cues)
  const editedSet = dirty ? new Set(baseTimeline.map((l) => l.raw)) : null
  const origins = baseLines(timeline, baseTimeline)
  // 누른 줄 시작 시각이 앞 줄과 같거나 소수점 오차로 조금 앞이면 앞 줄이 강조되던 문제: 누른 줄을 그대로 쓴다
  const current = picked && picked.i < timeline.length && Math.abs(playT - picked.t) < 0.3
    ? picked.i
    : sentenceAt(timeline, Math.max(playT - scene.start_sec, playT >= scene.start_sec - 0.5 ? 0 : -1) + 0.001) // 다음 씬으로 막 넘어온 순간(씬 시작 0.5초 전까지)에도 첫 대사를 강조

  // 입력하는 대로 반영: 줄을 고치는 중이면 그 글을 넣은 대본 (완료 전, 강조 표시가 깨진 입력이면 지금 대본).
  // 따라 읽기 줄 번호는 완료한 대본(timeline) 그대로 두고, 전체 대본·씬 카드·저장 안 됨 판정만 이 대본을 쓴다
  const liveLine = live && !busy ? timeline[live.i] : null
  const shownText = liveLine ? liveScript(text, liveLine, live.value) : text

  // 고쳐 둔 씬 전체 (지금 씬은 parts 와 입력 중인 글에서): {씬 번호: 대본}
  const withDraft = (map, n, script) => {
    const out = { ...map }
    if (script === null) delete out[n]
    else out[n] = script
    return out
  }
  const allDrafts = withDraft(drafts, scene.n, shownText !== scene.script ? shownText : null)
  // 자막 크기 (자막을 화면에 넣은 영상만 서버가 장면마다 subtitle 을 보낸다. 없으면 컨트롤·미리보기 없이 지금 화면 그대로)
  const sizeChanges = changedSizes(scenes, sizeDrafts) // 저장 전 크기 {씬 번호: %}
  const sizeEnabled = scenes.some((s) => sizeRange(s))
  const sceneRange = sizeRange(scene)
  const sceneSize = draftSize(scene, sizeDrafts)
  // 화면 배치: [적용]해 두고 아직 만들지 않은 것 {씬 번호: 배치|null}. 편집 화면이 열려 있으면 장면 목록·[이대로 만들기]·도우미를 잠근다
  const layoutChanges = changedLayouts(scenes, layoutDrafts)
  const textChanges = Object.fromEntries(Object.entries(textDrafts).filter(([, v]) => v)) // {씬 번호: 바뀐 화면 글 칸}
  const titleOf = (s) => (textChanges[s.n] && textChanges[s.n].title) || s.title // 제목을 고쳤으면 목록·장면 제목도 고친 글로
  const editingLayout = Boolean(layoutOpen)
  const layoutBlocked = layoutBlockedReason(scene) || (busy || checking ? '다시 만드는 중에는 화면 배치를 바꿀 수 없어요' : null)
  function openLayout(pick = null) {
    if (layoutBlocked) return
    if (videoRef.current) videoRef.current.pause()
    stopVoice()
    setSizeOpen(false)
    setPhotoNotice(null)
    setLayoutOpen({ pick })
  }
  // 화면 배치를 닫으면 숨겨 두었던 영상이 다시 보인다: 그사이 주소가 만료됐(거나 곧 만료되)면 새 주소로 바꾼다
  function refreshIfExpired() {
    if (lecture && expiresSoon(lecture.video_url)) refreshUrls()
  }
  function applyLayout(placement, texts) {
    refreshIfExpired()
    const n = scene.n
    setLayoutDrafts((d) => ({ ...d, [n]: placement }))
    setTextDrafts((d) => { const { [n]: _old, ...rest } = d; return texts ? { ...rest, [n]: texts } : rest })
    setLayoutOpen(null)
    showToast(samePlacement(placement, scene.placement) && !texts
      ? `장면 ${n}${eunNeun(n)} 지금 영상과 같은 모습이에요`
      : `장면 ${n}에 적용했어요. [이대로 만들기]를 누르면 이 장면만 다시 만들어요${texts ? '. 화면 글만 바뀌고 대본(목소리)은 그대로예요' : ''}`)
  }
  function closeLayout(discarded) {
    refreshIfExpired()
    setLayoutOpen(null)
    if (discarded) showToast('적용하지 않은 것은 버렸어요')
  }

  // 일부러 뺀 강조: 지금 장면 (저장 전 고친 것 또는 서버가 준 것)과 강조 빼기 규칙 (free | warn | blocked, 서버 cue_remove)
  const noCueOf = (s) => noCueDrafts.current[s.n] ?? s.no_cue ?? []
  const markOpts = () => ({ noCue: noCueOf(scene), removable: scene.cue_remove || 'blocked' })
  // 고친 대본을 칸에 넣는다. removed: 이번에 뺀 강조 (확인창에서 [강조 빼기]를 고른 것)
  function applyScript(script, removed = []) {
    const noCue = nextNoCue(noCueOf(scene), removed, script)
    noCueDrafts.current = { ...noCueDrafts.current, [scene.n]: noCue }
    setParts(splitScript(script, items.length, noCue))
  }
  // 강조 표시가 줄었을 때: "③ 강조를 뺄까요?" [강조 빼기]면 true, [되돌리기]면 false (고친 글을 버린다)
  async function confirmRemove(removed) {
    removing.current = true
    try {
      return await askConfirm({
        title: removeCueTitle(removed),
        text: scene.cue_remove === 'warn'
          ? '그 항목은 말할 때 강조되지 않아요. 이 화면은 강조가 빠지면 그 항목에 단계·확인 표시가 붙지 않을 수 있어요.'
          : '그 항목은 말할 때 강조되지 않아요. 저장하면 다시 만들어도 강조 없이 나와요.',
        confirmLabel: '강조 빼기', cancelLabel: '되돌리기',
      })
    } finally {
      removing.current = false
    }
  }
  // 줄에서 바로 고치기: 그 문장만 바꿔 칸에도 반영한다. 강조 표시가 깨지면 오류 문구, 강조가 줄면 확인창 뒤에 반영
  function editLine(line, value) {
    const res = replaceSentence(text, line, value, markOpts())
    if (res.error) return res.error
    if (res.removed) {
      const n = scene.n
      confirmRemove(res.removed).then((ok) => {
        if (!ok || !alive.current || sel !== n) return
        applyScript(res.script, res.removed)
        setNotice('')
        setActionError('')
      })
      return null
    }
    lineScript.current = res.script
    applyScript(res.script)
    setNotice('')
    setActionError('')
    return null
  }
  // 고친 줄의 스피커 상태와 듣기 (줄 id: 문장 글)
  const voiceId = (line) => `say:${voiceKey(line.text)}`
  const speakerOf = (line) => speakerState({ id: voiceId(line), loading: voiceLoading, playing: voicePlaying, paused: voicePaused })
  // 고친 문장의 새 음성 조각 (씬 n 의 문장 글). mock 작업이면 조각에 mock 표시
  function newVoiceClip(n, text) {
    const key = voiceKey(text)
    let p = newVoices.current.get(key)
    if (!p) {
      p = speakSentence(jobId, n, key).then(async (res) => (res.speech !== undefined
        ? speechClip(res.speech)
        : { ...wholeClip(await player().decode(res.bytes)), mock: res.mode === 'mock' }))
      p.catch(() => newVoices.current.delete(key)) // 실패하면 다음에 다시 받는다
      newVoices.current.set(key, p)
    }
    return p
  }
  // 누르면: 재생 중이면 일시정지, 일시정지면 이어서, 받는 중이면 멈춤, 아니면 (앞의 재생을 버리고) 처음부터
  async function speakLine(line) {
    const id = voiceId(line)
    if (voicePlaying === id) {
      if (player().pause()) {
        setVoicePlaying(null)
        setVoicePaused(id)
      }
      return
    }
    if (voicePaused === id) {
      if (player().resume()) {
        setVoicePaused(null)
        setVoicePlaying(id)
      }
      return
    }
    if (voiceLoading === id) {
      stopVoice()
      return
    }
    stopVoice()
    const token = voiceToken.current
    player().prime() // 누른 순간에 오디오를 깨워 둔다 (받은 뒤 재생하면 브라우저가 막을 수 있다)
    setActionError('')
    setVoiceLoading(id)
    let clip
    try {
      clip = await newVoiceClip(scene.n, line.text)
    } catch (e) {
      if (alive.current && voiceToken.current === token) {
        setVoiceLoading(null)
        setActionError(errorText(e.code, e.exceeded))
      }
      return
    }
    if (!alive.current || voiceToken.current !== token) return
    setVoiceLoading(null)
    if (clip.mock && !mockNoted.current) {
      mockNoted.current = true
      setNotice('시험용 영상이라 미리듣기는 소리 없이 길이만 재생돼요')
    }
    if (videoRef.current) videoRef.current.pause()
    setVoicePlaying(id)
    player().play([clip], {
      onDone: (ok) => {
        if (voiceToken.current !== token) return
        setVoicePlaying(null)
        setVoicePaused(null)
        if (!ok) setActionError('소리를 재생하지 못했어요')
      },
    })
  }

  // 줄을 고치기 시작하면: 그 문장을 누른 것처럼 영상을 그 문장으로 옮기되 멈춰 둔다 (따라 읽기 줄도 같이 멈춘다)
  function startLineEdit(line, i) {
    stopVoice()
    setPicked({ i, t: scene.start_sec + line.start })
    setPlayT(scene.start_sec + line.start) // 강조를 바로 이 줄로 옮긴다 (영상 seeked 를 기다리지 않는다)
    seek(scene.start_sec + line.start)
    const v = videoRef.current
    if (v) v.pause()
  }
  // 따라 읽기에서 문장을 누르면: 그 문장부터 재생하고, 그 문장이 든 칸을 표시한다 (페이지는 움직이지 않는다)
  function pickLine(line, i) {
    stopVoice()
    setPicked({ i, t: scene.start_sec + line.start })
    setPlayT(scene.start_sec + line.start)
    seek(scene.start_sec + line.start)
    const v = videoRef.current
    if (v) v.play().catch(() => {})
  }

  // 전체 대본 칸: 강조 표시가 깨지는 입력은 받지 않고 오류 문구만 보여 준다
  function editWhole(value) {
    const res = replaceWholeScript(text, value, markOpts())
    if (res.error) {
      setWholeError(res.error)
      return
    }
    if (res.removed) { // 강조 표시가 줄었다: 확인창에서 [강조 빼기]를 고를 때만 반영 ([되돌리기]면 칸은 그대로)
      confirmRemove(res.removed).then((ok) => {
        if (!ok || !alive.current) return
        applyScript(res.script, res.removed)
        setWholeError('')
      })
      return
    }
    applyScript(res.script)
    setWholeError('')
    setNotice('')
    setActionError('')
  }

  // 고치던 줄을 완료하고 지금 씬의 고친 대본까지 넣은 drafts 를 돌려준다. 줄을 완료할 수 없으면 null
  function saveDrafts() {
    lineScript.current = null
    if (!finishRef.current()) return null
    if (removing.current) return null // 강조 빼기 확인창에서 고른 뒤에 저장한다
    const now = lineScript.current ?? text
    const next = withDraft(drafts, scene.n, now !== scene.script ? now : null)
    draftsRef.current = next
    setDrafts(next)
    return next
  }

  // 다른 씬으로: 고친 대본은 drafts 에 남겨 두고 옮긴다 (그 씬을 처음부터 재생)
  // 옮겼으면 true (재생하다 씬 끝에서 다음 씬으로 넘어갈 때 쓴다)
  // play: 옮긴 뒤 재생할지 (장면 목록을 누르면 재생, 도우미 창에서 장면을 고르면 멈춘 채로)
  function go(target, play = true) {
    if (busy || checking || target === scene.n) return false
    if (!saveDrafts()) return false
    setNotice('')
    setActionError('')
    setPhotoNotice(null)
    playOnSeek.current = play
    showScene(scenes.find((s) => s.n === target))
    return true
  }

  // 재생바를 놓거나 10초·5초 건너뛰기로 다른 장면 구간에 들어가면 그 장면으로 (장면 목록·도우미도 따라간다).
  // 장면 목록을 누를 때와 달리 그 장면 처음으로 되돌리지 않고 옮긴 위치·재생 상태를 그대로 둔다. 바꿀 수 없으면(만드는 중 등) 위치만 옮긴 채로
  // 장면 경계는 재생하다 다음 장면으로 넘어가는 자리(끝 SCENE_END_EARLY 앞)와 같게: 그 뒤에 놓이면 다음 장면 (넘어가는 순간을 놓치지 않게)
  function follow(t) {
    const at = scenes.filter((s) => s.lecture === scene.lecture && s.start_sec - SCENE_END_EARLY <= t).pop()
    if (!at || at.n === scene.n) return
    keepPlaying.current = true
    if (!go(at.n, false)) keepPlaying.current = false
  }

  // [이대로 만들기]: 고친 씬이 없으면 바로 최종 영상 화면으로 가고, 있으면 모두 검사해서 다 통과할 때만 차례로 다시 만든다 (진행은 폴링이 이어 간다)
  async function makeAsIs() {
    if (busy || checking) return
    stopVoice()
    const all = saveDrafts()
    if (!all) return
    // no_cue: 그 장면에서 일부러 뺀 강조 (저장된 것 + 이번에 뺀 것 중 대본에 다시 나오지 않는 것)
    const pending = Object.entries(all).map(([n, script]) => {
      const s = scenes.find((x) => x.n === Number(n))
      return { n: Number(n), script, no_cue: nextNoCue(noCueDrafts.current[n] ?? (s && s.no_cue) ?? [], [], script) }
    }).sort((a, b) => a.n - b.n)
    // 화면 배치: 가짜 모드는 서버에 보내지 않는다 (편집 화면은 써 볼 수 있고 [이대로 만들기]만 막는다)
    const layouts = isSceneEditFake() ? {} : layoutChanges
    const screens = isSceneEditFake() ? {} : textChanges
    if (isSceneEditFake() && (Object.keys(layoutChanges).length || Object.keys(textChanges).length)) {
      showToast('가짜 모드라 화면 배치·화면 글은 만들지 않아요')
      if (!pending.length && !Object.keys(sizeChanges).length) return
    }
    if (!pending.length && !Object.keys(sizeChanges).length && !Object.keys(layouts).length && !Object.keys(screens).length) {
      if (plan.scenes.length) rebuildStaleNow(true) // 저장만 해 둔 읽는 법이 남아 있으면 반영한 뒤 끝낸다 (고친 대본이 없을 때)
      else onFinish()
      return
    }
    setChecking(true)
    setActionError('')
    setNotice('')
    try {
      // 발음 교정에 적어 두고 아직 저장 안 한 줄이 있으면 먼저 저장한다 (저장만, 음성은 안 부른다): 고친 씬이 새 읽는 법으로 만들어지고 검사도 그 기준이다
      const rows = pronRows.current
      if (rows.entries) {
        const checked = await checkPronunciation(jobId, rows.entries)
        if (!alive.current) return
        if (!checked.ok) {
          setActionError('발음 교정에 적은 읽는 법을 확인해 주세요')
          return
        }
        await savePronunciation(jobId, rows.entries, false, false)
        if (rows.account && Object.keys(rows.account).length) {
          await saveGlossary(rows.account).catch((e) => alive.current && setActionError(`읽는 법은 저장했지만 용어 사전 저장은 못 했어요 (${errorText(e.code)})`))
        }
        if (!alive.current) return
        pronRows.current = { entries: null, account: null }
        setResetToken((t) => t + 1)
        getPronunciation(jobId).then((p) => alive.current && setPron(p)).catch(() => {})
      }
      const results = await Promise.all(pending.map((p) => checkScene(jobId, p.n, p.script, p.no_cue)))
      if (!alive.current) return
      const failed = pending.filter((p, k) => results[k].changed && !results[k].ok)
      if (failed.length) {
        // 막힌 첫 씬을 보여 주고 빨간 항목을 띄운다
        const first = failed[0]
        if (first.n !== scene.n) showScene(scenes.find((s) => s.n === first.n))
        setCheck({ text: first.script, result: results[pending.indexOf(first)] })
        if (failed.length > 1) setActionError(`장면 ${failed.map((p) => p.n).join(', ')}에 고칠 곳이 있어요`)
        return
      }
      const blocked = results.map((r) => r.changed && r.tts && editLimitText(r.tts.exceeded)).find(Boolean) // 진짜 음성 영상: 한도 때문에 호출 전에 막힌 씬
      if (blocked) {
        setActionError(blocked)
        return
      }
      const queue = mergeScreens(mergeLayouts(mergeEdits(pending.filter((p, k) => results[k].changed), sizeChanges), layouts), screens) // 크기·배치·화면 글만 바뀐 씬도 넣는다
      if (!queue.length) {
        if (plan.scenes.length) rebuildStaleNow(true)
        else onFinish()
        return
      }
      // 낡은 씬(저장만 해 둔 읽는 법)을 함께 다시 만들면 수정 횟수·글자가 더 든다: 시작하기 전에 합쳐서 한도를 보고, 나눠 만들면 사용자가 확정한다
      const newChars = results.reduce((sum, r) => sum + (r.changed && r.tts && r.tts.new_chars ? r.tts.new_chars : 0), 0)
      const sres = await getStalePronunciation(jobId, newChars, queue.length).catch(() => null)
      if (!alive.current) return
      const fresh = stalePlan(sres)
      setStaleRes(sres)
      // 읽는 법이 바뀌는 장면은 묻지 않고 늘 함께 다시 만든다. 진짜 음성 영상에서 한도(글자·수정 횟수)가 모자라면 그 장면만 빼고 고친 장면은 만든다
      const withStale = fresh.scenes.length > 0 && !fresh.exceeded.length && !editsShortText(queue.length, fresh, true)
      const limit = editsShortText(queue.length, fresh, false)
      if (limit) {
        setActionError(limit)
        return
      }
      if (fresh.scenes.length > 0 && !withStale) setNotice('한도 때문에 읽는 법이 바뀌는 장면은 이번에 빼고 고친 장면만 만들어요. 나중에 발음 교정의 [지금 다시 만들기]로 만들 수 있어요')
      const ask = splitConfirmText(queue.length, fresh, withStale, newChars)
      if (ask && !(await askConfirm({ title: '여러 번에 나눠 만들어요', text: ask.replace(/ 시작할까요\?$/, ''), confirmLabel: '시작하기' }))) return
      if (!alive.current) return
      const [head, ...rest] = queue
      await editScene(jobId, head.n, head.script, head.subtitle, head.no_cue, head.placement, head.screen)
      if (!alive.current) return
      setCheck(null)
      setRebuilding({ scene: head.n, startedAt: Date.now(), queue: rest, done: 0, total: queue.length + (withStale ? fresh.batches.length : 0), finish: true, staleBatches: withStale ? fresh.batches : [] })
      setNowMs(Date.now())
    } catch (e) {
      if (!alive.current) return
      setActionError(errorText(e.code, e.exceeded)) // edit_busy 면 "이 영상을 다시 만드는 중이에요": 고친 대본은 그대로 두고 다시 누르게 한다
    } finally {
      if (alive.current) setChecking(false)
    }
  }

  // 줄 되돌리기·지우기: 고치던 줄이 있으면 먼저 완료하고, 바뀐 대본에서 그 문장을 다시 찾아 바꾼다
  function lineAction(i, raw, apply) {
    lineScript.current = null
    if (!finishRef.current()) return
    const now = lineScript.current ?? text
    const lines = sentenceTimeline(now, scene.duration_sec, scene.cues)
    const k = lines[i] && lines[i].raw === raw ? i : lines.findIndex((l) => l.raw === raw)
    const res = k >= 0 ? apply(now, lines, k) : null
    if (!res || res.error) return
    applyScript(res.script, res.removed || []) // 되돌리기로 뺐던 강조가 돌아오면 no_cue 에서 빠진다
    setCheck(null)
    setNotice('')
    setActionError('')
  }
  // 되돌리기: 저장된 대사로 / 지우기: 새로 생긴 문장을 뺀다
  const resetLine = (i, raw) => lineAction(i, raw, (now, lines, k) => {
    const base = baseLines(lines, baseTimeline)[k]
    return base === null ? null : replaceSentence(now, lines[k], base, markOpts())
  })
  const removeLine = (i, raw) => lineAction(i, raw, (now, lines, k) => removeSentence(now, lines[k]))

  // 발음 교정의 [저장]: 바뀌는 씬이 있으면 서버가 뒤에서 그 씬들을 다시 만들고 폴링이 끝을 본다. 오류 문구를 돌려준다 (없으면 null)
  const pendingDrafts = Object.keys(allDrafts).length > 0
  dirtyRef.current = pendingDrafts || Object.keys(sizeChanges).length > 0 || Object.keys(layoutChanges).length > 0 || Object.keys(textChanges).length > 0
  // accountEntries: 그중 회사(계정) 용어집에도 저장할 낱말들 (줄마다 "모든 영상" 체크). 이 영상 저장이 받아들여진 뒤에 저장한다
  async function savePron(entries, accountEntries = null) {
    setActionError('')
    setNotice('')
    try {
      // 고친 대본이 있으면 저장만 한다 (음성은 [이대로 만들기]가 고친 씬과 함께 새 읽는 법으로 만든다)
      const res = await savePronunciation(jobId, entries, false, !pendingDrafts)
      if (accountEntries && Object.keys(accountEntries).length) {
        try {
          await saveGlossary(accountEntries)
        } catch (e) {
          setActionError(`이 영상에는 적용했지만 용어 사전 저장은 못 했어요 (${errorText(e.code)})`)
        }
      }
      if (!alive.current) return null
      if (res.state === 'running') {
        setRebuilding({ kind: 'glossary', scenes: res.scenes, scene: null, keep: scene.n, startedAt: Date.now(), queue: [], done: 0, total: 1, finish: false })
        setNowMs(Date.now())
      } else {
        setNotice(pendingDrafts
          ? '읽는 법을 저장했어요. 고친 대본을 [이대로 만들기]로 만들 때 새 읽는 법이 적용돼요'
          : '읽는 법을 저장했어요. 지금 대본에는 그 낱말이 없어 다시 만들 장면은 없어요')
        getPronunciation(jobId).then((p) => alive.current && setPron(p)).catch(() => {})
        refreshStale()
      }
      return null
    } catch (e) {
      return errorText(e.code, e.exceeded)
    }
  }
  const refreshStale = () => getStalePronunciation(jobId).then((r) => alive.current && setStaleRes(r)).catch(() => {})
  const plan = stalePlan(staleRes)

  // 낡은 씬(저장만 해 둔 읽는 법)만 다시 만든다 (고친 대본이 없을 때: [지금 다시 만들기]와 [이대로 만들기]). 횟수·한도를 먼저 보고, 나눠 만들면 사용자가 확정한다
  async function rebuildStaleNow(finish) {
    setActionError('')
    setNotice('')
    try {
      const fresh = stalePlan(await getStalePronunciation(jobId, 0, 0))
      if (!alive.current) return
      setStaleRes({ stale: fresh.scenes, ...(fresh.chars === null ? {} : { tts: { new_chars: fresh.chars, batches: fresh.batches.map((x) => ({ scenes: x })), edits_used: fresh.used, edits_max: fresh.max, exceeded: fresh.exceeded } }) })
      if (!fresh.scenes.length) {
        if (finish) onFinish()
        return
      }
      const limit = fresh.exceeded.length ? editLimitText(fresh.exceeded) : editsShortText(0, fresh, true)
      if (limit) {
        setActionError(`읽는 법이 바뀌는 장면을 다시 만들 수 없어요. ${limit}`)
        return
      }
      const ask = splitConfirmText(0, fresh, true)
      if (ask && !(await askConfirm({ title: '여러 번에 나눠 만들어요', text: ask.replace(/ 시작할까요\?$/, ''), confirmLabel: '시작하기' }))) return
      if (!alive.current) return
      const [head, ...more] = fresh.batches
      await rebuildStalePronunciation(jobId, head)
      if (!alive.current) return
      setRebuilding({ kind: 'stale', scenes: head, scene: null, keep: scene.n, startedAt: Date.now(), queue: [], staleBatches: more, done: 0, total: fresh.batches.length, finish })
      setNowMs(Date.now())
    } catch (e) {
      if (alive.current) setActionError(errorText(e.code, e.exceeded))
    }
  }
  const unsureCount = pron ? unsureByScene(pron.unsure) : {}
  // 도우미 적용·되돌리기를 시작했다: 그 장면으로 이동해 다시 만드는 중을 보이고, 끝나면 그 장면을 잠깐 강조한다
  // 다른 장면으로 옮기기 전에 지금 장면의 입력 중인 글을 고친 대본에 남긴다 (장면 목록의 go 와 같다)
  function startAssistRebuild(n, undo, photo = false) {
    setActionError(''); setNotice('')
    const now = saveDrafts() || draftsRef.current
    const base = undo ? null : assistBase(now, n) // [적용]: 제안의 바탕 글 (AssistPanel 이 적용 직전에 지금 고친 대본과 같은지 확인했다)
    const pending = undoDraft.current
    undoDraft.current = null
    const restore = undo && pending && pending.n === n ? pending.draft : null
    assistTarget.current = n
    const t = scenes.find((x) => x.n === n)
    if (t && t.n !== scene.n) showScene(t)
    setPhotoNotice(null)
    setRebuilding({ kind: 'assist', undo, base, restore, photo, scene: n, scenes: [n], startedAt: Date.now(), queue: [], done: 0, total: 1, keep: n })
  }
  const rebuildingScene = (n) => Boolean(rebuilding && (rebuilding.scene === n || (rebuilding.scenes || []).includes(n)))

  const result = checkFresh ? check.result : null
  const notes = result ? slotNotes(parts, items) : []
  // 권장 범위를 벗어났을 때만 보이는 안내 (평소에는 숫자를 보여 주지 않는다)
  const { min, max, hardMax } = stats.range
  const delta = lengthDeltaSec(scene, stats.chars)
  const deltaText = delta > 0 ? ` · 지금 영상보다 약 ${formatDuration(delta)} 길어져요`
    : delta < 0 ? ` · 지금 영상보다 약 ${formatDuration(-delta)} 짧아져요` : ''
  // 두 배를 넘으면 만들 수 없으니 시간·권장 범위는 붙이지 않는다. 권장 범위를 벗어나면 글자 수는 다음 줄에 따로
  const lengthText = stats.lengthLevel === 'err'
    ? `${stats.chars}자예요. ${hardMax}자를 넘으면 만들 수 없어요`
    : `권장 길이보다 ${stats.chars > max ? '길어요' : '짧아요'}${deltaText}`
  const lengthSub = stats.lengthLevel === 'err' ? '' : `${stats.chars}자 (권장 ${min}~${max}자)`

  return (
    <section className="panel scene-edit" aria-labelledby="scene-edit-title">
      {leaving && (
        <ConfirmDialog
          title="수정한 내용이 사라져요" text="돌아가면 수정한 대본과 자막 크기, 화면 배치·화면 글이 모두 사라져요." confirmLabel="버리고 돌아가기" cancelLabel="계속 수정하기" primary="cancel"
          onCancel={() => setLeaving(false)} onConfirm={() => { setLeaving(false); onClose() }}
        />
      )}
      {confirmDialog}
      <div className="scene-edit-head">
        <div>
          <h2 id="scene-edit-title" className="panel-title">
            대본 수정{title && <span className="scene-edit-video-title"> · 「{title}」</span>}
          </h2>
          <p className="muted">장면 {scenes.length}개 · 총 {formatClock(total)}</p>
        </div>
        <div className="scene-edit-actions">
          {/* 이전 화면(결과)으로. 고친 대본·자막 크기가 남아 있으면 버릴지 묻는다. 다시 만드는 중에는 남은 씬이 멈추니 막는다 */}
          <button
            type="button" className="ghost scene-edit-back" disabled={busy || checking}
            title="이전 화면으로 돌아가기"
            onClick={() => {
              if (videoRef.current) videoRef.current.pause() // 돌아가기를 누르면 영상은 멈춘다 (확인 창이 떠 있는 동안 뒤에서 재생되지 않게)
              if (pendingDrafts || Object.keys(sizeChanges).length > 0 || Object.keys(layoutChanges).length > 0 || Object.keys(textChanges).length > 0 || editingLayout) setLeaving(true)
              else onClose()
            }}
          >
            <BackIcon />
            돌아가기
          </button>
          <button type="button" className="primary scene-edit-make" disabled={busy || checking || editingLayout} title={editingLayout ? '화면 배치를 적용하거나 닫은 뒤 만들 수 있어요' : undefined} onClick={makeAsIs}>
            {checking ? '수정한 곳이 있는지 확인 중…' : busy ? '다시 만드는 중…' : '이대로 만들기'}
          </button>
        </div>
      </div>

      <div className="scene-edit-body">
        {/* [✦ 도우미]: 오른쪽 칸 맨 위(장면 목록 위, 장면 제목과 같은 높이)에 목록 폭으로. 상자는 그 아래 목록 위로 떠서 열려 영상을 밀지 않는다.
            좁은 화면에서는 목록 바로 위 (styles.css .scene-edit-assist) */}
        <div className="scene-edit-assist">
        <AssistPanel
          jobId={jobId} scenes={scenes} currentN={scene.n} disabled={busy || checking || editingLayout}
          why={editingLayout ? '화면 배치를 적용하거나 닫은 뒤 쓸 수 있어요' : undefined}
          drafts={allDrafts} onPrepare={saveDrafts} onUndoDraft={(n, draft) => { undoDraft.current = { n, draft } }}
          noCueFor={(n, script) => { const s = scenes.find((x) => x.n === n); return nextNoCue(noCueDrafts.current[n] ?? (s && s.no_cue) ?? [], [], script) }}
          undoList={data.assist_undo}
          onApplied={(n, info) => startAssistRebuild(n, false, Boolean(info && info.photo))}
          onPickScene={(n) => { // 도우미 창에서 장면을 고르거나 요청 글에서 다른 장면을 말하면: 영상은 그 장면 처음에서 멈춘 채로, 장면 목록도 그 장면으로. 옮기지 못했으면 false
            if (videoRef.current) videoRef.current.pause()
            if (n === scene.n) { seek(scene.start_sec); return true }
            return go(n, false)
          }}
          onUndone={(n) => startAssistRebuild(n, true)}
        />
        </div>
        <ol className="scene-edit-list" aria-label="장면 목록">
          {scenes.map((s, i) => {
            const draft = allDrafts[s.n]
            const count = editedCount(draft, s.script) // 고친 문장 수 (서버에 저장된 대본과 비교한 아직 만들지 않은 수정)
            return (
            <li key={s.n}>
              <button type="button" className={flash === s.n ? 'is-flash' : undefined} aria-current={s.n === scene.n} disabled={busy || checking || (editingLayout && s.n !== scene.n)}
                title={editingLayout && s.n !== scene.n ? '화면 배치를 적용하거나 닫은 뒤 옮길 수 있어요' : undefined} onClick={() => go(s.n)}>
                <span className="scene-edit-n">{s.n}</span>
                <span className="scene-edit-name">{titleOf(s)}</span>
                <span className="scene-edit-tags">
                  <span className="muted">{ranges[i]}</span>
                  {rebuildingScene(s.n) && <span className="mark-tag is-busy">다시 만드는 중</span>}
                  {unsureCount[s.n] > 0 && <span className="mark-tag is-warn" title="읽는 법 확인이 필요한 낱말이 있어요">발음 확인</span>}
                  {count > 0
                    ? <span className="mark-tag is-added">문장 {count}개 고침</span>
                    : (draft !== undefined || s.edited) && <span className="mark-tag">수정됨</span>} {/* 대본을 고친 장면만. 자막 크기·위치는 저장했든 고르는 중이든 표시하지 않는다 ('모든 장면 적용'이면 전부 떠서 뜻이 없어진다) */}
                  {s.n in layoutChanges && <span className="mark-tag">배치 바꿈</span>} {/* [적용]해 두고 아직 만들지 않은 화면 배치 */}
                  {s.n in textChanges && <span className="mark-tag">화면 글 고침</span>} {/* [적용]해 두고 아직 만들지 않은 화면 글 */}
                </span>
              </button>
            </li>
            )
          })}
        </ol>

        <div className="scene-edit-title">
          <h3 className="outline-heading">장면 {scene.n} · {titleOf(scene)}</h3>
          <p className="muted">
            {sceneKindName(scene.template)} · {formatClock(scene.start_sec)}부터 {formatClock(scene.duration_sec)}
          </p>
        </div>

        <div className="scene-edit-main">
          {isTopNotice(notice) && <p className="scene-edit-notice is-top" role="status">{notice}</p>}
          {photoNotice === scene.n && !editingLayout && (
            <p className="scene-edit-notice is-top layout-photo-notice" role="status">
              장면 {photoNotice}에 사진을 넣었어요. 사진 자리나 크기를 바꾸고 싶으면 직접 옮겨 보세요.
              <button type="button" onClick={() => openLayout('image')}>사진 위치 바꾸기</button>
            </p>
          )}
          {/* 화면 배치 편집 중에는 영상 자리(재생바 포함)를 숨기고 같은 자리에 편집 화면을 띄운다 (영상은 그대로 붙어 있어 닫으면 같은 곳에서 이어진다) */}
          {editingLayout && (
            <Suspense fallback={<div className="layout-edit"><div className="layout-edit-screen"><p className="layout-edit-status">화면 배치를 여는 중이에요…</p></div></div>}>
              <LayoutEditor
                key={scene.n} jobId={jobId} scene={scene} initial={draftLayout(scene, layoutDrafts)} initialText={textChanges[scene.n] || null} pick={layoutOpen.pick}
                subtitleSize={sceneRange ? sceneSize : null} onApply={applyLayout} onClose={closeLayout} onToast={showToast}
              />
            </Suspense>
          )}
          <div hidden={editingLayout}>
          {lecture && (
            <SubtitlePreview
              enabled={sizeEnabled} videoKey={videoKey} scale={sceneSize} saved={savedSize(scene)}
              text={(timeline[Math.max(0, current)] || {}).text}
            >
            {/* 우리 재생바: 진행바를 놓거나 건너뛰어 다른 장면 구간에 들어가면 그 장면으로 (follow) */}
            <VideoPlayer
              videoKey={videoKey} videoRef={videoRef}
              src={lecture.video_url} onJump={follow}
              onRetry={refreshUrls} // [다시 불러오기]: 새 서명 주소를 받아 온다 (만료된 같은 주소로 다시 부르지 않게)
              chapters={lecture.chapters} preview={lecturePreview(lecture)}
              overlay={enSub ? <EnglishSubtitleLayer cues={enSub.cues} /> : null}
              subtitle={{ open: sizeOpen, controls: 'subtitle-size', onToggle: () => setSizeOpen((o) => !o) }}
              layout={{ open: editingLayout, blocked: layoutBlocked, controls: 'layout-edit', onToggle: () => openLayout() }}
              onTimeUpdate={(e) => {
                const v = e.currentTarget
                const end = scene.start_sec + scene.duration_sec - SCENE_END_EARLY
                // 재생하다 이 씬 끝을 지나가면 다음 씬으로 넘어가 이어서 재생한다 (마지막 씬이거나 넘어갈 수 없으면 멈춘다. 직접 옮긴 위치는 건드리지 않는다)
                if (!v.paused && lastT.current < end && v.currentTime >= end) {
                  const next = scenes[scenes.indexOf(scene) + 1]
                  keepPlaying.current = Boolean(next) && next.lecture === scene.lecture
                  if (!next || !go(next.n)) {
                    keepPlaying.current = false
                    v.pause()
                  }
                }
                lastT.current = v.currentTime
                setPlayT(v.currentTime)
              }}
              onSeeked={(e) => {
                lastT.current = e.currentTarget.currentTime
                setPlayT(e.currentTarget.currentTime)
              }}
              onPlay={(e) => {
                if (voicePlaying || voiceLoading || voicePaused) stopVoice() // 음성을 듣다가 영상을 재생하면 음성은 멈추고 위치를 버린다
                // 씬 끝에 멈춘 뒤 다시 재생하면 그 씬 처음부터
                const v = e.currentTarget
                if (v.currentTime >= scene.start_sec + scene.duration_sec - SCENE_END_EARLY) seek(scene.start_sec)
              }}
            >
              이 브라우저는 영상 재생을 지원하지 않아요.
            </VideoPlayer>
            </SubtitlePreview>
          )}
          </div>
          {sceneRange && sizeOpen && !editingLayout && (
            <SubtitleSizeControl
              id="subtitle-size" value={sceneSize} range={sceneRange} applyAll={sizeAll} disabled={busy || checking}
              note={sceneRange.max <= sceneRange.default ? `그림 화면은 그림을 가리지 않게 ${sceneRange.max}%까지만 고를 수 있어요` : null}
              onChange={(v) => setSizeDrafts((d) => (sizeAll ? applyToAll(scenes, d, v) : { ...d, [scene.n]: v }))}
              onApplyAllChange={(on, v) => { // 켜면 지금 값을 바로 모든 장면에. 끄면 이미 들어간 값은 그대로 두고 다음부터 지금 장면만
                setSizeAll(on)
                if (on) setSizeDrafts((d) => applyToAll(scenes, d, v))
              }}
              lang={{ value: enSub ? 'en' : 'ko', busy: enBusy, srtUrl: enSub ? enSub.srtUrl : null, onChange: chooseLang }}
            />
          )}
          {sceneRange && sizeOpen && !editingLayout && enError && <p className="error-text" role="alert">영어 자막을 만들지 못했어요. {enError}</p>}
          {/* 자막을 화면에 넣지 않은 영상(서버가 장면의 subtitle 을 보내지 않음): 자막 버튼은 그대로 두고 바꿀 수 없다는 안내만 */}
          {!sceneRange && sizeOpen && !editingLayout && (
            <div className="subtitle-size" id="subtitle-size">
              <div className="subtitle-size-bar">
                <div className="subtitle-size-head"><span className="subtitle-size-title">자막</span></div>
                <p className="subtitle-size-off">이 영상은 자막이 화면에 들어가 있지 않아 크기와 위치를 바꿀 수 없어요</p>
              </div>
            </div>
          )}

          <FollowLines key={scene.n}
            timeline={timeline} offset={scene.start_sec} current={current} editedSet={editedSet} disabled={busy} onPick={pickLine} onEdit={editLine}
            origins={origins} onStartEdit={startLineEdit} onReset={resetLine} onRemove={removeLine} onLive={onLive}
            speakerOf={speakerOf} onSpeak={speakLine} finishRef={finishRef}
          />

          <div className="scene-edit-slots">
            <div className="scene-edit-slot">
              <label htmlFor="scene-script">전체 대본</label>
              {/* 줄을 고치는 중에는 입력 중인 글까지 보인다. 이 칸을 누르면 고치던 줄을 먼저 완료한다 (강조 표시가 깨져 못 하면 그 줄에 오류) */}
              <SlotField id="scene-script" value={markersToCircled(shownText)} disabled={busy} onChange={editWhole} onFocus={() => finishRef.current()} />
              {wholeError && <p className="error-text" role="alert">{wholeError}</p>}
            </div>
          </div>

          <PronunciationPanel
            pron={pron} sceneN={scene.n} disabled={busy || checking} onCheck={checkPron} onSave={savePron}
            draftsPending={pendingDrafts} resetToken={resetToken} onRows={(entries, account) => { pronRows.current = { entries, account } }}
            staleScenes={plan.scenes} staleLabel="지금 다시 만들기" onRebuildStale={pendingDrafts || busy || checking ? null : () => rebuildStaleNow(false)}
          />

          <ul className="scene-edit-meters" aria-label="지금 대본">
            {stats.lengthLevel !== 'ok' && <Meter sub={lengthSub}>{lengthText}</Meter>}
            {stats.emptySlots > 0 && <Meter>말 없는 강조 {stats.emptySlots}곳</Meter>}
          </ul>

          {result && result.changed && !result.ok && (
            <ul ref={checksRef} className="scene-edit-checks" aria-label="검사 결과">
              <li className="is-err">이대로는 만들 수 없어요. 빨간 항목을 고친 뒤 다시 눌러 주세요.</li>
              {result.errors.map((v, k) => <li key={`e${k}`} className="is-err">{checkMessage(v)}</li>)}
              {result.warnings.map((v, k) => <li key={`w${k}`} className="is-warn">{checkMessage(v, 'warn')}</li>)}
              {notes.map((n, k) => <li key={`n${k}`} className={`is-${n.level}`}>{n.text}</li>)}
            </ul>
          )}

          {rebuilding && (
            <p className="scene-edit-progress" role="status">
              {rebuilding.kind === 'glossary' || rebuilding.kind === 'stale'
                ? `읽는 법을 바꾼 장면 ${rebuilding.scenes.join(', ')} 다시 만드는 중… ${rebuilding.kind === 'stale' && rebuilding.total > 1 ? `(${rebuilding.done + 1}/${rebuilding.total}) ` : ''}`
                : rebuilding.scene ? `장면 ${rebuilding.scene} 다시 만드는 중… (${rebuilding.done + 1}/${rebuilding.total}) ` : '다시 만드는 중… '}
              {/* 흐른 시간 대신 남은 시간을 줄여 가며 (장면마다 약 30초로 어림) */}
              <span className="nowrap">{rebuildRemainingText(rebuilding, nowMs)}</span>
            </p>
          )}
          {notice && !isTopNotice(notice) && <p className="scene-edit-notice" role="status">{notice}</p>}
          {actionError && <p ref={errorRef} className="error-text" role="alert">{actionError}</p>}

        </div>
      </div>
      {toast && <div className="layout-toast" role="status">{toast}</div>}
    </section>
  )
}
