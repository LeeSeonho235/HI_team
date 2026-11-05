import { useEffect, useRef, useState } from 'react'
import { editLimitText } from '../lib/format'
import { readingError, scenesText, speechSegments } from '../lib/pronunciation'

// 발음 교정 (대본 수정 화면의 씬 아래): 목소리가 실제로 읽는 글을 보여 주고, 낱말을 눌러 읽는 법을 정한다.
// 대본(자막)은 그대로 두고 이 영상 용어집만 바꾼다 → 서버가 그 낱말이 든 씬만 목소리를 다시 만든다 (진행은 SceneEditor 의 폴링).
// 파란 글: 사전·용어집으로 바꿔 읽는 낱말 / 노란 밑줄: 읽는 법 확인이 필요한 영어 낱말 (서버 media/pron_check.py, 추천 읽기는 참고용)
const CHECK_DELAY_MS = 400

export default function PronunciationPanel({ pron, sceneN, disabled, blocked, onCheck, onSave, onGoScene }) {
  const [open, setOpen] = useState(null) // {word, hints}: 고치는 낱말과 추천 읽기들 (용어 추천 목록, 한 글자씩)
  const [value, setValue] = useState('')
  const [check, setCheck] = useState(null) // {value, result}
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [typed, setTyped] = useState('') // 낱말 직접 등록 (표시되지 않은 낱말: 엔진이 이상하게 읽는 한국어 등)
  const inputRef = useRef(null)

  useEffect(() => { setOpen(null) }, [sceneN]) // 다른 씬으로 가면 닫는다

  const unsure = pron ? pron.unsure : []
  const glossary = pron ? pron.glossary : {}
  const scene = pron ? pron.scenes.find((s) => s.n === sceneN) : null
  const inputError = open ? readingError(value) : null

  // 읽는 법을 적는 동안: 잠깐 멈추면 어느 씬이 바뀌는지 서버에 물어본다 (저장하지 않는다)
  useEffect(() => {
    if (!open || inputError) return undefined
    const entries = { [open.word]: value.trim() }
    let stale = false
    const timer = setTimeout(() => {
      onCheck(entries).then((result) => !stale && setCheck({ value: value.trim(), result })).catch(() => {})
    }, CHECK_DELAY_MS)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [open, value, inputError, onCheck])

  if (!pron || !pron.editable || !scene) return null

  function pick(word, current) {
    if (disabled) return
    const u = unsure.find((x) => x.word === word)
    setOpen({ word, hints: u ? (u.hints || (u.hint ? [u.hint] : [])) : [] })
    setValue(glossary[word] || current || '')
    setCheck(null)
    setError('')
    setTimeout(() => inputRef.current && inputRef.current.focus(), 0)
  }

  async function save(entries) {
    setSaving(true)
    setError('')
    const err = await onSave(entries)
    setSaving(false)
    if (err) setError(err)
    else setOpen(null)
  }

  const fresh = check && open && check.value === value.trim() ? check.result : null
  const limit = fresh && fresh.tts ? editLimitText(fresh.tts.exceeded) : null
  const canSave = open && !inputError && !saving && !disabled && !blocked && !limit && !(fresh && !fresh.ok)
  const segments = speechSegments(scene, unsure.map((u) => u.word))
  const sceneUnsure = unsure.filter((u) => u.scenes.includes(sceneN))

  return (
    <section className="pron" aria-labelledby="pron-title">
      <h4 id="pron-title" className="pron-title">목소리가 읽는 글</h4>
      <p className="pron-speech">
        {segments.map((s, k) => (s.kind === 'plain'
          ? <span key={k}>{s.text}</span>
          : (
            <button key={k} type="button" className={`pron-word is-${s.kind}`} disabled={disabled}
              title={s.kind === 'replaced' ? `${s.word} → ${s.say}` : '읽는 법 확인이 필요해요'}
              aria-pressed={Boolean(open && open.word === s.word)} onClick={() => pick(s.word, s.say)}>
              {s.text}
            </button>
          )))}
      </p>
      <p className="muted pron-legend">
        <span className="pron-word is-replaced">파란 글</span> 읽는 법을 바꾼 낱말 ·{' '}
        <span className="pron-word is-unsure">노란 밑줄</span> 읽는 법 확인이 필요한 낱말 (누르면 고칠 수 있어요)
        {sceneUnsure.length === 0 && ' · 이 씬에는 확인할 낱말이 없어요'}
      </p>

      {open && (
        <div className="pron-editor">
          <label htmlFor="pron-reading"><b>{open.word}</b> 읽는 법</label>
          <div className="pron-row">
            <input id="pron-reading" ref={inputRef} value={value} maxLength={60} disabled={saving || disabled}
              onChange={(e) => { setValue(e.target.value); setError('') }}
              onKeyDown={(e) => { if (e.key === 'Enter' && canSave) save({ [open.word]: value.trim() }) }} />
            {open.hints.map((h) => (
              <button key={h} type="button" className="chip" aria-pressed={value.trim() === h} disabled={saving || disabled} onClick={() => setValue(h)}>
                {h}
              </button>
            ))}
          </div>
          <p className="muted pron-note">
            {open.hints.length > 0 && '추천 읽기는 참고용이에요. 맞는 걸 누르거나 직접 적어 주세요. '}
            대본과 자막은 그대로 <b>{open.word}</b>로 나오고, 목소리만 이렇게 읽어요.
          </p>
          {inputError && value && <p className="error-text">{inputError}</p>}
          {fresh && fresh.ok && <p className="pron-note">{scenesText(fresh.scenes)}{fresh.tts && fresh.tts.new_chars ? ` (새 음성 ${fresh.tts.new_chars}자)` : ''}</p>}
          {fresh && !fresh.ok && <p className="error-text">읽는 법을 확인해 주세요 (영어 낱말은 영어로 시작, 읽는 법은 비워 둘 수 없어요)</p>}
          {limit && <p className="error-text">{limit}</p>}
          {blocked && <p className="error-text">{blocked}</p>}
          {error && <p className="error-text" role="alert">{error}</p>}
          <p className="actions pron-actions">
            {glossary[open.word] !== undefined && (
              <button type="button" className="ghost" disabled={saving || disabled || Boolean(blocked)} onClick={() => save({ [open.word]: null })}>
                등록한 읽는 법 지우기
              </button>
            )}
            <button type="button" className="ghost" disabled={saving} onClick={() => setOpen(null)}>취소</button>
            <button type="button" className="primary" disabled={!canSave} onClick={() => save({ [open.word]: value.trim() })}>
              {saving ? '저장하는 중…' : fresh && fresh.ok && !fresh.scenes.length ? '저장' : '저장하고 다시 만들기'}
            </button>
          </p>
        </div>
      )}

      <form className="pron-row pron-typed" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) { pick(typed.trim()); setTyped('') } }}>
        <label htmlFor="pron-typed" className="muted">표시되지 않은 낱말도 고칠 수 있어요</label>
        <input id="pron-typed" value={typed} maxLength={40} placeholder="예: 넣으면, ElevenLabs" disabled={disabled}
          onChange={(e) => setTyped(e.target.value)} />
        <button type="submit" className="chip" disabled={disabled || !typed.trim()}>읽는 법 정하기</button>
      </form>

      <details className="pron-all">
        <summary>등록한 읽는 법 {Object.keys(glossary).length}개 · 확인이 필요한 낱말 {unsure.length}개</summary>
        {Object.keys(glossary).length > 0 && (
          <ul className="pron-list" aria-label="등록한 읽는 법">
            {Object.entries(glossary).map(([w, say]) => (
              <li key={w}>
                <button type="button" className="pron-word is-replaced" disabled={disabled} onClick={() => pick(w, say)}>{w}</button>
                <span className="muted"> → {say}</span>
              </li>
            ))}
          </ul>
        )}
        {unsure.length > 0 && (
          <ul className="pron-list" aria-label="확인이 필요한 낱말">
            {unsure.map((u) => (
              <li key={u.word}>
                <button type="button" className="pron-word is-unsure" disabled={disabled}
                  onClick={() => (u.scenes.includes(sceneN) ? pick(u.word) : onGoScene(u.scenes[0]))}>
                  {u.word}
                </button>
                <span className="muted"> 씬 {u.scenes.join(', ')}{(u.hints || []).length ? ` · 추천 ${u.hints.join(' / ')}` : ''}</span>
              </li>
            ))}
          </ul>
        )}
      </details>
    </section>
  )
}
