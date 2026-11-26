// 목차 편집 (흐름 B, 확인 화면의 수정하기): 편집 중인 목차(draft)를 만들고, 저장 전에 검사하고, 저장 본문으로 바꾸는 순수 함수.
// 한도는 서버(server/api/outline_edit.py)와 같다. 서버가 다시 검사하므로 여기 검사는 미리 알려 주는 용도.

export const LIMITS = {
  title: 100, objective: 100, sectionTitle: 60, point: 60,
  sections: 8, points: 8, objectives: 6,
}
const OBJECTIVES_HEADING = '학습 목표' // outline.md 에서 학습 목표 제목과 구별되지 않아 섹션 제목으로 쓸 수 없다
const BAD_CHAR = /[\p{C}\u2028\u2029]/u // 줄바꿈·제어 문자 (outline.md 의 한 줄에 들어가지 않는 글자)

let nextKey = 0
const newKey = () => `k${++nextKey}` // 화면 목록용 key (순서를 바꿔도 입력 칸이 섞이지 않게)

// 입력 칸에 들어온 줄바꿈(붙여 넣기 등)은 빈칸으로 바꾼다. 칸은 여러 줄로 보여도 글은 한 줄이다.
export const oneLine = (text) => text.replace(/[\r\n\u2028\u2029]+/g, ' ')

// 서버는 글자(코드 포인트) 수로 센다
const length = (text) => [...text].length

// GET /outline/edit 결과 → 편집 중인 목차. 원래 글(before)은 길이 예외와 "수정됨" 판단에 쓴다.
export function draftFromView(view) {
  return {
    title: view.title || '',
    objectives: (view.objectives || []).map((text) => ({ key: newKey(), text })),
    sections: (view.sections || []).map((sec) => ({
      key: newKey(),
      title: sec.title || '',
      points: (sec.points || []).map((p) => ({
        key: newKey(), text: p.text || '', from: p.id, before: p.text || '', sources: p.sources || [], mark: p.mark || null,
      })),
    })),
  }
}

export const newObjective = () => ({ key: newKey(), text: '', fresh: true })
export const newPoint = () => ({ key: newKey(), text: '', from: null, before: null, sources: [], mark: null })
// 자료에서 고르기: 목차가 인용하지 않은 원문 조각(GET /outline/edit 의 unused_sources 한 줄)을 핵심 내용으로. 처음 글은 그 조각의 첫 문장이고 출처는 그 조각.
// before 를 처음 글로 둬서, 고치지 않으면 길이 상한을 넘어도 받는다 (서버도 조각의 문장 그대로면 받는다)
export const newPicked = (item) => ({ key: newKey(), text: item.suggestion, from: null, before: item.suggestion, source: item.id, sources: [item.label], mark: 'picked' })
export const newSection = () => ({ key: newKey(), title: '', points: [newPoint()], fresh: true })

// 저장 직전: 추가만 하고 아무것도 안 쓴 칸은 빼고 저장한다 ("비어 있는 칸" 안내 대신).
// 새 핵심 내용·새 학습 목표 중 빈 것, 제목도 내용도 비어 있는 새 섹션. 원래 있던 칸을 비운 것은 그대로 둬서 검사가 알린다.
export function dropBlankNew(draft) {
  const blank = (text) => !text.trim()
  return {
    ...draft,
    objectives: draft.objectives.filter((o) => !(o.fresh && blank(o.text))),
    sections: draft.sections
      .map((s) => ({ ...s, points: s.points.filter((p) => !(p.from === null && blank(p.text))) }))
      .filter((s) => !(s.fresh && blank(s.title) && s.points.length === 0)),
  }
}

// 목록의 from 번째를 to 자리로 옮긴 새 목록 (to 는 옮긴 뒤의 자리). 같은 자리거나 범위 밖이면 그대로 (같은 목록을 돌려준다).
export function moveTo(list, from, to) {
  const ok = (n) => Number.isInteger(n) && n >= 0 && n < list.length
  if (!ok(from) || !ok(to) || from === to) return list
  const out = [...list]
  const [item] = out.splice(from, 1)
  out.splice(to, 0, item)
  return out
}

// 목록에서 i 번째를 delta(-1 위, +1 아래) 만큼 옮긴 새 목록. 끝을 넘으면 그대로. (화살표 버튼과 드래그가 같은 moveTo 를 쓴다)
export function move(list, i, delta) {
  return moveTo(list, i, i + delta)
}

// 드래그 중 포인터 높이(y)가 카드 가운데선(mids, 위에서 아래 순)들 중 어디 사이인지: 놓일 틈 번호 0..mids.length
export function dropSlot(mids, y) {
  return mids.filter((m) => m < y).length
}

// 틈 번호(slot)에 놓았을 때 옮긴 뒤의 자리 (from 보다 뒤 틈이면 빠진 자리만큼 하나 앞)
export function slotToIndex(from, slot) {
  return slot > from ? slot - 1 : slot
}

// 편집 중 표시: 자료에서 고른 항목은 자료에서 고름, 새로 쓴 항목은 출처 없음, 글을 고쳤거나 전에 고친 항목은 수정됨
export function draftMark(point) {
  if (point.source || point.mark === 'picked') return 'picked'
  if (point.from === null || point.mark === 'added') return 'added'
  if (point.text.trim() !== point.before || point.mark === 'edited') return 'edited'
  return null
}

// 저장 전 검사: 첫 문제 { code, field } 또는 null. field 는 입력 칸 id (fieldId).
// 글자 수 상한은 고치거나 새로 쓴 글에만 건다 (AI 가 쓴 글을 그대로 두면 서버도 받는다).
export function validateDraft(draft, view) {
  const titles = new Set((view.sections || []).map((s) => s.title))
  const objectives = new Set(view.objectives || [])
  const check = (text, field, limit, unchanged) => {
    if (BAD_CHAR.test(text)) return { code: 'outline_bad_char', field }
    const t = text.trim()
    if (!t) return { code: 'outline_empty', field }
    if (length(t) > limit && !unchanged(t)) return { code: 'outline_too_long', field }
    return null
  }

  let err = check(draft.title, fieldId('title'), LIMITS.title, (t) => t === view.title)
  if (err) return err
  if (draft.objectives.length === 0) return { code: 'outline_no_objectives', field: null }
  if (draft.objectives.length > LIMITS.objectives) return { code: 'outline_too_many', field: null }
  for (const o of draft.objectives) {
    err = check(o.text, fieldId(o.key), LIMITS.objective, (t) => objectives.has(t))
    if (err) return err
  }
  if (draft.sections.length === 0) return { code: 'outline_no_sections', field: null }
  if (draft.sections.length > LIMITS.sections) return { code: 'outline_too_many', field: null }
  for (const sec of draft.sections) {
    err = check(sec.title, fieldId(sec.key), LIMITS.sectionTitle, (t) => titles.has(t))
    if (err) return err
    if (sec.title.trim() === OBJECTIVES_HEADING) return { code: 'outline_reserved_title', field: fieldId(sec.key) }
    if (sec.points.length === 0) return { code: 'outline_empty_section', field: fieldId(sec.key) }
    if (sec.points.length > LIMITS.points) return { code: 'outline_too_many', field: fieldId(sec.key) }
    for (const p of sec.points) {
      err = check(p.text, fieldId(p.key), LIMITS.point, (t) => t === p.before)
      if (err) return err
    }
  }
  return null
}

export const fieldId = (key) => `outline-edit-${key}`

// 편집 중인 목차 → PUT /outline 본문 (base_sha256 은 편집을 시작할 때 읽은 목차의 해시)
export function draftToBody(draft, baseSha256) {
  return {
    base_sha256: baseSha256,
    title: draft.title.trim(),
    objectives: draft.objectives.map((o) => o.text.trim()),
    sections: draft.sections.map((sec) => ({
      title: sec.title.trim(),
      points: sec.points.map((p) => ({ text: p.text.trim(), from: p.from, ...(p.source ? { source: p.source } : {}) })),
    })),
  }
}
