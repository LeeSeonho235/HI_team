import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { getGlossary } from '../api'
import { editLimitText } from '../lib/format'
import { smoothScrollTo } from '../lib/revealBelow'
import { MAX_ROWS, PICK_NOTE, dropRow, reasonLines, rowsToEntries, sceneTagText, scenesText, scenesWithWord, speechSegments, undoEntries } from '../lib/pronunciation'

// 발음 교정 (대본 수정 화면의 씬 아래, 기본 접힘): 목소리가 실제로 읽는 글을 보여 주고, 낱말의 읽는 법을 정한다.
// 등록하는 곳은 하나: 낱말 + 읽는 법 줄을 여러 개 적고(+ 낱말 추가) [적용하기] 한 번에 모두 이 영상에 적용한다 (다시 만들기도 한 번).
// 줄마다 "모든 영상"을 체크한 낱말만 회사(계정) 용어집에도 저장해 다음에 올리는 영상부터 처음부터 그렇게 읽는다. 대본(자막)은 그대로 두고 서버가 그 낱말이 든 씬만 목소리를 다시 만든다 (진행은 SceneEditor 의 폴링).
// 파란 글: 사전·용어집으로 바꿔 읽는 낱말 / 노란 글: 읽는 법 확인이 필요한 낱말 (서버 media/pron_check.py, 추천 읽기는 참고용)
const CHECK_DELAY_MS = 400
const OPEN_KEY = 'pron-panel-open' // 펼친 상태 기억 (이 브라우저만, 읽지 못하면 접힌 채로)
const FOLD_MS = 300 // 펼치고 접는 시간 (높이가 부드럽게 바뀐다)
const NAV_SPACE = 64 + 8 // 위 메뉴 줄 + 여백: 펼친 칸이 화면보다 길면 칸 위끝을 여기까지만 올린다
const OPEN_BELOW = 80 // 펼친 칸 아래로 이만큼 더 보이게 내린다 (16px 는 덜 내려가 보였다)
const reduceMotion = () => typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
const readOpen = () => { try { return window.localStorage.getItem(OPEN_KEY) === '1' } catch { return false } }
const writeOpen = (v) => { try { window.localStorage.setItem(OPEN_KEY, v ? '1' : '0') } catch { /* 저장 못 해도 화면은 그대로 */ } }
let nextId = 1
const newRow = (word = '', say = '', all = false) => ({ id: nextId++, word, say, all }) // all: 모든 영상에도 저장
const focusSay = (id) => setTimeout(() => { const el = document.getElementById(`pron-say-${id}`); if (el) el.focus() }, 0)

// draftsPending: 고친 대본이 있다 (적용하기는 저장만 하고 [이대로 만들기]가 고친 씬에 함께 적용한다). onRows: 아직 저장 안 한 입력줄(entries, accountEntries)을 부모에 알린다
// (부모가 [이대로 만들기] 때 먼저 저장). resetToken 이 바뀌면 입력줄을 비운다. staleScenes: 저장만 해 두고 아직 안 만든 씬 (onRebuildStale: 지금 만들기)
export default function PronunciationPanel({ pron, sceneN, disabled, draftsPending, onCheck, onSave, onRows, resetToken, staleScenes = [], staleLabel, onRebuildStale }) {
  const [shown, setShown] = useState(readOpen) // 펼침 (기본 접힘: 대본 수정 화면을 간단하게)
  const [rows, setRows] = useState(() => [newRow()]) // 낱말·읽는 법 줄들 (한 번에 적용)
  const [account, setAccount] = useState({}) // 계정 용어집 = 나만의 용어 사전 (목록의 "용어 사전" 표시)
  const [check, setCheck] = useState(null) // {key, result}
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const rootRef = useRef(null) // 접힌 줄이든 펼친 칸이든 지금 보이는 바깥 칸
  const fold = useRef(null) // 펼치는 중이면 {from: 접힌 줄 높이}, 접는 중이면 'closing'
  const collapsedH = useRef(56) // 접힌 줄 높이 (접을 때 이 높이까지 줄인다)
  const collapsedTop = useRef('24px') // 접힌 줄 위 여백 (펼친 칸과 달라서 효과 중에 같이 바꿔 움찔하지 않게)

  const glossary = pron ? pron.glossary : {}
  const unsure = pron ? pron.unsure : []
  const scene = pron ? pron.scenes.find((s) => s.n === sceneN) : null
  const { entries, errors, count } = rowsToEntries(rows)
  const key = entries ? JSON.stringify(entries) : ''
  const accountKey = JSON.stringify(rows.filter((r) => r.all && entries && entries[r.word.trim()] !== undefined).map((r) => r.word.trim()))

  useEffect(() => { setRows([newRow()]) }, [resetToken])
  useEffect(() => { // 아직 저장 안 한 입력줄 (문제가 있거나 비었으면 null)
    if (!onRows) return
    const acc = entries ? Object.fromEntries(rows.filter((r) => r.all && entries[r.word.trim()] !== undefined).map((r) => [r.word.trim(), r.say.trim()])) : null
    onRows(entries, acc)
  }, [key, accountKey]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!shown) return undefined
    let alive = true
    getGlossary().then((d) => alive && setAccount(d.glossary || {})).catch(() => {})
    return () => { alive = false }
  }, [shown, pron])

  // 적을 때마다(잠깐 멈추면) 어느 씬이 바뀌는지 서버에 물어본다 (저장하지 않는다)
  useEffect(() => {
    if (!key) return undefined
    let stale = false
    const timer = setTimeout(() => {
      onCheck(JSON.parse(key)).then((result) => !stale && setCheck({ key, result })).catch(() => {})
    }, CHECK_DELAY_MS)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [key, onCheck])

  // [발음 교정 열기]: 접힌 줄 높이에서 펼친 칸 높이까지 부드럽게 늘리고, 동시에 펼친 칸이 보이게 화면을 내린다
  // (칸이 화면보다 길면 칸 위끝이 메뉴 아래에 오도록만). 움직임 줄이기 설정이면 바로 바뀌고 스크롤만 한다
  useLayoutEffect(() => {
    const el = rootRef.current
    if (!el) return
    if (!shown) { collapsedH.current = el.offsetHeight || collapsedH.current; collapsedTop.current = getComputedStyle(el).marginTop; return }
    const pending = fold.current
    if (!pending || pending === 'closing') return
    fold.current = null
    const to = el.offsetHeight
    const r = el.getBoundingClientRect()
    const by = Math.min(r.top + to + OPEN_BELOW - window.innerHeight, r.top - NAV_SPACE)
    if (by > 0) smoothScrollTo(window.scrollY + by)
    if (reduceMotion() || !el.animate) return
    el.style.overflow = 'hidden'
    const top = getComputedStyle(el).marginTop
    const anim = el.animate([{ height: `${pending.from}px`, marginTop: collapsedTop.current, opacity: 0.4 }, { height: `${to}px`, marginTop: top, opacity: 1 }], { duration: FOLD_MS, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' })
    anim.onfinish = anim.oncancel = () => { el.style.overflow = '' }
  }, [shown])

  if (!pron || !pron.editable || !scene) return null

  const sceneUnsure = unsure.filter((u) => u.scenes.includes(sceneN))
  const replacedHere = new Set(scene.replacements.map((r) => r.word)).size
  const toggle = (v) => { setShown(v); writeOpen(v) }
  const open = () => {
    fold.current = { from: rootRef.current ? rootRef.current.offsetHeight : collapsedH.current }
    toggle(true)
  }
  // [접기]: 펼친 칸 높이에서 접힌 줄 높이까지 부드럽게 줄인 뒤 접힌 줄로 바꾼다
  const close = () => {
    const el = rootRef.current
    if (fold.current === 'closing') return
    if (!el || reduceMotion() || !el.animate) { toggle(false); return }
    fold.current = 'closing'
    el.style.overflow = 'hidden'
    // 높이만 줄인다 (흐리게 하면 접힌 줄이 또렷하게 나올 때 깜빡인다). 끝나면 접힌 줄로 먼저 바꾼 뒤(flushSync) 효과를 지운다:
    // 순서가 반대면 한 프레임 동안 펼친 칸이 원래 높이로 번쩍 보인다
    const anim = el.animate([{ height: `${el.offsetHeight}px`, marginTop: getComputedStyle(el).marginTop }, { height: `${collapsedH.current}px`, marginTop: collapsedTop.current }], { duration: FOLD_MS, easing: 'cubic-bezier(0.4, 0, 0.2, 1)', fill: 'forwards' })
    anim.onfinish = () => { fold.current = null; flushSync(() => toggle(false)); anim.cancel(); el.style.overflow = '' }
  }

  if (!shown) {
    // 사이트 말투(~해요)로 한 문장. "발음을 확인할 낱말"은 장면 목록의 [발음 확인] 표시와 같은 말
    const summary = [
      sceneUnsure.length ? `이 장면에 발음을 확인할 낱말이 ${sceneUnsure.length}개 있어요` : '이 장면은 발음을 확인할 낱말이 없어요',
      replacedHere ? `바꿔 읽는 낱말 ${replacedHere}개` : null,
    ].filter(Boolean).join(' · ')
    return (
      <div className="pron pron-collapsed" ref={rootRef}>
        <button type="button" className="chip pron-open" aria-expanded="false" onClick={open}>발음 교정 열기</button>
        <span className="pron-summary muted">{summary}</span>
      </div>
    )
  }

  // 미리보기·목록의 낱말을 누르면: 이미 그 낱말 줄이 있으면 그 줄로, 없으면 빈 줄에 채우고, 빈 줄도 없으면 새 줄을 만든다
  function pick(w, current) {
    if (disabled) return
    setError('')
    const same = rows.find((r) => r.word.trim() === w)
    if (same) return setRows(dropRow(rows, same.id, newRow())) // 이미 고른 낱말을 다시 누르면 선택 취소
    const say = glossary[w] || current || ''
    const empty = rows.find((r) => !r.word.trim() && !r.say.trim())
    if (empty) {
      setRows(rows.map((r) => (r === empty ? { ...r, word: w, say, all: account[w] !== undefined } : r)))
      return focusSay(empty.id)
    }
    if (rows.length >= MAX_ROWS) return setError(`한 번에 ${MAX_ROWS}개까지 적용할 수 있어요`)
    const row = newRow(w, say, account[w] !== undefined)
    setRows([...rows, row])
    focusSay(row.id)
  }
  const unpick = (id) => { setRows(dropRow(rows, id, newRow())); setError('') } // 고른 줄 취소 (적용 전이라 입력줄만 뺀다)
  const setRow = (id, patch) => { setRows(rows.map((r) => (r.id === id ? { ...r, ...patch } : r))); setError('') }
  function addRow() {
    if (rows.length >= MAX_ROWS) return setError(`한 번에 ${MAX_ROWS}개까지 적용할 수 있어요`)
    const row = newRow('', '', rows.length > 0 && rows.every((r) => r.all)) // 모두 선택 중이면 새 줄도 체크
    setRows([...rows, row])
    setTimeout(() => { const el = document.getElementById(`pron-word-${row.id}`); if (el) el.focus() }, 0)
  }

  // 모든 줄은 이 영상에, "모든 영상" 체크한 줄은 회사 용어집에도
  // keepRows: 저장한 뒤에도 적어 둔 입력줄을 남긴다 (✕로 바뀐 낱말 하나만 되돌릴 때. 그 낱말 줄만 뺀다)
  async function apply(ents, accountEnts, keepRows = false) {
    setSaving(true)
    setError('')
    const err = await onSave(ents, accountEnts)
    setSaving(false)
    if (err) return setError(err)
    if (!keepRows) return setRows([newRow()])
    const done = new Set(Object.keys(ents))
    setRows((cur) => {
      const rest = cur.filter((r) => !done.has(r.word.trim()))
      return rest.length ? rest : [newRow()]
    })
  }

  // "바뀐 낱말"의 ✕: 이 영상에서 고친 것을 묻지 않고 취소한다. 원래 있던 낱말은 처음 읽는 법으로 돌아가고,
  // 용어 사전은 이 영상에서 넣은 낱말일 때만 함께 지운다 (undoEntries). 적어 두고 아직 적용하지 않은 다른 줄은 그대로 둔다
  function remove(w) {
    const { video, account: acc } = undoEntries(w, { glossary, account, before: (pron && pron.before) || {} })
    apply(video, acc, true)
  }

  const fresh = check && check.key === key ? check.result : null
  const limit = fresh && fresh.tts ? editLimitText(fresh.tts.exceeded) : null
  const canApply = entries && !saving && !disabled && !limit && !(fresh && !fresh.ok)
  const segments = speechSegments(scene, unsure.map((u) => u.word))
  const accountEntries = entries ? Object.fromEntries(rows.filter((r) => r.all && entries[r.word.trim()] !== undefined).map((r) => [r.word.trim(), r.say.trim()])) : null
  const hintsOf = (w) => ((unsure.find((x) => x.word === w.trim()) || {}).hints || [])
  const picked = new Set(rows.map((r) => r.word.trim()).filter(Boolean))
  // "바뀐 낱말": 이 영상의 읽는 법 고치기에서 추가한 낱말만 (서버 added). 용어 사전에서 복사해 온 낱말은 대본 속 파란 글로만 보인다
  const added = new Set(pron && pron.added ? pron.added : [])
  const registered = Object.entries(glossary).filter(([w]) => added.has(w))

  return (
    <section className="pron" aria-labelledby="pron-title" ref={rootRef}>
      <div className="pron-head">
        <h4 id="pron-title" className="pron-title">목소리가 읽는 글</h4>
        <button type="button" className="ghost pron-remove" aria-expanded="true" onClick={close}>접기</button>
      </div>
      <p className="pron-speech">
        {/* 파란 글(바꾼 낱말)·노란 글(확인이 필요한 낱말)을 누르면 아래 칸에 채워진다 (파란 글은 읽는 법을 다시 고칠 때) */}
        {segments.map((s, k) => (s.kind === 'plain'
          ? <span key={k}>{s.text}</span>
          : (
            <button key={k} type="button" className={`pron-word is-${s.kind}`} disabled={disabled}
              title={s.kind === 'replaced' ? `${s.word} → ${s.say}` : '읽는 법 확인이 필요해요'}
              aria-pressed={picked.has(s.word)} onClick={() => pick(s.word, s.say)}>
              {s.text}
            </button>
          )))}
      </p>

      <div className="pron-editor">
        {/* 이 영상에 적용된 읽는 법: 적는 칸과 같은 상자 맨 위 */}
        {registered.length > 0 && (
          <div className="pron-registered">
            {/* 아래 "낱말"·"읽는 법" 이름과 같은 진한 글씨. 여러 개면 이름은 한 번, 목록은 오른쪽에 줄마다 */}
            <span className="pron-registered-label">바뀐 낱말</span>
            <ul className="pron-list" aria-label="등록한 읽는 법">
              {registered.map(([w, s]) => (
                <li key={w}>
                  {/* 원래 낱말은 보통 글씨, 바뀐 읽는 법에 파란 표시 (대본 상자의 "파란 글 = 바꾼 낱말"과 맞춘다). 누르지 않는 표시만 (다시 고치려면 대본 속 파란 글을 누른다) */}
                  <span className="pron-word">{w}</span>
                  <span className="muted" aria-hidden="true">→</span>
                  <span className="pron-word is-replaced">{s}</span>
                  {/* 용어 사전에 추가한 낱말은 "용어 사전", 이 영상에만 적용한 낱말은 그 낱말이 든 장면 (없으면 칸을 맞추려고 빈 칸) */}
                  {account[w] !== undefined
                    ? <span className="mark-tag">용어 사전</span>
                    : sceneTagText(scenesWithWord(pron, w))
                      ? <span className="mark-tag">{sceneTagText(scenesWithWord(pron, w))}</span>
                      : <span aria-hidden="true" />}
                  <button type="button" className="ghost pron-remove" aria-label={`${w} 읽는 법 지우기`} disabled={saving || disabled}
                    onClick={() => remove(w)}>✕</button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {rows.map((r) => {
          const hints = hintsOf(r.word).filter((h) => h !== r.say.trim())
          return (
            <div key={r.id} className="pron-entry">
              <div className="pron-row">
                <label className="pron-field">
                  <span>낱말</span>
                  <input id={`pron-word-${r.id}`} autoComplete="off" value={r.word} maxLength={40} placeholder="예: ElevenLabs" disabled={saving || disabled}
                    onChange={(e) => setRow(r.id, { word: e.target.value })} />
                </label>
                <label className="pron-field">
                  <span>읽는 법</span>
                  <input id={`pron-say-${r.id}`} autoComplete="off" value={r.say} maxLength={60} placeholder="예: 일레븐랩스" disabled={saving || disabled}
                    onChange={(e) => setRow(r.id, { say: e.target.value })}
                    onKeyDown={(e) => { if (e.key === 'Enter' && canApply) apply(entries, accountEntries) }} />
                </label>
                <label className="pron-all-one" title="체크하면 나만의 용어 사전에 들어가서 다음에 만드는 영상도 이렇게 읽어요">
                  <input type="checkbox" checked={r.all} disabled={saving || disabled} onChange={(e) => setRow(r.id, { all: e.target.checked })} />
                  용어 사전에 추가
                </label>
                <button type="button" className="ghost pron-remove" aria-label={r.word.trim() ? `${r.word.trim()} 선택 취소` : '이 줄 지우기'} title="선택 취소"
                  disabled={saving || disabled} onClick={() => unpick(r.id)}>✕</button>
              </div>
              {hints.length > 0 && (
                <p className="pron-row pron-hints">
                  <span className="muted">추천</span>
                  {hints.map((h) => (
                    <button key={h} type="button" className="chip" disabled={saving || disabled} onClick={() => setRow(r.id, { say: h })}>{h}</button>
                  ))}
                </p>
              )}
              {errors[r.id] && <p className="error-text pron-row-error">{errors[r.id]}</p>}
            </div>
          )
        })}
        <p className="muted pron-note">{PICK_NOTE}</p>
        <p className="pron-add">
          <button type="button" className="ghost" disabled={saving || disabled || rows.length >= MAX_ROWS} onClick={addRow}>+ 낱말 추가</button>
          {/* [+ 낱말 추가] 옆: 줄마다 있는 "용어 사전에 추가"의 뜻 */}
          <span className="muted pron-add-note">[용어 사전에 추가]를 체크한 낱말은 다음에 만드는 영상도 자동으로 이렇게 읽어요.</span>
        </p>
        {/* 다시 만들 장면 안내("씬 N의 목소리를 다시 만들어요")는 띄우지 않는다. 대본에 그 낱말이 없을 때의 안내만 */}
        {fresh && fresh.ok && !(fresh.scenes && fresh.scenes.length) && <p className="pron-note">{scenesText(fresh.scenes)}</p>}
        {fresh && !fresh.ok && <p className="error-text">읽는 법을 확인해 주세요 (영어 낱말은 영어로 시작, 읽는 법은 비워 둘 수 없어요)</p>}
        {limit && <p className="error-text">{limit}</p>}
        {draftsPending && <p className="muted pron-note">고친 대본이 있어서 읽는 법은 저장만 해요. [이대로 만들기]를 누르면 고친 장면이 새 읽는 법으로 만들어져요.</p>}
        {fresh && fresh.ok && reasonLines(fresh.reasons).map((t) => <p key={t} className="pron-note is-warn">{t}</p>)}
        {error && <p className="error-text" role="alert">{error}</p>}
        <p className="actions pron-actions">
          <button type="button" className="primary" disabled={!canApply} onClick={() => apply(entries, accountEntries)}>
            {saving ? '적용하는 중…' : count > 1 ? `${count}개 적용하기` : '적용하기'}
          </button>
        </p>
      </div>

      {staleScenes.length > 0 && (
        <p className="pron-note is-warn" role="status">
          읽는 법이 아직 반영되지 않은 장면: {staleScenes.join(', ')}.
          {onRebuildStale && (
            <> <button type="button" className="chip" disabled={disabled || saving} onClick={onRebuildStale}>{staleLabel || '지금 다시 만들기'}</button></>
          )}
        </p>
      )}

      {/* 표시 설명: 맨 아래 */}
      <p className="muted pron-legend">
        <span className="pron-word is-replaced">파란 글</span> 바꾼 낱말 · <span className="pron-word is-unsure">노란 글</span> 확인이 필요한 낱말 (낱말을 누르면 위 입력 칸에 들어가요)
      </p>
    </section>
  )
}
