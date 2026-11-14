import { useEffect, useRef, useState } from 'react'
import { getGlossary, getGlossaryHints, saveGlossary } from '../api'
import { errorText } from '../lib/format'
import { readAloud, stopReading } from '../lib/glossarySpeak'
import { COLUMNS, GLOSSARY_LIMITS, SAY_NOTE, LEAVE_TEXT, buildEntries, deleteEntries, entryError, filterEntries, glossaryErrorText, hasUnsaved, saveEntries, sortEntries } from '../lib/glossaryEdit'

// 나만의 용어 사전: 낱말 → 읽는 법(목소리) 표 (GET/POST /api/glossary). 로그인한 사용자마다 따로 저장된다.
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
  const [query, setQuery] = useState('') // 목록 검색어
  const [hints, setHints] = useState([]) // [새 용어 추가] 낱말의 추천 읽는 법
  const [listening, setListening] = useState(null) // 미리 듣는 중인 줄: {id, loading}
  const [voiceNote, setVoiceNote] = useState('') // 브라우저 음성으로 대신 읽었을 때 한 줄 안내
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false; stopReading() } }, [])
  useEffect(() => {
    getGlossary()
      .then((d) => { if (alive.current) { setGlossary(buildEntries(d.glossary, d.display)); setMax(d.max_entries || GLOSSARY_LIMITS.entries) } })
      .catch((e) => alive.current && setLoadError(errorText(e.code)))
  }, [])

  // 낱말을 적으면 잠깐 기다렸다가 추천 읽는 법을 받는다 (발음 교정의 추천과 같은 목록). 실패하면 추천 없이 그냥 둔다
  const hintWord = draft.word.trim()
  useEffect(() => {
    setHints([])
    if (!hintWord || hintWord.length > GLOSSARY_LIMITS.word) return undefined
    let stale = false
    const t = setTimeout(() => {
      getGlossaryHints(hintWord).then((d) => { if (!stale && alive.current) setHints(d.hints || []) }).catch(() => {})
    }, 300)
    return () => { stale = true; clearTimeout(t) }
  }, [hintWord])
  const shownHints = hints.filter((h) => h !== draft.say.trim())

  // ▶ 미리 듣기: 같은 줄을 다시 누르면 멈춘다. id 는 줄 구분 ('new' = 추가 칸, 그 밖에는 낱말)
  async function listen(id, say) {
    const text = (say || '').trim()
    if (!text) return
    if (listening && listening.id === id) { stopReading(); setListening(null); return }
    setError('')
    setListening({ id, loading: true })
    try {
      const how = await readAloud(text, () => { if (alive.current) setListening((cur) => (cur && cur.id === id ? null : cur)) })
      if (!alive.current) return
      if (how) setListening((cur) => (cur && cur.id === id ? { id, loading: false } : cur))
      setVoiceNote(how === 'browser' ? '지금은 연습용 서버라 브라우저 목소리로 대신 읽었어요. 실제 영상 목소리와 조금 다를 수 있어요' : '')
    } catch (e) {
      if (!alive.current) return
      setListening(null)
      setError(errorText(e.code, e.exceeded))
    }
  }
  const listenButton = (id, say, label) => {
    const on = listening && listening.id === id
    return (
      <button type="button" className={`glossary-listen${on ? ' is-on' : ''}`} disabled={!(say || '').trim()} onClick={() => listen(id, say)}
        aria-label={on ? `${label} 멈추기` : `${label} 들어 보기`} title={on ? '멈추기' : '읽는 법 들어 보기'}>
        <span aria-hidden="true">{on ? (listening.loading ? '…' : '■') : '▶'}</span>
      </button>
    )
  }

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

  // 저장하지 않은 입력이 있으면 [뒤로가기]에서만 한 번 묻는다 (상단 바·브라우저 뒤로가기는 예전 방식 그대로).
  // onBack: 용어 사전을 열기 직전 화면으로 (App 이 정한다. 주소로 바로 들어왔으면 메인)
  function leave() {
    if (hasUnsaved(draft, editing, editValues, glossary || {}) && !window.confirm(LEAVE_TEXT)) return
    onBack()
  }

  const allRows = glossary ? sortEntries(glossary) : []
  const rows = filterEntries(allRows, query)
  const count = glossary ? Object.keys(glossary).length : 0 // 내역 제목 옆 숫자
  const style = { '--cols': COLUMNS.length }
  return (
    <section className="panel glossary-page" aria-labelledby="glossary-title" style={style}>
      {onBack && <button type="button" className="chip glossary-back" onClick={leave}>← 뒤로가기</button>}
      <h2 id="glossary-title" className="panel-title">나만의 용어 사전</h2>
      <p className="muted glossary-intro">영어나 전문 용어의 발음을 등록해 두면, 앞으로 만드는 영상의 목소리가 그대로 읽어요.</p>

      {/* ① 설명: 예시 한 줄 + 적용 안내 + 글자 수 규칙 */}
      <div className="glossary-block glossary-guide">
        <p className="glossary-example" aria-label="예시: CNS 는 씨엔에스 로 읽어요">
          <span className="glossary-example-label">예시</span>
          <span className="glossary-example-word">CNS</span>
          <span className="glossary-example-arrow" aria-hidden="true">→</span>
          <span className="glossary-example-say">씨엔에스</span>
        </p>
        <p className="glossary-note">{SAY_NOTE}</p>
        <p className="muted glossary-limits">낱말은 {GLOSSARY_LIMITS.word}자, 읽는 법은 {GLOSSARY_LIMITS.say}자까지, {'{ }'} 는 쓸 수 없어요</p>
      </div>

      {/* ② 작성: 새 용어 추가 */}
      <div className="glossary-block">
        <h3 className="glossary-block-title">새 용어 추가</h3>
        <form className="glossary-add glossary-grid" onSubmit={add} aria-label="용어 추가">
          <Fields values={draft} onChange={setDraft} disabled={saving || !glossary} idPrefix="glossary-new" />
          <div className="glossary-actions">
            {listenButton('new', draft.say, '적은 읽는 법')}
            <button type="submit" className="primary" disabled={saving || !glossary}>추가</button>
          </div>
        </form>
        {shownHints.length > 0 && (
          <p className="glossary-hints">
            <span className="glossary-hints-label">추천 읽는 법</span>
            {shownHints.map((h) => (
              <button key={h} type="button" className="chip glossary-hint" disabled={saving} onClick={() => setDraft({ ...draft, say: h })}>{h}</button>
            ))}
          </p>
        )}
        {voiceNote && <p className="muted glossary-voice-note">{voiceNote}</p>}
        {error && <p className="error-text glossary-error" role="alert">{error}</p>}
        {loadError && <p className="error-text glossary-error" role="alert">{loadError}</p>}
      </div>

      {/* ③ 내역: 등록한 용어 표 */}
      <div className="glossary-block glossary-list-block">
        <div className="glossary-list-top">
          <h3 className="glossary-block-title">
            등록한 용어{glossary && <span className="glossary-block-count">{count}</span>}
          </h3>
          {allRows.length > 0 && (
            <input type="search" className="glossary-search" value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder="낱말이나 읽는 법 검색" aria-label="등록한 용어 검색" autoComplete="off" />
          )}
        </div>
        {allRows.length > 0 && rows.length === 0 && <p className="muted glossary-empty">'{query.trim()}'에 맞는 용어가 없어요.</p>}
        {glossary && allRows.length === 0 && <p className="muted glossary-empty">아직 등록한 용어가 없어요. 위에 낱말과 읽는 법을 적고 [추가]를 눌러 보세요.</p>}
        {rows.length > 0 && (
          <ul className="glossary-list">
            <li className="glossary-grid glossary-head" aria-hidden="true">
              {COLUMNS.map((c) => <span key={c.key}>{c.label}</span>)}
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
                  <span key={c.key} className="glossary-value" data-label={c.label}>{r[c.key] || '—'}</span>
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
                      {listenButton(r.word, r.say, `${r.word} 읽는 법`)}
                      <button type="button" disabled={saving} onClick={() => startEdit(r)} aria-label={`${r.word} 수정`}>수정</button>
                      <button type="button" disabled={saving} onClick={() => { setError(''); setRemoving(r.word) }} aria-label={`${r.word} 삭제`}>삭제</button>
                    </>
                  )}
                </div>
              </li>
            )))}
          </ul>
        )}
      </div>
    </section>
  )
}
