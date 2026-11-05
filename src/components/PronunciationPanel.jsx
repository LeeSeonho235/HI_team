import { useEffect, useRef, useState } from 'react'
import { getGlossary } from '../api'
import { editLimitText } from '../lib/format'
import { readingError, scenesText, speechSegments } from '../lib/pronunciation'

// 발음 교정 (대본 수정 화면의 씬 아래, 기본 접힘): 목소리가 실제로 읽는 글을 보여 주고, 낱말의 읽는 법을 정한다.
// 등록하는 곳은 하나: 낱말 + 읽는 법 → [적용하기]. "모든 영상에 적용"을 체크하면 계정 용어집에도 저장해
// 다음에 올리는 영상부터 처음부터 그렇게 읽는다. 대본(자막)은 그대로 두고 서버가 그 낱말이 든 씬만 목소리를 다시 만든다 (진행은 SceneEditor 의 폴링).
// 파란 글: 사전·용어집으로 바꿔 읽는 낱말 / 노란 밑줄: 읽는 법 확인이 필요한 낱말 (서버 media/pron_check.py, 추천 읽기는 참고용)
const CHECK_DELAY_MS = 400
const OPEN_KEY = 'pron-panel-open' // 펼친 상태 기억 (이 브라우저만, 읽지 못하면 접힌 채로)
const readOpen = () => { try { return window.localStorage.getItem(OPEN_KEY) === '1' } catch { return false } }
const writeOpen = (v) => { try { window.localStorage.setItem(OPEN_KEY, v ? '1' : '0') } catch { /* 저장 못 해도 화면은 그대로 */ } }

export default function PronunciationPanel({ pron, sceneN, disabled, blocked, onCheck, onSave }) {
  const [shown, setShown] = useState(readOpen) // 펼침 (기본 접힘: 대본 수정 화면을 간단하게)
  const [word, setWord] = useState('')
  const [say, setSay] = useState('')
  const [toAll, setToAll] = useState(false) // 모든 영상에 적용 (계정 용어집). 기본은 이 영상만
  const [account, setAccount] = useState({}) // 계정 용어집 (목록의 "모든 영상" 표시)
  const [check, setCheck] = useState(null) // {key, result}
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const sayRef = useRef(null)

  const glossary = pron ? pron.glossary : {}
  const unsure = pron ? pron.unsure : []
  const scene = pron ? pron.scenes.find((s) => s.n === sceneN) : null
  const sayError = say ? readingError(say) : null
  const entries = word.trim() && say.trim() && !sayError ? { [word.trim()]: say.trim() } : null
  const key = entries ? JSON.stringify(entries) : ''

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

  function pick(w, current) {
    if (disabled) return
    setWord(w)
    setSay(glossary[w] || current || '')
    setError('')
    setTimeout(() => sayRef.current && sayRef.current.focus(), 0)
  }

  async function apply(ents, all) {
    setSaving(true)
    setError('')
    const err = await onSave(ents, all)
    setSaving(false)
    if (err) return setError(err)
    setWord('')
    setSay('')
  }

  function remove(w) {
    const inAll = account[w] !== undefined
    if (inAll && !window.confirm(`${w}은(는) 모든 영상에 적용돼 있어요. 다음 영상부터도 지울까요?`)) return
    apply({ [w]: null }, inAll)
  }

  const fresh = check && check.key === key ? check.result : null
  const limit = fresh && fresh.tts ? editLimitText(fresh.tts.exceeded) : null
  const canApply = entries && !saving && !disabled && !blocked && !limit && !(fresh && !fresh.ok)
  const segments = speechSegments(scene, unsure.map((u) => u.word))
  const u = unsure.find((x) => x.word === word.trim())
  const hints = u ? (u.hints || []) : []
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
              aria-pressed={word.trim() === s.word} onClick={() => pick(s.word, s.say)}>
              {s.text}
            </button>
          )))}
      </p>
      <p className="muted pron-legend">
        <span className="pron-word is-replaced">파란 글</span> 바꾼 낱말 · <span className="pron-word is-unsure">노란 밑줄</span> 확인이 필요한 낱말 (누르면 아래 칸에 채워져요)
      </p>

      <div className="pron-editor">
        <div className="pron-row">
          <label className="pron-field">
            <span>낱말</span>
            <input value={word} maxLength={40} placeholder="예: ElevenLabs" disabled={saving || disabled}
              onChange={(e) => { setWord(e.target.value); setError('') }} />
          </label>
          <label className="pron-field">
            <span>읽는 법</span>
            <input ref={sayRef} value={say} maxLength={60} placeholder="예: 일레븐랩스" disabled={saving || disabled}
              onChange={(e) => { setSay(e.target.value); setError('') }}
              onKeyDown={(e) => { if (e.key === 'Enter' && canApply) apply(entries, toAll) }} />
          </label>
        </div>
        {hints.length > 0 && (
          <p className="pron-row pron-hints">
            <span className="muted">추천</span>
            {hints.map((h) => (
              <button key={h} type="button" className="chip" aria-pressed={say.trim() === h} disabled={saving || disabled} onClick={() => setSay(h)}>{h}</button>
            ))}
          </p>
        )}
        <label className="pron-check">
          <input type="checkbox" checked={toAll} disabled={saving || disabled} onChange={(e) => setToAll(e.target.checked)} />
          모든 영상에 적용 (다음에 올리는 영상부터 자동으로 이렇게 읽어요)
        </label>
        {sayError && <p className="error-text">{sayError}</p>}
        {fresh && fresh.ok && <p className="pron-note">{scenesText(fresh.scenes)}{fresh.tts && fresh.tts.new_chars ? ` (새 음성 ${fresh.tts.new_chars}자)` : ''}</p>}
        {fresh && !fresh.ok && <p className="error-text">읽는 법을 확인해 주세요 (영어 낱말은 영어로 시작, 읽는 법은 비워 둘 수 없어요)</p>}
        {limit && <p className="error-text">{limit}</p>}
        {blocked && <p className="error-text">{blocked}</p>}
        {error && <p className="error-text" role="alert">{error}</p>}
        <p className="actions pron-actions">
          <button type="button" className="primary" disabled={!canApply} onClick={() => apply(entries, toAll)}>
            {saving ? '적용하는 중…' : '적용하기'}
          </button>
        </p>
      </div>

      {registered.length > 0 && (
        <ul className="pron-list pron-registered" aria-label="등록한 읽는 법">
          {registered.map(([w, s]) => (
            <li key={w}>
              <button type="button" className="pron-word is-replaced" disabled={disabled} onClick={() => pick(w, s)}>{w}</button>
              <span className="muted"> → {s}</span>
              {account[w] !== undefined && <span className="mark-tag">모든 영상</span>}
              <button type="button" className="ghost pron-remove" aria-label={`${w} 읽는 법 지우기`} disabled={saving || disabled || Boolean(blocked)}
                onClick={() => remove(w)}>✕</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
