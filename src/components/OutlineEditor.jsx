import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { saveOutline } from '../api'
import { errorText, outlineEditAllOpen, outlineEditHasDoneButtons, pointMarkLabel, sentenceEnd, sourceLabel } from '../lib/format'
import {
  LIMITS, draftFromView, draftMark, draftToBody, dropBlankNew, fieldId, move, moveTo, newObjective, newPicked, newSection, oneLine, validateDraft,
} from '../lib/outlineEdit'

// 목차 확인 화면 안에서 바로 고치기 (흐름 B): 확인 화면과 같은 카드 모양에서 글이 입력 칸으로 바뀐다.
// 편집 칸은 이미 불러온 GET /outline/edit 결과(view)로 채운다 (열 때 서버를 다시 부르지 않는다).
// 저장하면 onSaved(목차·표시 다시 읽기), 그사이 목차가 바뀌었으면 onChanged, 취소하면 onCancel (고친 내용은 버린다).
// focus: 확인 화면에서 연필을 누른 박스 ('objectives', 섹션 번호, 'new-section' = 새 섹션을 붙여 연다).
// 주면 그 박스만 입력 칸이 되고 나머지(강의 제목 포함)는 확인 화면처럼 글로만 보인다. 열면 그 박스로 화면을 옮기고 첫 칸에 커서를 둔다.
// 저장은 그대로 목차 전체를 보낸다 (안 연 박스는 바뀌지 않는다). 연 박스 오른쪽 아래 [취소] [완료]로 닫는다 ([완료] = 저장).
// focus 가 없으면 예전처럼 전부 입력 칸이고 맨 아래 [취소] [저장].
// 핵심 내용은 직접 새로 쓰지 않고 [+ 자료에서 고르기]로만 더한다 (목차가 인용하지 않은 원문 조각, view.unused_sources). 섹션 추가도 없다 (11/26)

const ICON_PATHS = {
  up: 'M6 15l6-6 6 6',
  down: 'M6 9l6 6 6-6',
  remove: 'M6 6l12 12M18 6L6 18',
  upTwice: 'M17 11l-5-5-5 5M17 18l-5-5-5 5',
  downTwice: 'M7 6l5 5 5-5M7 13l5 5 5-5',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6',
}
const Icon = ({ name }) => (
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
    fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d={ICON_PATHS[name]} />
  </svg>
)
const IconButton = ({ id, icon, label, disabled, onClick }) => (
  <button type="button" id={id} className="outline-edit-icon" aria-label={label} title={label} disabled={disabled} onClick={onClick}>
    <Icon name={icon} />
  </button>
)

// 한 줄 글을 고치는 칸: 길면 칸 안에서 여러 줄로 보이고(자동 높이), 줄바꿈은 들어가지 않는다 (onChange 는 글을 받는다).
// Enter 는 입력 끝내기(포커스 빼기, 값은 이미 반영됨), Esc 는 이번에 들어오기 전 값으로 되돌리고 끝내기.
// onEnter 를 주면 Enter 는 포커스 빼기 대신 onEnter (새로 추가한 섹션의 [완료]).
// Shift+Enter 는 줄바꿈 대신 onShiftEnter (아래에 새 칸. 서버가 줄바꿈을 거절하고 outline.md 는 한 줄에 항목 하나). 없으면 무시.
// 한글 조합 중의 키는 건드리지 않는다: 조합을 끝내는 Enter 를 막거나 그때 포커스를 빼면 마지막 글자가 두 번 들어가거나 빠진다.
// 저장은 [저장] 버튼으로만 한다 (Enter 는 서버를 부르지 않는다). 빈 칸은 저장할 때 화면 검사가 알려 준다.
function LineField({ value, onChange, onShiftEnter, onEnter, ...rest }) {
  const ref = useRef(null)
  const before = useRef(value)

  const fit = () => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`
  }
  useLayoutEffect(fit, [value])
  useEffect(() => {
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [])

  function onKeyDown(e) {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return
    if (e.key === 'Enter') {
      e.preventDefault()
      if (!e.shiftKey) { if (onEnter) onEnter(); else e.currentTarget.blur() }
      else onShiftEnter?.()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      if (value !== before.current) onChange(before.current)
      e.currentTarget.blur()
    }
  }

  return (
    <textarea
      ref={ref} rows={1} value={value} onKeyDown={onKeyDown} {...rest}
      onFocus={() => { before.current = value }}
      onChange={(e) => onChange(oneLine(e.target.value))}
    />
  )
}

const FLASH_MS = 1000 // 옮긴 섹션 카드 강조 시간
const cardId = (key) => `outline-edit-card-${key}`
const sectionButtonId = (key, which) => `outline-edit-${key}-${which}`
const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

// 자료에서 고르기 목록: 목차에 안 들어간 원문 조각마다 한 줄 (앞부분만, 누르면 전체) + 동그란 [+] (누르면 그 섹션 끝에 첫 문장을 넣는다).
// 문장에 커서를 올리면 글자만 진하게, [+]는 커서가 버튼 위일 때만 한 단계 어두운 회색 (styles.css .outline-pick-*)
function PickList({ id, items, disabled, full, onPick }) {
  const [open, setOpen] = useState(() => new Set()) // 전체를 펼친 조각 id
  const toggle = (key) => setOpen((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n })
  return (
    <div className="outline-pick" id={id}>
      {items.length === 0
        ? <p className="outline-pick-empty">목차에 안 들어간 자료가 없어요.</p>
        : <p className="outline-pick-title">목차에 안 들어간 자료 {items.length}곳</p>}
      {full && items.length > 0 && <p className="outline-pick-empty">이 섹션은 핵심 내용이 {LIMITS.points}개라 더 넣을 수 없어요.</p>}
      {items.length > 0 && (
        <ul className="outline-pick-list">
          {items.map((u) => (
            <li key={u.id} className="outline-pick-item">
              <button type="button" className="outline-pick-text" aria-expanded={open.has(u.id)} title="눌러서 전체 보기" onClick={() => toggle(u.id)}>
                <span className="outline-pick-loc">{sourceLabel(u.label)} ·</span>{u.text}
              </button>
              <button type="button" className="chip outline-pick-add" aria-label="목차에 넣기" title="목차에 넣기" disabled={disabled || full} onClick={() => onPick(u)}>
                <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M12 5v14M5 12h14" /></svg>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function OutlineEditor({ jobId, view, focus, onCancel, onSaved, onChanged, onDirtyChange }) {
  const [draft, setDraft] = useState(() => {
    const d = draftFromView(view)
    return focus === 'new-section' ? { ...d, sections: [...d.sections, newSection()] } : d
  })
  // 저장하지 않은 수정이 있는지 App 에 알린다 (브라우저 뒤로가기·상단 바에서 나갈 때 묻는다). 닫히면 없음으로
  const initial = useRef(null)
  if (initial.current === null) initial.current = JSON.stringify(draft)
  const dirty = JSON.stringify(draft) !== initial.current
  useEffect(() => { if (onDirtyChange) onDirtyChange(dirty) }, [dirty]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { if (onDirtyChange) onDirtyChange(false) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // 입력 칸으로 연 섹션들 (연필을 누른 섹션 + 이번에 추가한 섹션)
  const [openKeys, setOpenKeys] = useState(() => {
    const sec = focus === 'new-section' ? draft.sections[draft.sections.length - 1] : typeof focus === 'number' ? draft.sections[focus] : null
    return new Set(sec ? [sec.key] : [])
  })
  // 열어 둔 박스가 하나도 안 남으면 (직접 추가한 섹션만 열었다가 지운 경우) 전체 편집으로 넘어가 남은 섹션·항목의 버튼을 그대로 쓰게 한다
  const allOpen = outlineEditAllOpen({ focus, sections: draft.sections, openKeys })
  const objectivesOpen = allOpen || focus === 'objectives'
  const sectionOpen = (key) => allOpen || openKeys.has(key)
  const [error, setError] = useState(null) // { code, field }
  const [saving, setSaving] = useState(false)
  const [confirmKey, setConfirmKey] = useState(null) // 삭제를 묻고 있는 섹션
  const [flashKey, setFlashKey] = useState(null) // 방금 옮긴 섹션
  const flashTimer = useRef(null)
  const after = useRef(null) // 다음 그리기 뒤: { focus: [입력 칸·버튼 id, 앞에서부터 누를 수 있는 것], scroll: 카드 id }

  useEffect(() => {
    if (error && error.field) document.getElementById(error.field)?.focus()
  }, [error])

  useEffect(() => {
    const next = after.current
    if (!next) return
    after.current = null
    if (next.scroll) document.getElementById(next.scroll)?.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'nearest' })
    const el = (next.focus || []).map((id) => document.getElementById(id)).find((e) => e && !e.disabled)
    el?.focus({ preventScroll: Boolean(next.scroll) })
  })

  useEffect(() => () => clearTimeout(flashTimer.current), [])

  useEffect(() => {
    const sec = allOpen ? null : draft.sections.find((s) => openKeys.has(s.key))
    const id = sec ? fieldId(sec.key) : focus === 'objectives' && draft.objectives[0] ? fieldId(draft.objectives[0].key) : null
    if (sec) document.getElementById(cardId(sec.key))?.scrollIntoView({ block: 'start', behavior: reducedMotion() ? 'auto' : 'smooth' })
    const el = document.getElementById(id)
    el?.focus({ preventScroll: Boolean(sec) })
    if (el && el.setSelectionRange) el.setSelectionRange(el.value.length, el.value.length) // 커서는 글 맨 끝에
  }, []) // eslint-disable-line react-hooks/exhaustive-deps -- 열 때 한 번만

  const update = (fn) => { setDraft((d) => fn(d)); setError(null) }
  const setSection = (si, fn) => update((d) => ({ ...d, sections: d.sections.map((s, i) => (i === si ? fn(s) : s)) }))
  const setPoints = (si, fn) => setSection(si, (s) => ({ ...s, points: fn(s.points) }))

  // 섹션 옮기기 (위·아래 버튼): 옮긴 카드를 잠깐 강조하고 그 위치로 화면을 옮긴다.
  // 포커스는 같은 버튼에 둔다 (끝에 닿아 못 누르면 반대 버튼). 마우스로 끌어 옮기기는 연필을 누르기 전 확인 화면(OutlinePanel)에서 한다.
  function moveSectionTo(from, to, key, focusIds) {
    if (from === to) return
    after.current = { scroll: cardId(key), focus: focusIds || [] }
    update((d) => ({ ...d, sections: moveTo(d.sections, from, to) }))
    setFlashKey(key)
    clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => setFlashKey(null), FLASH_MS)
  }
  function moveSection(si, key, delta) {
    const which = delta < 0 ? 'up' : 'down'
    moveSectionTo(si, si + delta, key, [sectionButtonId(key, which), sectionButtonId(key, delta < 0 ? 'down' : 'up')])
  }

  function askRemoveSection(key) {
    after.current = { focus: [`${cardId(key)}-keep`] }
    setConfirmKey(key)
  }
  function keepSection(key) {
    after.current = { focus: [sectionButtonId(key, 'remove')] }
    setConfirmKey(null)
  }
  function removeSection(key) {
    setConfirmKey(null)
    update((d) => ({ ...d, sections: d.sections.filter((x) => x.key !== key) }))
  }

  // Shift+Enter 로 새 칸: 목록의 at 자리에 넣고 커서를 옮긴다. 개수 상한이면 만들지 않고 화면 검사 문구로 알린다.
  function addBelow(list, limit, field, insert) {
    if (list.length >= limit) { setError({ code: 'outline_too_many', field }); return }
    const item = insert()
    after.current = { focus: [fieldId(item.key)] }
  }
  const objectiveBelow = (i, key) => addBelow(draft.objectives, LIMITS.objectives, fieldId(key), () => {
    const o = newObjective()
    update((d) => ({ ...d, objectives: [...d.objectives.slice(0, i + 1), o, ...d.objectives.slice(i + 1)] }))
    return o
  })
  // 자료에서 고르기: 섹션 끝에 고른 조각을 핵심 내용으로 넣고 그 칸에 커서 (고친 줄에서 바로 줄여 쓸 수 있게). 이미 고른 조각은 목록에서 뺀다
  const [pickOpen, setPickOpen] = useState(null) // 목록을 펼친 섹션 key
  const pickedIds = new Set(draft.sections.flatMap((s) => s.points.map((p) => p.source).filter(Boolean)))
  const pool = (view.unused_sources || []).filter((u) => !pickedIds.has(u.id))
  const pick = (si, item) => addBelow(draft.sections[si].points, LIMITS.points, fieldId(draft.sections[si].key), () => {
    const p = newPicked(item)
    setPoints(si, (ps) => [...ps, p])
    return p
  })

  async function save() {
    const cleaned = dropBlankNew(draft)
    const problem = validateDraft(cleaned, view)
    if (problem) { setDraft(cleaned); setError(problem); return }
    setSaving(true)
    setError(null)
    try {
      await saveOutline(jobId, draftToBody(cleaned, view.base_sha256))
    } catch (e) {
      if (e.code === 'outline_changed') { onChanged(); return }
      setError({ code: e.code, field: null })
      setSaving(false)
      return
    }
    onSaved()
  }

  const invalid = (id) => (error && error.field === id ? true : undefined)
  // 연 박스 오른쪽 아래 닫기 버튼 (박스만 열었을 때)
  const boxDone = !allOpen && (
    <div className="outline-box-done">
      <button type="button" className="ghost" disabled={saving} onClick={onCancel}>취소</button>
      <button type="button" className="primary" disabled={saving} onClick={save}>{saving ? '저장 중…' : '완료'}</button>
    </div>
  )
  // 학습 목표·핵심 내용 줄의 작은 아이콘 버튼 (평소엔 흐리게, 줄에 마우스를 올리거나 입력 중이면 진하게)
  const rowButtons = (list, i, onMove, onRemove) => (
    <span className="outline-edit-icons">
      <IconButton icon="up" label="위로 옮기기" disabled={saving || i === 0} onClick={() => onMove(-1)} />
      <IconButton icon="down" label="아래로 옮기기" disabled={saving || i === list.length - 1} onClick={() => onMove(1)} />
      <IconButton icon="remove" label="삭제" disabled={saving} onClick={onRemove} />
    </span>
  )

  return (
    <>
      {allOpen ? (
        <div className="field outline-edit-title">
          <label htmlFor={fieldId('title')}>강의 제목</label>
          <LineField
            id={fieldId('title')} value={draft.title} disabled={saving} aria-invalid={invalid(fieldId('title'))}
            onChange={(text) => update((d) => ({ ...d, title: text }))}
          />
        </div>
      ) : (
        <h3 className="outline-heading">{draft.title}</h3>
      )}
      <p className="muted">
        분량 {view.minutes}분 · 섹션 {draft.sections.length}개
      </p>

      {!objectivesOpen ? (
        draft.objectives.length > 0 && (
          <div className="outline-block">
            <h4 className="outline-label">학습 목표</h4>
            <ul className="outline-points">
              {draft.objectives.map((o) => <li key={o.key}>{sentenceEnd(o.text)}</li>)}
            </ul>
          </div>
        )
      ) : (
      <div className="outline-block">
        <h4 className="outline-label">학습 목표</h4>
        <ul className="outline-edit-list">
          {draft.objectives.map((o, i) => (
            <li key={o.key} className="outline-edit-row">
              <LineField
                id={fieldId(o.key)} value={o.text} disabled={saving} aria-label={`학습 목표 ${i + 1}`}
                aria-invalid={invalid(fieldId(o.key))} onShiftEnter={() => objectiveBelow(i, o.key)}
                onChange={(text) => update((d) => ({ ...d, objectives: d.objectives.map((x) => (x.key === o.key ? { ...x, text } : x)) }))}
              />
              {rowButtons(draft.objectives, i,
                (delta) => update((d) => ({ ...d, objectives: move(d.objectives, i, delta) })),
                () => update((d) => ({ ...d, objectives: d.objectives.filter((x) => x.key !== o.key) })))}
            </li>
          ))}
        </ul>
        <button
          type="button" className="outline-edit-add" disabled={saving || draft.objectives.length >= LIMITS.objectives}
          onClick={() => update((d) => ({ ...d, objectives: [...d.objectives, newObjective()] }))}
        >+ 학습 목표 추가</button>
        {boxDone}
      </div>
      )}

      <ol className="outline-sections">
        {draft.sections.map((sec, si) => (!sectionOpen(sec.key) ? (
          <li key={sec.key} id={cardId(sec.key)} className={`outline-block${flashKey === sec.key ? ' outline-edit-card is-moved' : ''}`}>
            <h4 className="outline-label">{si + 1}. {sec.title}</h4>
            <ul className="outline-points">
              {sec.points.map((p) => {
                const mark = draftMark(p)
                return (
                  <li key={p.key}>
                    {p.text}
                    {mark && <span className={`mark-tag${mark === 'added' ? ' is-added' : ''}`}>{pointMarkLabel(mark)}</span>}
                  </li>
                )
              })}
            </ul>
          </li>
        ) : (
          <li key={sec.key} id={cardId(sec.key)} className={`outline-block outline-edit-card${flashKey === sec.key ? ' is-moved' : ''}`}>
            <div className="outline-edit-section-head">
              <span className="outline-label outline-edit-number">{si + 1}.</span>
              <LineField
                id={fieldId(sec.key)} value={sec.title} disabled={saving} aria-label={`섹션 ${si + 1} 제목`}
                aria-invalid={invalid(fieldId(sec.key))}
                onChange={(text) => setSection(si, (s) => ({ ...s, title: text }))}
              />
              <span className="outline-edit-section-tools" role="group" aria-label={`섹션 ${si + 1}`}>
                <span className="outline-edit-section-word" aria-hidden="true">섹션</span>
                <IconButton id={sectionButtonId(sec.key, 'up')} icon="upTwice" label="섹션 위로 옮기기"
                  disabled={saving || si === 0} onClick={() => moveSection(si, sec.key, -1)} />
                <IconButton id={sectionButtonId(sec.key, 'down')} icon="downTwice" label="섹션 아래로 옮기기"
                  disabled={saving || si === draft.sections.length - 1} onClick={() => moveSection(si, sec.key, 1)} />
                <IconButton id={sectionButtonId(sec.key, 'remove')} icon="trash" label="섹션 삭제"
                  disabled={saving || confirmKey === sec.key} onClick={() => askRemoveSection(sec.key)} />
              </span>
            </div>

            {confirmKey === sec.key && (
              <div className="outline-edit-confirm" role="group" aria-label="섹션 삭제 확인">
                <p role="status">이 섹션과 핵심 내용 {sec.points.length}개를 삭제할까요?</p>
                <button type="button" id={`${cardId(sec.key)}-keep`} className="outline-edit-add" onClick={() => keepSection(sec.key)}>취소</button>
                <button type="button" className="outline-edit-add is-danger" onClick={() => removeSection(sec.key)}>삭제</button>
              </div>
            )}

            <ul className="outline-edit-list outline-edit-points">
              {sec.points.map((p, pi) => {
                const mark = draftMark(p)
                return (
                  <li key={p.key}>
                    <div className="outline-edit-row">
                      <LineField
                        id={fieldId(p.key)} value={p.text} disabled={saving} aria-label={`섹션 ${si + 1} 핵심 내용 ${pi + 1}`}
                        aria-invalid={invalid(fieldId(p.key))}
                        onChange={(text) => setPoints(si, (ps) => ps.map((x) => (x.key === p.key ? { ...x, text } : x)))}
                      />
                      {rowButtons(sec.points, pi,
                        (delta) => setPoints(si, (ps) => move(ps, pi, delta)),
                        () => setPoints(si, (ps) => ps.filter((x) => x.key !== p.key)))}
                    </div>
                    {mark && (
                      <div className="outline-edit-tags">
                        {mark && <span className={`mark-tag${mark === 'added' ? ' is-added' : ''}`}>{pointMarkLabel(mark)}</span>}
                        {p.source && p.sources[0] && <span className="source-tag">{sourceLabel(p.sources[0])}</span>}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
            <div className="outline-edit-points">
              <button
                type="button" className="outline-edit-add" disabled={saving} aria-expanded={pickOpen === sec.key}
                aria-controls={`${cardId(sec.key)}-pick`} onClick={() => setPickOpen((k) => (k === sec.key ? null : sec.key))}
              >{pickOpen === sec.key ? '자료 목록 닫기' : '+ 자료에서 고르기'}</button>
            </div>
            {pickOpen === sec.key && (
              <PickList id={`${cardId(sec.key)}-pick`} items={pool} disabled={saving} full={sec.points.length >= LIMITS.points}
                onPick={(item) => pick(si, item)} />
            )}
            {boxDone}
          </li>
        )))}
      </ol>

      {error && <p className="error-text" role="alert">{errorText(error.code)}</p>}
      {(allOpen || !outlineEditHasDoneButtons({ allOpen, objectivesOpen, sections: draft.sections, openKeys })) && (
        <div className="actions">
          <button type="button" disabled={saving} onClick={onCancel}>취소</button>
          <button type="button" className="primary" disabled={saving} onClick={save}>
            {saving ? '저장 중…' : '저장'}
          </button>
        </div>
      )}
    </>
  )
}
