import { useEffect, useLayoutEffect, useRef, useState } from 'react'

const ORDERS = [
  { key: 'new', label: '최신순' },
  { key: 'old', label: '오래된 순' },
  { key: 'month', label: '날짜별' },
]
// 썸네일은 모두 영상 비율(16:9), 색만 카드마다 돌려 쓴다 (실행마다 같은 결과)
const TONES = ['tone-1', 'tone-2', 'tone-3', 'tone-4']
const PLACEHOLDERS = 8
const FLOW_LABELS = { doc: '문서', deck: 'PPT' } // 무엇으로 만든 영상인지
const FADE_MS = 600 // 정렬을 바꿀 때 목록이 새 순서로 다시 떠오르는 시간
const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

const time = (j) => Date.parse(j.created_at) || 0
// 만든 날의 "연-월" (내 컴퓨터 시간대 기준)
const monthOf = (j) => {
  const d = new Date(time(j))
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
const monthLabel = (key) => {
  const [y, m] = key.split('-')
  return `${y}년 ${Number(m)}월`
}

// 이 웹에서 만든 영상(직접 올린 작업 중 다 만든 것)만 카드 그리드로 보여 준다. 예시·실패·만드는 중인 작업은 뺀다.
// 최신순: 최근에 만든 영상이 위, 오래된 순: 그 반대, 날짜별: 고른 달의 영상을 위로 올리고 나머지는 최신순으로 그 아래.
// 날짜별을 누르면 그 버튼 자리가 달 고르기로 바뀌고 바로 목록이 열린다.
// 정렬을 바꾸면 목록 전체가 새 순서로 살짝 떠오르며 다시 나타난다 (카드마다 따로 움직이면 정신없어서 한 덩어리로).
// 카드는 왼쪽→오른쪽, 줄 단위로 놓는다 (눈이 읽는 순서 = 정렬 순서). 썸네일 색은 최신순 순서로 카드마다 정해 두어 자리를 옮겨도 같은 카드로 보인다.
export default function Gallery({ jobs, selectedId, onSelect, title = '둘러보기', emptyText = '아직 만든 영상이 없어요' }) {
  const [order, setOrder] = useState('new')
  const [leftMonth, setLeftMonth] = useState(false) // 날짜별에서 다른 정렬로 막 바꿨다: 날짜별 칩이 다른 칩처럼 천천히 꺼진다
  const [month, setMonth] = useState('')
  const monthRef = useRef(null)
  const monthChipRef = useRef(null)
  const fromWidth = useRef(0) // 바꾸기 직전 날짜별 자리의 폭 (칩 ↔ 달 고르기 칸): 새 폭까지 천천히 바뀌게
  const pick = (key) => {
    const leaving = order === 'month' && key !== 'month'
    const entering = order !== 'month' && key === 'month'
    const before = leaving ? monthRef.current : entering ? monthChipRef.current : null
    fromWidth.current = before ? before.offsetWidth : 0
    setLeftMonth(leaving)
    setOrder(key)
  }
  // 날짜별 자리가 칩 ↔ 달 고르기 칸으로 바뀌면 폭이 툭 바뀌어 옆 칩들이 한 번에 튀었다:
  // 그 자리의 폭을 0.4초 동안 이전 폭에서 새 폭으로 바꿔 옆 칩들도 함께 천천히 옮긴다 (들어갈 때·나올 때 같다)
  useLayoutEffect(() => {
    const el = order === 'month' ? monthRef.current : monthChipRef.current
    const from = fromWidth.current
    fromWidth.current = 0
    if (!el || !from || reducedMotion()) return
    const to = el.offsetWidth
    if (from === to) return
    el.animate([{ width: `${from}px` }, { width: `${to}px` }], { duration: 400, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' })
  }, [order])
  // 달 고르기 칸이 넓어지는 동안 목록을 열면 목록이 칸을 따라 떨린다: 다 넓어진 뒤에 연다
  useEffect(() => {
    const el = monthRef.current
    if (order !== 'month' || !el) return undefined
    el.focus()
    let stopped = false
    const open = () => {
      if (stopped) return
      try {
        el.showPicker() // 지원하는 브라우저에서만 목록을 연다
      } catch {
        // 지원하지 않으면 포커스만
      }
    }
    Promise.all(el.getAnimations().map((a) => a.finished)).then(open, open)
    return () => { stopped = true }
  }, [order])
  const made = jobs.filter((j) => j.kind !== 'example' && j.state === 'done').sort((a, b) => time(b) - time(a))
  const months = [...new Set(made.map(monthOf))] // 최신 달부터
  const picked = months.includes(month) ? month : months[0] || ''
  let items = made
  const look = new Map(made.map((j, i) => [j.job_id, i])) // 카드마다 고정된 썸네일 색 번호
  if (order === 'old') items = [...made].reverse()
  else if (order === 'month') items = [...made.filter((j) => monthOf(j) === picked), ...made.filter((j) => monthOf(j) !== picked)]

  const listRef = useRef(null)
  const lastOrder = useRef('')
  const orderKey = items.map((j) => j.job_id).join(',')
  useLayoutEffect(() => {
    const list = listRef.current
    const before = lastOrder.current
    lastOrder.current = orderKey
    if (!list || !before || before === orderKey || reducedMotion()) return
    list.animate([{ opacity: 0, transform: 'translateY(8px)' }, { opacity: 1, transform: 'none' }],
      { duration: FADE_MS, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' })
  }, [orderKey])

  return (
    <section className="gallery" aria-labelledby="gallery-title">
      <div className="gallery-head">
        <h2 id="gallery-title" className="section-title">{title}</h2>
        {/* 날짜별로 바꿀 때는 앞서 눌린 칩이 천천히 꺼지는 잔상 없이 바로 바뀐다 */}
        <div className={order === 'month' ? 'row is-month' : 'row'} role="group" aria-label="정렬">
          {ORDERS.map((o) => (o.key === 'month' && order === 'month' && months.length > 0 ? (
            <select key={o.key} ref={monthRef} className="gallery-month" aria-label="만든 달" value={picked} onChange={(e) => setMonth(e.target.value)}>
              {months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
            </select>
          ) : (
            <button key={o.key} ref={o.key === 'month' ? monthChipRef : undefined} type="button" className={o.key === 'month' && leftMonth ? 'chip is-leaving' : 'chip'} aria-pressed={order === o.key} onClick={() => pick(o.key)}>
              {o.label}
            </button>
          )))}
        </div>
      </div>

      {items.length === 0 ? (
        <>
          <p className="muted">{emptyText}</p>
          <div className="gallery-grid" aria-hidden="true">
            {Array.from({ length: PLACEHOLDERS }, (_, i) => (
              <div key={i} className="pin-card is-placeholder">
                <div className="pin-thumb" />
              </div>
            ))}
          </div>
        </>
      ) : (
        <ul ref={listRef} className="gallery-grid">
          {items.map((j) => {
            const i = look.get(j.job_id)
            const name = j.name || j.job_id.slice(0, 8)
            const date = new Date(time(j)).toLocaleDateString('ko-KR')
            return (
              <li key={j.job_id} className="pin-card">
                <button
                  type="button"
                  className="pin-button"
                  aria-pressed={j.job_id === selectedId}
                  onClick={() => onSelect(j.job_id)}
                >
                  <span className={`pin-thumb ${TONES[i % TONES.length]}`}>
                    {FLOW_LABELS[j.flow] && <span className="overlay-pill">{FLOW_LABELS[j.flow]}</span>}
                    <span className="pin-thumb-title">{name}</span>
                  </span>
                  <span className="pin-meta">{date}</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
