import { useEffect, useState } from 'react'
import { getGlossary } from '../api'
import { editLimitText } from '../lib/format'
import { MAX_ROWS, reasonLines, rowsToEntries, scenesText, speechSegments } from '../lib/pronunciation'

// 발음 교정 (대본 수정 화면의 씬 아래, 기본 접힘): 목소리가 실제로 읽는 글을 보여 주고, 낱말의 읽는 법을 정한다.
// 등록하는 곳은 하나: 낱말 + 읽는 법 줄을 여러 개 적고(+ 낱말 추가) [적용하기] 한 번에 모두 이 영상에 적용한다 (다시 만들기도 한 번).
// 줄마다 "모든 영상"을 체크한 낱말만 회사(계정) 용어집에도 저장해 다음에 올리는 영상부터 처음부터 그렇게 읽는다 (맨 아래 체크는 한꺼번에). 대본(자막)은 그대로 두고 서버가 그 낱말이 든 씬만 목소리를 다시 만든다 (진행은 SceneEditor 의 폴링).
// 파란 글: 사전·용어집으로 바꿔 읽는 낱말 / 노란 밑줄: 읽는 법 확인이 필요한 낱말 (서버 media/pron_check.py, 추천 읽기는 참고용)
const CHECK_DELAY_MS = 400
const OPEN_KEY = 'pron-panel-open' // 펼친 상태 기억 (이 브라우저만, 읽지 못하면 접힌 채로)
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
  const [account, setAccount] = useState({}) // 계정 용어집 (목록의 "모든 영상" 표시)
  const [check, setCheck] = useState(null) // {key, result}
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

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

  if (!pron || !pron.editable || !scene) return null

  const sceneUnsure = unsure.filter((u) => u.scenes.includes(sceneN))
  const replacedHere = new Set(scene.replacements.map((r) => r.word)).size
  const toggle = (v) => { setShown(v); writeOpen(v) }

  if (!shown) {
    const summary = [
      sceneUnsure.length ? `확인이 필요한 낱말 ${sceneUnsure.length}개` : '확인이 필요한 낱말 없음',
      replacedHere ? `바꾼 낱말 ${replacedHere}개` : null,
    ].filter(Boolean).join(' · ')
    return (
      <div className="pron pron-collapsed">
        <button type="button" className="chip" aria-expanded="false" onClick={() => toggle(true)}>발음 교정 열기</button>
        <span className={sceneUnsure.length ? 'pron-summary is-warn' : 'pron-summary muted'}>이 씬: {summary}</span>
      </div>
    )
  }

  // 미리보기·목록의 낱말을 누르면: 이미 그 낱말 줄이 있으면 그 줄로, 없으면 빈 줄에 채우고, 빈 줄도 없으면 새 줄을 만든다
  function pick(w, current) {
    if (disabled) return
    setError('')
    const same = rows.find((r) => r.word.trim() === w)
    if (same) return focusSay(same.id)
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
  const setRow = (id, patch) => { setRows(rows.map((r) => (r.id === id ? { ...r, ...patch } : r))); setError('') }
  const removeRow = (id) => setRows(rows.length > 1 ? rows.filter((r) => r.id !== id) : [newRow()])
  function addRow() {
    if (rows.length >= MAX_ROWS) return setError(`한 번에 ${MAX_ROWS}개까지 적용할 수 있어요`)
    const row = newRow('', '', rows.length > 0 && rows.every((r) => r.all)) // 모두 선택 중이면 새 줄도 체크
    setRows([...rows, row])
    setTimeout(() => { const el = document.getElementById(`pron-word-${row.id}`); if (el) el.focus() }, 0)
  }

  // 모든 줄은 이 영상에, "모든 영상" 체크한 줄은 회사 용어집에도
  async function apply(ents, accountEnts) {
    setSaving(true)
    setError('')
    const err = await onSave(ents, accountEnts)
    setSaving(false)
    if (err) return setError(err)
    setRows([newRow()])
  }

  function remove(w) {
    const inAll = account[w] !== undefined
    if (inAll && !window.confirm(`${w}은(는) 모든 영상에 적용돼 있어요. 다음 영상부터도 지울까요?`)) return
    apply({ [w]: null }, inAll ? { [w]: null } : null)
  }

  const fresh = check && check.key === key ? check.result : null
  const limit = fresh && fresh.tts ? editLimitText(fresh.tts.exceeded) : null
  const canApply = entries && !saving && !disabled && !limit && !(fresh && !fresh.ok)
  const segments = speechSegments(scene, unsure.map((u) => u.word))
  const accountEntries = entries ? Object.fromEntries(rows.filter((r) => r.all && entries[r.word.trim()] !== undefined).map((r) => [r.word.trim(), r.say.trim()])) : null
  const allChecked = rows.every((r) => r.all)
  const someChecked = rows.some((r) => r.all) && !allChecked
  const setAllRows = (v) => setRows(rows.map((r) => ({ ...r, all: v })))
  const hintsOf = (w) => ((unsure.find((x) => x.word === w.trim()) || {}).hints || [])
  const picked = new Set(rows.map((r) => r.word.trim()).filter(Boolean))
  const registered = Object.entries(glossary)

  return (
    <section className="pron" aria-labelledby="pron-title">
      <div className="pron-head">
        <h4 id="pron-title" className="pron-title">목소리가 읽는 글</h4>
        <button type="button" className="ghost pron-remove" aria-expanded="true" onClick={() => toggle(false)}>접기</button>
      </div>
      <p className="pron-speech">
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
      <p className="muted pron-legend">
        <span className="pron-word is-replaced">파란 글</span> 바꾼 낱말 · <span className="pron-word is-unsure">노란 밑줄</span> 확인이 필요한 낱말 (누르면 아래 칸에 채워져요)
      </p>

      <div className="pron-editor">
        {rows.map((r) => {
          const hints = hintsOf(r.word).filter((h) => h !== r.say.trim())
          return (
            <div key={r.id} className="pron-entry">
              <div className="pron-row">
                <label className="pron-field">
                  <span>낱말</span>
                  <input id={`pron-word-${r.id}`} value={r.word} maxLength={40} placeholder="예: ElevenLabs" disabled={saving || disabled}
                    onChange={(e) => setRow(r.id, { word: e.target.value })} />
                </label>
                <label className="pron-field">
                  <span>읽는 법</span>
                  <input id={`pron-say-${r.id}`} value={r.say} maxLength={60} placeholder="예: 일레븐랩스" disabled={saving || disabled}
                    onChange={(e) => setRow(r.id, { say: e.target.value })}
                    onKeyDown={(e) => { if (e.key === 'Enter' && canApply) apply(entries, accountEntries) }} />
                </label>
                <label className="pron-all-one" title="체크하면 다음에 올리는 영상부터도 이렇게 읽어요">
                  <input type="checkbox" checked={r.all} disabled={saving || disabled} onChange={(e) => setRow(r.id, { all: e.target.checked })} />
                  모든 영상에 적용
                </label>
                <button type="button" className="ghost pron-remove" aria-label="이 줄 빼기" disabled={saving || disabled}
                  onClick={() => removeRow(r.id)}>✕</button>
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
        <p className="pron-add">
          <button type="button" className="ghost" disabled={saving || disabled || rows.length >= MAX_ROWS} onClick={addRow}>+ 낱말 추가</button>
        </p>
        <label className="pron-check">
          <input type="checkbox" checked={allChecked} disabled={saving || disabled}
            ref={(el) => { if (el) el.indeterminate = someChecked }} onChange={(e) => setAllRows(e.target.checked)} />
          모두 선택 (모든 영상에 적용)
        </label>
        {fresh && fresh.ok && <p className="pron-note">{scenesText(fresh.scenes)}{fresh.tts && fresh.tts.new_chars ? ` (새 음성 ${fresh.tts.new_chars}자)` : ''}</p>}
        {fresh && !fresh.ok && <p className="error-text">읽는 법을 확인해 주세요 (영어 낱말은 영어로 시작, 읽는 법은 비워 둘 수 없어요)</p>}
        {limit && <p className="error-text">{limit}</p>}
        <p className="muted pron-note">"모든 영상에 적용"을 체크한 낱말은 다음에 올리는 영상부터 자동으로 이렇게 읽어요.</p>
        {draftsPending && <p className="muted pron-note">고친 대본이 있어서 읽는 법은 저장만 해요. [이대로 만들기]를 누르면 고친 씬이 새 읽는 법으로 만들어져요.</p>}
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
          읽는 법이 아직 반영되지 않은 씬: {staleScenes.join(', ')}.
          {onRebuildStale && (
            <> <button type="button" className="chip" disabled={disabled || saving} onClick={onRebuildStale}>{staleLabel || '지금 다시 만들기'}</button></>
          )}
        </p>
      )}

      {registered.length > 0 && (
        <ul className="pron-list pron-registered" aria-label="등록한 읽는 법">
          {registered.map(([w, s]) => (
            <li key={w}>
              <button type="button" className="pron-word is-replaced" disabled={disabled} onClick={() => pick(w, s)}>{w}</button>
              <span className="muted"> → {s}</span>
              {account[w] !== undefined && <span className="mark-tag">모든 영상</span>}
              <button type="button" className="ghost pron-remove" aria-label={`${w} 읽는 법 지우기`} disabled={saving || disabled}
                onClick={() => remove(w)}>✕</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
