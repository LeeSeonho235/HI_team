import { useEffect, useRef, useState } from 'react'
import { getGlossary, getGlossaryHints, saveGlossary } from '../api'
import { errorText } from '../lib/format'
import { readAloud, stopReading } from '../lib/glossarySpeak'
import { COLUMNS, GLOSSARY_LIMITS, LEAVE_TEXT, PAGE_SIZE, buildEntries, clampPage, pageCount, pageOfWord, deleteEntries, entryError, filterEntries, glossaryErrorText, hasUnsaved, saveEntries, sortEntries } from '../lib/glossaryEdit'
import BackIcon from './BackIcon'

// 나만의 용어 사전: 낱말 → 읽는 법(목소리) 표 (GET/POST /api/glossary). 로그인한 사용자마다 따로 저장된다.
// 칸은 lib/glossaryEdit 의 COLUMNS 로 정하고 표 모양은 CSS 변수(--cols)가 따라가서, 칸이 더 늘어도 이 파일의 틀은 그대로다.
const EMPTY = Object.fromEntries(COLUMNS.map((c) => [c.key, '']))

// 낱말 칸에서 Enter 를 누르면 저장하지 않고 다음 칸(읽는 법)으로 커서를 옮긴다. 마지막 칸의 Enter 는 지금처럼 추가·저장.
// 한글 입력 중(조합 중)의 Enter 는 글자 확정이라 건너뛴다 (안 그러면 마지막 글자가 다음 칸으로 넘어가거나 두 번 옮겨진다)
function Fields({ values, onChange, disabled, idPrefix, labelHidden, focusKey }) {
  return COLUMNS.map((c, i) => {
    const next = COLUMNS[i + 1]
    return (
      <div className="glossary-cell" key={c.key} data-col={c.key}>
        <label htmlFor={`${idPrefix}-${c.key}`} className={labelHidden ? 'sr-only' : undefined}>{c.label}</label>
        <input id={`${idPrefix}-${c.key}`} autoComplete="off" value={values[c.key]} maxLength={c.maxLength} placeholder={c.placeholder} autoFocus={focusKey === c.key}
          disabled={disabled} onChange={(e) => onChange({ ...values, [c.key]: e.target.value })}
          onKeyDown={next ? (e) => {
            if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return
            e.preventDefault()
            document.getElementById(`${idPrefix}-${next.key}`)?.focus()
          } : undefined} />
      </div>
    )
  })
}

export default function GlossaryPage({ onBack }) {
  const [glossary, setGlossary] = useState(null) // {낱말: {say, display}}
  const [max, setMax] = useState(GLOSSARY_LIMITS.entries)
  const [loadError, setLoadError] = useState('')
  const [waitOver, setWaitOver] = useState(false) // 목록을 0.5초 넘게 못 받으면 기다리지 않고 화면을 띄운다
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
  const [page, setPage] = useState(0) // 등록한 용어 목록의 쪽 (0부터, 한 쪽 PAGE_SIZE 개)
  const [jumpTo, setJumpTo] = useState(null) // 추가·수정한 낱말: 목록이 새로 오면 그 쪽으로 넘어간다
  const [flash, setFlash] = useState(null) // 방금 추가·수정한 낱말 (잠깐 연분홍으로 표시)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false; stopReading() } }, [])
  useEffect(() => {
    getGlossary()
      .then((d) => { if (alive.current) { setGlossary(buildEntries(d.glossary, d.display)); setMax(d.max_entries || GLOSSARY_LIMITS.entries) } })
      .catch((e) => alive.current && setLoadError(errorText(e.code)))
    const t = setTimeout(() => { if (alive.current) setWaitOver(true) }, 500)
    return () => clearTimeout(t)
  }, [])
  // 목록을 받아 온 뒤(또는 0.5초 뒤) 박스 전체를 한 번에 띄운다: 화면이 먼저 뜨고 [등록한 용어]만 뒤늦게 채워지면 끊겨 보여서
  const ready = glossary !== null || Boolean(loadError) || waitOver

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

  // 🔊 미리 듣기: 같은 줄을 다시 누르면 멈춘다. id 는 줄 구분 ('new' = 추가 칸, 그 밖에는 낱말)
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
        {/* 듣기 전: 스피커 아이콘 / 불러오는 중: … / 듣는 중: ■ (누르면 멈춤) */}
        {on ? <span aria-hidden="true">{listening.loading ? '…' : '■'}</span> : (
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M11 5 6 9H3v6h3l5 4Z" /><path d="M15.5 8.5a5 5 0 0 1 0 7" /><path d="M18.5 5.5a9 9 0 0 1 0 13" />
          </svg>
        )}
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
    const word = draft.word.trim()
    if (await send(saveEntries(draft))) { setDraft(EMPTY); setJumpTo(word) }
  }
  function startEdit(r) { setError(''); setRemoving(null); setEditing(r.word); setEditValues({ word: r.word, display: r.display, say: r.say }) }
  async function saveEdit(e) {
    e.preventDefault()
    const err = entryError(editValues, glossary, editing, max)
    if (err) { setError(err); return }
    const word = editValues.word.trim()
    if (await send(saveEntries(editValues, editing))) { setEditing(null); setJumpTo(word) }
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
  const pages = pageCount(rows.length)
  const current = clampPage(page, rows.length) // 지우거나 검색해서 쪽이 줄면 마지막 쪽
  const pageRows = rows.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)
  const count = glossary ? Object.keys(glossary).length : 0 // 내역 제목 옆 숫자
  // 추가·수정한 낱말이 있는 쪽으로 넘어가고 2초 동안 표시한다 (정렬 순서대로 들어가 다른 쪽에 있을 수 있어서)
  useEffect(() => {
    if (jumpTo === null || !glossary) return
    const p = pageOfWord(filterEntries(sortEntries(glossary), query), jumpTo)
    if (p !== null) { setPage(p); setFlash(jumpTo) }
    setJumpTo(null)
  }, [jumpTo, glossary, query])
  useEffect(() => {
    if (!flash) return undefined
    const t = setTimeout(() => setFlash(null), 2000)
    return () => clearTimeout(t)
  }, [flash])
  const style = { '--cols': COLUMNS.length }
  return (
    <section className={`panel glossary-page${ready ? '' : ' is-waiting'}`} aria-labelledby="glossary-title" aria-busy={!glossary && !loadError} style={style}>
      {/* 제목과 [뒤로가기]를 한 줄에: 제목은 왼쪽, 버튼은 오른쪽 */}
      <div className="glossary-title-row">
        <h2 id="glossary-title" className="panel-title">나만의 용어 사전</h2>
        {onBack && <button type="button" className="chip ghost glossary-back back-button" onClick={leave}><BackIcon />돌아가기</button>}
      </div>
      <p className="muted glossary-intro">영어나 전문 용어의 발음을 등록해 두면, 앞으로 만드는 영상의 목소리가 그대로 읽어요.</p>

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
        {/* 글자 수 규칙: 입력란 바로 아래 (예시는 입력란의 회색 글씨 "예: CNS"가 대신한다) */}
        <p className="muted glossary-limits">낱말은 {GLOSSARY_LIMITS.word}자, 읽는 법은 {GLOSSARY_LIMITS.say}자까지, {'{ }'} 는 쓸 수 없어요</p>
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
            <input type="search" className="glossary-search" value={query} onChange={(e) => { setQuery(e.target.value); setPage(0) }}
              placeholder="낱말이나 읽는 법 검색" aria-label="등록한 용어 검색" autoComplete="off" />
          )}
        </div>
        {allRows.length > 0 && rows.length === 0 && <p className="muted glossary-empty">'{query.trim()}'에 맞는 용어가 없어요.</p>}
        {glossary && allRows.length === 0 && <p className="muted glossary-empty">아직 등록한 용어가 없어요. 위에 낱말과 읽는 법을 적고 [추가]를 눌러 보세요.</p>}
        {/* 0.5초가 지나도 목록이 안 왔으면 줄 모양만 미리 그려 둔다 (도착하면 그 자리에 바로 채워져 칸 높이가 튀지 않게) */}
        {!glossary && !loadError && (
          <ul className="glossary-list glossary-skeleton" aria-hidden="true">
            {[0, 1, 2].map((i) => <li key={i} className="glossary-grid glossary-row"><span /><span /><span /></li>)}
          </ul>
        )}
        {rows.length > 0 && (
          <ul className="glossary-list">
            <li className="glossary-grid glossary-head" aria-hidden="true">
              {COLUMNS.map((c) => <span key={c.key}>{c.label}</span>)}
              <span />
            </li>
            {pageRows.map((r) => (editing === r.word ? (
              // 고치는 줄: 보던 줄 그대로 그 자리에서 글자만 입력칸이 된다 (줄 높이·글자 위치·버튼 모양 같게). 읽는 법 칸에 바로 커서, Esc 는 취소
              <li key={r.word} className="glossary-row is-editing">
                <form className="glossary-grid" onSubmit={saveEdit} aria-label={`${r.word} 고치기`}
                  onKeyDown={(e) => { if (e.key === 'Escape' && !saving) { setEditing(null); setError('') } }}>
                  <Fields values={editValues} onChange={setEditValues} disabled={saving} idPrefix="glossary-edit" labelHidden focusKey="say" />
                  <div className="glossary-actions">
                    <button type="submit" className="glossary-icon glossary-icon-save" disabled={saving} aria-label={`${r.word} 저장`} title="저장">
                      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
                    </button>
                    <button type="button" className="glossary-icon" disabled={saving} onClick={() => { setEditing(null); setError('') }} aria-label={`${r.word} 고치기 취소`} title="취소 (Esc)">
                      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg>
                    </button>
                  </div>
                </form>
              </li>
            ) : (
              <li key={r.word} className={`glossary-grid glossary-row${flash === r.word ? ' is-new' : ''}${removing === r.word ? ' is-removing' : ''}`}>
                {COLUMNS.map((c) => (
                  <span key={c.key} className="glossary-value" data-label={c.label}>{r[c.key] || '—'}</span>
                ))}
                <div className="glossary-actions">
                  {removing === r.word ? (
                    // 지울지 묻기: 글 없이 버건디 휴지통(지우기) + ✕(그만두기). 줄 바탕이 연분홍이 되어 어느 줄인지 보인다
                    <>
                      <button type="button" className="glossary-icon glossary-icon-confirm" disabled={saving} onClick={() => remove(r.word)} aria-label={`${r.word} 지우기`} title="지우기">
                        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" />
                        </svg>
                      </button>
                      <button type="button" className="glossary-icon" disabled={saving} onClick={() => setRemoving(null)} aria-label={`${r.word} 지우기 그만두기`} title="그만두기">
                        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg>
                      </button>
                    </>
                  ) : (
                    <>
                      {listenButton(r.word, r.say, `${r.word} 읽는 법`)}
                      <button type="button" className="glossary-icon" disabled={saving} onClick={() => startEdit(r)} aria-label={`${r.word} 수정`} title="수정">
                        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
                        </svg>
                      </button>
                      <button type="button" className="glossary-icon glossary-icon-delete" disabled={saving} onClick={() => { setError(''); setRemoving(r.word) }} aria-label={`${r.word} 삭제`} title="삭제">
                        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" />
                        </svg>
                      </button>
                    </>
                  )}
                </div>
              </li>
            )))}
          </ul>
        )}
        {/* 쪽 넘기기: 용어가 한 쪽(PAGE_SIZE 개)보다 많을 때만 */}
        {pages > 1 && (
          <nav className="glossary-pager" aria-label="등록한 용어 쪽 넘기기">
            <button type="button" className="glossary-pager-btn" disabled={current === 0} onClick={() => setPage(current - 1)} aria-label="이전 쪽" title="이전 쪽">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m15 18-6-6 6-6" /></svg>
            </button>
            <span className="glossary-pager-count" aria-live="polite">{current + 1} / {pages}</span>
            <button type="button" className="glossary-pager-btn" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} aria-label="다음 쪽" title="다음 쪽">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m9 18 6-6-6-6" /></svg>
            </button>
          </nav>
        )}
      </div>
    </section>
  )
}
