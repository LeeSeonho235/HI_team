import { useEffect, useRef, useState } from 'react'
import { getGlossary, saveGlossary } from '../api'
import { errorText } from '../lib/format'
import { COLUMNS, GLOSSARY_LIMITS, SAY_NOTE, LEAVE_TEXT, buildEntries, deleteEntries, entryError, glossaryErrorText, hasUnsaved, saveEntries, sortEntries } from '../lib/glossaryEdit'

// 나만의 용어 사전: 낱말 → 표시 글자(대본·자막 글자) · 읽는 법(목소리) 표 (GET/POST /api/glossary). 로그인한 사용자마다 따로 저장된다.
// 칸은 lib/glossaryEdit 의 COLUMNS 로 정하고 표 모양은 CSS 변수(--cols)가 따라가서, 칸이 더 늘어도 이 파일의 틀은 그대로다.
const EMPTY = Object.fromEntries(COLUMNS.map((c) => [c.key, '']))

function Fields({ values, onChange, disabled, idPrefix, labelHidden }) {
  return COLUMNS.map((c) => (
    <div className="glossary-cell" key={c.key} data-col={c.key}>
      <label htmlFor={`${idPrefix}-${c.key}`} className={labelHidden ? 'sr-only' : undefined}>{c.label}</label>
      <input id={`${idPrefix}-${c.key}`} autoComplete="off" value={values[c.key]} maxLength={c.maxLength} placeholder={c.placeholder}
        disabled={disabled} onChange={(e) => onChange({ ...values, [c.key]: e.target.value })} />
    </div>
  ))
}

export default function GlossaryPage({ onBack }) {
  const [glossary, setGlossary] = useState(null) // {낱말: {say, display}}
  const [max, setMax] = useState(GLOSSARY_LIMITS.entries)
  const [loadError, setLoadError] = useState('')
  const [draft, setDraft] = useState(EMPTY) // 새로 추가할 줄
  const [editing, setEditing] = useState(null) // 고치는 중인 낱말
  const [editValues, setEditValues] = useState(EMPTY)
  const [removing, setRemoving] = useState(null) // 지울지 묻는 중인 낱말
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => {
    getGlossary()
      .then((d) => { if (alive.current) { setGlossary(buildEntries(d.glossary, d.display)); setMax(d.max_entries || GLOSSARY_LIMITS.entries) } })
      .catch((e) => alive.current && setLoadError(errorText(e.code)))
  }, [])

  // 한 번 보내고 서버가 돌려준 목록으로 바꾼다. 성공하면 true
  async function send(entries) {
    setSaving(true)
    setError('')
    try {
      const d = await saveGlossary(entries)
      if (!alive.current) return false
      setGlossary(buildEntries(d.glossary, d.display))
      return true
    } catch (e) {
      if (alive.current) setError(glossaryErrorText(e.code, errorText))
      return false
    } finally {
      if (alive.current) setSaving(false)
    }
  }

  async function add(e) {
    e.preventDefault()
    const err = entryError(draft, glossary, null, max)
    if (err) { setError(err); return }
    if (await send(saveEntries(draft))) setDraft(EMPTY)
  }
  function startEdit(r) { setError(''); setRemoving(null); setEditing(r.word); setEditValues({ word: r.word, display: r.display, say: r.say }) }
  async function saveEdit(e) {
    e.preventDefault()
    const err = entryError(editValues, glossary, editing, max)
    if (err) { setError(err); return }
    if (await send(saveEntries(editValues, editing))) setEditing(null)
  }
  async function remove(word) {
    if (await send(deleteEntries(word))) setRemoving(null)
  }

  // 저장하지 않은 입력이 있으면 [메인으로]에서만 한 번 묻는다 (상단 바·브라우저 뒤로가기는 예전 방식 그대로)
  function leave() {
    if (hasUnsaved(draft, editing, editValues, glossary || {}) && !window.confirm(LEAVE_TEXT)) return
    onBack()
  }
  const back = (where) => (onBack ? <button type="button" className="chip glossary-back" onClick={leave} data-where={where}>← 메인으로</button> : null)

  const rows = glossary ? sortEntries(glossary) : []
  const style = { '--cols': COLUMNS.length }
  return (
    <section className="panel glossary-page" aria-labelledby="glossary-title" style={style}>
      {back('top')}
      <h2 id="glossary-title" className="panel-title">나만의 용어 사전</h2>
      <p className="muted">자주 쓰는 낱말을 등록해 두면, 앞으로 만드는 영상의 글자와 목소리에 자동으로 쓰여요.</p>
      <p className="glossary-note">{SAY_NOTE}</p>
      <ul className="muted glossary-help">
        {COLUMNS.filter((c) => c.note).map((c) => <li key={c.key}><strong>{c.label.replace(' (선택)', '')}</strong> — {c.note}</li>)}
        <li>표시 글자나 읽는 법 중 하나는 적어 주세요</li>
      </ul>
      <p className="muted glossary-limits">
        {glossary ? `${Object.keys(glossary).length} / ${max}개` : ''} · 낱말은 {GLOSSARY_LIMITS.word}자, 표시 글자와 읽는 법은 {GLOSSARY_LIMITS.say}자까지, { } 는 쓸 수 없어요
      </p>

      <form className="glossary-add glossary-grid" onSubmit={add} aria-label="용어 추가">
        <Fields values={draft} onChange={setDraft} disabled={saving || !glossary} idPrefix="glossary-new" />
        <div className="glossary-actions">
          <button type="submit" className="primary" disabled={saving || !glossary}>추가</button>
        </div>
      </form>
      {error && <p className="error-text" role="alert">{error}</p>}
      {loadError && <p className="error-text" role="alert">{loadError}</p>}

      {glossary && rows.length === 0 && <p className="muted">아직 등록한 용어가 없어요. 위에서 낱말과 읽는 법을 적고 [추가]를 눌러 보세요.</p>}
      {rows.length > 0 && (
        <ul className="glossary-list">
          <li className="glossary-grid glossary-head" aria-hidden="true">
            {COLUMNS.map((c) => <span key={c.key}>{c.label.replace(' (선택)', '')}</span>)}
            <span />
          </li>
          {rows.map((r) => (editing === r.word ? (
            <li key={r.word}>
              <form className="glossary-grid" onSubmit={saveEdit} aria-label={`${r.word} 고치기`}>
                <Fields values={editValues} onChange={setEditValues} disabled={saving} idPrefix="glossary-edit" labelHidden />
                <div className="glossary-actions">
                  <button type="submit" className="primary" disabled={saving}>저장</button>
                  <button type="button" disabled={saving} onClick={() => { setEditing(null); setError('') }}>취소</button>
                </div>
              </form>
            </li>
          ) : (
            <li key={r.word} className="glossary-grid glossary-row">
              {COLUMNS.map((c) => (
                <span key={c.key} className="glossary-value" data-label={c.label.replace(' (선택)', '')}>{r[c.key] || '—'}</span>
              ))}
              <div className="glossary-actions">
                {removing === r.word ? (
                  <>
                    <span className="muted">지울까요?</span>
                    <button type="button" disabled={saving} onClick={() => remove(r.word)}>지우기</button>
                    <button type="button" disabled={saving} onClick={() => setRemoving(null)}>그만두기</button>
                  </>
                ) : (
                  <>
                    <button type="button" disabled={saving} onClick={() => startEdit(r)} aria-label={`${r.word} 수정`}>수정</button>
                    <button type="button" disabled={saving} onClick={() => { setError(''); setRemoving(r.word) }} aria-label={`${r.word} 삭제`}>삭제</button>
                  </>
                )}
              </div>
            </li>
          )))}
        </ul>
      )}
      {back('bottom')}
    </section>
  )
}
