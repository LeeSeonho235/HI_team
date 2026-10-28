import { useState } from 'react'
import { STATE_LABELS } from '../lib/format'

const FILTERS = [
  { key: 'all', label: '전체' },
  { key: 'mine', label: '내 작업' },
]
// 카드 높이를 엇갈리게: 썸네일 비율과 색을 순서대로 돌려 쓴다 (실행마다 같은 결과)
const RATIOS = ['ratio-3-4', 'ratio-1-1', 'ratio-4-5', 'ratio-2-3']
const TONES = ['tone-1', 'tone-2', 'tone-3', 'tone-4']
const PLACEHOLDERS = 8

// 예시 결과(관리자가 등록한 미리 만든 영상) + 직접 올린 작업을 카드 그리드로 보여 준다.
// 예시 카드에는 "웹이 만든 것이 아님" 표시를 반드시 붙인다.
export default function Gallery({ examples, uploads, selectedId, onSelect }) {
  const [filter, setFilter] = useState('all')
  const items = filter === 'mine' ? uploads : [...examples, ...uploads]

  return (
    <section className="gallery" aria-labelledby="gallery-title">
      <div className="gallery-head">
        <h2 id="gallery-title" className="section-title">둘러보기</h2>
        <div className="row" role="group" aria-label="보기 필터">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" className="chip" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {items.length === 0 ? (
        <>
          <p className="muted">
            {filter === 'mine' ? '아직 올린 작업이 없습니다' : '아직 보여줄 강의가 없습니다'}
          </p>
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
            const isExample = j.kind === 'example'
            const name = j.name || j.job_id.slice(0, 8)
            return (
              <li key={j.job_id} className="pin-card">
                <button
                  type="button"
                  className="pin-button"
                  aria-pressed={j.job_id === selectedId}
                  onClick={() => onSelect(j.job_id)}
                >
                  <span className={`pin-thumb ${RATIOS[i % RATIOS.length]} ${TONES[i % TONES.length]}`}>
                    <span className="overlay-pill">{isExample ? '예시 · 웹이 만든 것이 아님' : STATE_LABELS[j.state] || j.state}</span>
                    <span className="pin-thumb-title">{name}</span>
                  </span>
                  <span className="pin-title">{name}</span>
                  <span className="pin-meta">{isExample ? '진짜 음성 · 미리 만든 영상' : STATE_LABELS[j.state] || j.state}</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
