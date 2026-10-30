import { useEffect, useRef, useState } from 'react'
import { STATE_LABELS } from '../lib/format'

const ORDERS = [
  { key: 'new', label: '최신순' },
  { key: 'old', label: '오래된 순' },
  { key: 'month', label: '날짜별' },
]
// 카드 높이를 엇갈리게: 썸네일 비율과 색을 순서대로 돌려 쓴다 (실행마다 같은 결과)
const RATIOS = ['ratio-3-4', 'ratio-1-1', 'ratio-4-5', 'ratio-2-3']
const TONES = ['tone-1', 'tone-2', 'tone-3', 'tone-4']
const PLACEHOLDERS = 8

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
export default function Gallery({ jobs, selectedId, onSelect }) {
  const [order, setOrder] = useState('new')
  const [month, setMonth] = useState('')
  const monthRef = useRef(null)
  useEffect(() => {
    const el = monthRef.current
    if (order !== 'month' || !el) return
    el.focus()
    try {
      el.showPicker() // 지원하는 브라우저에서만 목록을 바로 연다
    } catch {
      // 지원하지 않으면 포커스만
    }
  }, [order])
  const made = jobs.filter((j) => j.kind !== 'example' && j.state === 'done').sort((a, b) => time(b) - time(a))
  const months = [...new Set(made.map(monthOf))] // 최신 달부터
  const picked = months.includes(month) ? month : months[0] || ''
  let items = made
  if (order === 'old') items = [...made].reverse()
  else if (order === 'month') items = [...made.filter((j) => monthOf(j) === picked), ...made.filter((j) => monthOf(j) !== picked)]

  return (
    <section className="gallery" aria-labelledby="gallery-title">
      <div className="gallery-head">
        <h2 id="gallery-title" className="section-title">둘러보기</h2>
        <div className="row" role="group" aria-label="정렬">
          {ORDERS.map((o) => (o.key === 'month' && order === 'month' && months.length > 0 ? (
            <select key={o.key} ref={monthRef} className="gallery-month" aria-label="만든 달" value={picked} onChange={(e) => setMonth(e.target.value)}>
              {months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
            </select>
          ) : (
            <button key={o.key} type="button" className="chip" aria-pressed={order === o.key} onClick={() => setOrder(o.key)}>
              {o.label}
            </button>
          )))}
        </div>
      </div>

      {items.length === 0 ? (
        <>
          <p className="muted">아직 만든 영상이 없어요</p>
          <div className="masonry" aria-hidden="true">
            {Array.from({ length: PLACEHOLDERS }, (_, i) => (
              <div key={i} className="pin-card is-placeholder">
                <div className={`pin-thumb ${RATIOS[i % RATIOS.length]}`} />
              </div>
            ))}
          </div>
        </>
      ) : (
        <ul className="masonry">
          {items.map((j, i) => {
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
                  <span className={`pin-thumb ${RATIOS[i % RATIOS.length]} ${TONES[i % TONES.length]}`}>
                    <span className="overlay-pill">{STATE_LABELS[j.state] || j.state}</span>
                    <span className="pin-thumb-title">{name}</span>
                  </span>
                  <span className="pin-title">{name}</span>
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
