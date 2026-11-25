import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { cardMeta, compareNames, madeJobs, publicFirst } from '../lib/galleryView'
import { clampPage, pageCount } from '../lib/glossaryEdit'
import { useKeepHeight } from '../lib/useKeepHeight'
import { useDeletePick } from './DeletePick'

// 위에는 [가나다순] [시간순] 두 칩만. [시간순]을 누르면 아래로 작은 메뉴가 열려 최신순·오래된 순·날짜별을 고른다
const TIME_ORDERS = [
  { key: 'new', label: '최신순' },
  { key: 'old', label: '오래된 순' },
  { key: 'month', label: '날짜별' },
]
const isTime = (order) => TIME_ORDERS.some((o) => o.key === order)
const PLACEHOLDERS = 8
const FLOW_LABELS = { doc: '문서', deck: 'PPT' } // 무엇으로 만든 영상인지
const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const EASE = 'cubic-bezier(0.22, 1, 0.36, 1)'
const SLIDE_MS = 400 // 칩 폭이 바뀌는 시간 (다른 칩 색 바뀜과 같은 0.4초)
const PAGE_ROWS = 2 // 마이페이지: 한 쪽에 카드 두 줄 (줄당 카드 수는 화면 폭에 따라 CSS --grid-columns 4·3·2·1)
const MIN_PAGE = 4 // 한 줄에 하나뿐인 좁은 화면에서도 한 쪽에 4개는 보이게
const BROWSE_MAX = 20 // 첫 화면 둘러보기는 쪽 넘기기가 없어 최신 20개만 (서버 목록은 상한이 없어졌다. 예전 서버 상한과 같은 수)
// CSS 의 --grid-columns 를 읽어 한 쪽 카드 수를 정한다. 화면 폭이 바뀌면 다시 센다.
function usePageSize(on) {
  const read = () => {
    const cols = Number.parseInt(getComputedStyle(document.documentElement).getPropertyValue('--grid-columns'), 10) || 4
    return Math.max(cols * PAGE_ROWS, MIN_PAGE)
  }
  const [size, setSize] = useState(() => (on ? read() : 0))
  useEffect(() => {
    if (!on) return undefined
    const onResize = () => setSize(read())
    onResize()
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [on])
  return size
}
const Arrow = ({ d }) => (
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
)

const time = (j) => Date.parse(j.created_at) || 0
// 만든 날의 "연-월" (내 컴퓨터 시간대 기준)
const monthOf = (j) => {
  const d = new Date(time(j))
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
// 칩에 붙는 짧은 달: 올해면 "11월", 다른 해면 "2025년 11월"
const monthShort = (key) => {
  if (!key) return '날짜별'
  const [y, m] = key.split('-')
  return Number(y) === new Date().getFullYear() ? `${Number(m)}월` : `${y}년 ${Number(m)}월`
}
const Check = () => (
  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
    fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 12l5 5L20 7" />
  </svg>
)
const monthLabel = (key) => {
  const [y, m] = key.split('-')
  return `${y}년 ${Number(m)}월`
}

// 이 웹에서 만든 영상(직접 올린 작업 중 다 만든 것)만 카드 그리드로 보여 준다. 예시·실패·만드는 중인 작업은 뺀다.
// 가나다순: 영상 이름 순 (ko 비교).
// [시간순]을 누르면 메뉴: 최신순(최근에 만든 영상이 위), 오래된 순(그 반대), 날짜별(고른 달의 영상을 위로, 나머지는 최신순으로 그 아래).
// 날짜별은 메뉴 안에서 바로 아래로 달 목록이 펴지고, 달을 고르면 메뉴가 닫히며 칩에 그 달이 보인다 (시간순 · 11월). 따로 뜨는 상자는 없다.
// 정렬을 바꾸면 목록은 바로 새 순서로 (예전엔 목록 전체가 투명해졌다 다시 떠올랐는데 깜빡이는 느낌이라 뺐다).
// 카드는 왼쪽→오른쪽, 줄 단위로 놓는다 (눈이 읽는 순서 = 정렬 순서). 썸네일 칸은 모두 같은 색 (CARD_TONE).
// 카드 사진: 서버가 만든 썸네일(thumb_url)이 있으면 보여 주고, 없거나 불러오지 못하면 지금의 색 타일 그대로
// 11/14 윤서: 화면에서는 사진 없이 한 가지 색 칸이 낫다고 해서 꺼 둔다 (서버 썸네일은 그대로 만든다. 되살리려면 true)
const SHOW_THUMBS = false
const CARD_TONE = 'tone-1' // 모든 카드 같은 색 (예전엔 tone-1~4 를 최신순 순서로 카드마다 돌려 썼다)
function CardThumb({ job, name, tone }) {
  const [failed, setFailed] = useState(false)
  const showImg = SHOW_THUMBS && Boolean(job.thumb_url) && !failed
  return (
    <span className={`pin-thumb ${tone}${showImg ? ' has-img' : ''}`}>
      {showImg && <img className="pin-thumb-img" src={job.thumb_url} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />}
      {FLOW_LABELS[job.flow] && <span className="overlay-pill">{FLOW_LABELS[job.flow]}</span>}
      <span className="pin-thumb-title">{name}</span>
    </span>
  )
}

// rise: 스크롤해서 화면에 들어올 때 첫 화면처럼 아래에서 떠오르며 나타난다 (한 번만). intro: 제목 아래 한 줄 안내
// onDelete 가 있으면(마이페이지) 제목 옆 휴지통으로 영상을 골라 지운다 (DeletePick.jsx, 끝나지 못한 작업과 같은 방식). 고르는 중에는 카드를 누르면 고른다
export default function Gallery({ jobs, selectedId, onSelect, title = '둘러보기', emptyText = '아직 만든 영상이 없어요', mode, rise = false, intro = '', onDelete, onDeleted }) {
  // 스크롤해서 둘러보기가 화면에 15% 들어오면 그때 한 번 떠오른다. 관찰할 수 없는 브라우저·움직임 줄이기 설정이면 바로 보인다
  const revealRef = useRef(null)
  const [shown, setShown] = useState(!rise)
  useEffect(() => {
    if (!rise || shown) return undefined
    const el = revealRef.current
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (!el || reduce || typeof IntersectionObserver === 'undefined') { setShown(true); return undefined }
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) { setShown(true); io.disconnect() }
    }, { threshold: 0.15 })
    io.observe(el)
    return () => io.disconnect()
  }, [rise, shown])
  const [order, setOrder] = useState('new') // name | public(마이페이지만) | new | old | month
  const [menu, setMenu] = useState(false) // [시간순] 메뉴가 열렸다
  const [month, setMonth] = useState('')
  const timeRef = useRef(null) // [시간순] 칩과 메뉴를 감싼 자리 (바깥을 누르면 메뉴를 닫는다)
  const timeChipRef = useRef(null)
  const timeSubRef = useRef(null) // [시간순] 뒤 작은 글자 (실제 폭을 재어 펴고 접는 목표로 쓴다)
  const lastTime = useRef('new') // 마지막으로 고른 시간 정렬 (가나다순일 때 접히는 글자에 그대로 쓴다)
  if (isTime(order)) lastTime.current = order
  const timeChipW = useRef(0) // [시간순] 칩의 지난 폭 (글자가 바뀌면 이 폭에서 새 폭까지 천천히)
  const [monthsOpen, setMonthsOpen] = useState(false) // 메뉴 안에서 날짜별 아래 달 목록이 펴졌다
  // 마이페이지만 쪽 넘기기 (나의 용어 사전처럼 ‹ 1 / 3 ›). 정렬을 바꾸면 첫 쪽으로
  const paged = mode === 'mine'
  const pageSize = usePageSize(paged)
  const [page, setPage] = useState(0)
  const pick = (key, m) => {
    setPage(0)
    timeChipW.current = timeChipRef.current ? timeChipRef.current.offsetWidth : 0 // 바꾸기 직전 실제 폭 (움직이는 중이면 그 순간 폭)
    if (m) setMonth(m)
    setOrder(key)
    setMenu(false)
  }
  const toggleMenu = () => {
    if (!menu) setMonthsOpen(order === 'month') // 날짜별로 보고 있으면 달 목록을 펴 둔 채로 연다
    setMenu(!menu)
  }
  // 뒤 글자가 펴지고 접히는 목표 폭 = 실제 글자 폭. 예전 9em 고정은 실제 폭(3~4em)보다 커서 펴질 때는 0.06초 만에 확, 접힐 때는 0.3초 천천히로 속도가 달랐다
  useLayoutEffect(() => {
    const el = timeSubRef.current
    if (el) el.style.setProperty('--sub-w', `${el.scrollWidth}px`)
  })
  // [시간순 · 최신순] → [시간순 · 날짜별] 처럼 뒤 글자만 바뀌면 칩 폭과 옆 칩 자리가 툭 바뀌었다: 0.4초 동안 천천히
  useLayoutEffect(() => {
    const el = timeChipRef.current
    if (!el) return
    const from = timeChipW.current
    timeChipW.current = 0
    const to = el.offsetWidth // 가나다순 ↔ 시간순은 뒤 글자가 CSS 로 천천히 펴지고 접혀서 여기서는 폭이 그대로다 (from === to)
    if (!from || Math.abs(from - to) < 1 || reducedMotion()) return
    el.animate([{ width: `${from}px` }, { width: `${to}px` }], { duration: SLIDE_MS, easing: EASE })
  }, [order, month])
  // 메뉴: 바깥을 누르거나 Esc 면 닫는다
  useEffect(() => {
    if (!menu) return undefined
    const onDown = (e) => { if (timeRef.current && !timeRef.current.contains(e.target)) setMenu(false) }
    const onKey = (e) => { if (e.key === 'Escape') setMenu(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [menu])
  const made = madeJobs(jobs, mode).sort((a, b) => time(b) - time(a)).slice(0, mode === 'mine' ? undefined : BROWSE_MAX)
  const months = [...new Set(made.map(monthOf))] // 최신 달부터
  const picked = months.includes(month) ? month : months[0] || ''
  let items = made
  const nameOf = (j) => j.name || j.job_id.slice(0, 8)
  if (order === 'name') items = [...made].sort((a, b) => compareNames(nameOf(a), nameOf(b))) // 앞의 이모지·기호는 빼고
  else if (order === 'public') items = publicFirst(made) // 전체 공개 최신순 → 나만 보기 최신순
  else if (order === 'old') items = [...made].reverse()
  else if (order === 'month') items = [...made.filter((j) => monthOf(j) === picked), ...made.filter((j) => monthOf(j) !== picked)]
  const pages = paged ? pageCount(items.length, pageSize) : 1
  const current = paged ? clampPage(page, items.length, pageSize) : 0 // 화면이 넓어져 쪽 수가 줄면 마지막 쪽
  const shownItems = paged ? items.slice(current * pageSize, (current + 1) * pageSize) : items
  const [gridRef, gridStyle] = useKeepHeight(paged && pages > 1, shownItems.length === pageSize, pageSize) // 마지막 쪽에 카드가 적어도 높이 그대로 (쪽 넘기기 버튼·화면이 움직이지 않게)
  const { picking, picked: pickedIds, deleting, toggle, controls, errorLine } = useDeletePick({ ids: items.map((j) => j.job_id), onDelete: items.length > 0 ? onDelete : undefined, onDeleted, noun: '영상' })

  return (
    <section ref={revealRef} className={`${rise ? `gallery reveal${shown ? ' is-in' : ''}` : 'gallery'}${picking ? ' is-picking' : ''}`} aria-labelledby="gallery-title">
      <div className="gallery-head">
        <div className="gallery-title-wrap">
          <div className="gallery-title-row">
            <h2 id="gallery-title" className="section-title">{title}</h2>
            {controls}
          </div>
          {intro && <p className="muted gallery-intro">{intro}</p>}
        </div>
        <div className="row" role="group" aria-label="정렬">
          {/* 마이페이지만 [🌐] (가나다순 왼쪽): 전체 공개한 영상을 최신순으로 앞에 (카드의 🌐 전체 공개 표시와 같은 그림) */}
          {mode === 'mine' && (
            <button type="button" className="chip gallery-public-chip" aria-pressed={order === 'public'} onClick={() => pick('public')}
              aria-label="전체 공개 먼저" title="전체 공개 먼저">
              <span aria-hidden="true">🌐</span>
            </button>
          )}
          <button type="button" className="chip" aria-pressed={order === 'name'} onClick={() => pick('name')}>
            가나다순
          </button>
          {/* [시간순]: 지금 고른 시간 정렬을 옆에 작게 (예: 시간순 · 최신순), 누르면 아래로 메뉴 */}
          <div className="gallery-time" ref={timeRef}>
            <button ref={timeChipRef} type="button" className="chip gallery-time-chip" aria-pressed={isTime(order)} aria-haspopup="menu" aria-expanded={menu}
              onClick={toggleMenu}>
              시간순
              {/* 뒤 글자는 늘 두고 폭·흐림만 바꾼다: 가나다순으로 가면 접히며 사라지고, 시간순으로 오면 펴지며 나타난다 (화살표도 같이 천천히 움직인다) */}
              <span ref={timeSubRef} className={isTime(order) ? 'gallery-time-sub is-shown' : 'gallery-time-sub'} aria-hidden={!isTime(order)}>
                · {lastTime.current === 'month' ? monthShort(picked) : TIME_ORDERS.find((o) => o.key === lastTime.current).label}
              </span>
              <svg viewBox="0 0 10 6" width="10" height="6" aria-hidden="true" focusable="false">
                <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
              </svg>
            </button>
            {/* 메뉴는 늘 그려 두고 열고 닫을 때 살짝 내려오며 나타나고 올라가며 사라진다 (닫히면 화면 읽기에서도 빠진다) */}
            <div className={menu ? 'gallery-menu is-open' : 'gallery-menu'} role="menu" aria-label="시간순">
                {TIME_ORDERS.map((o) => (o.key === 'month' ? (
                  <div key={o.key} className={monthsOpen ? 'gallery-menu-group is-open' : 'gallery-menu-group'}>
                    {/* 날짜별: 누르면 바로 아래로 달 목록이 펴지고 접힌다 (메뉴는 그대로) */}
                    <button type="button" className="gallery-menu-item" aria-expanded={monthsOpen} tabIndex={menu ? 0 : -1}
                      disabled={months.length === 0} onClick={() => setMonthsOpen((v) => !v)}>
                      {o.label}
                      <svg className="gallery-menu-caret" viewBox="0 0 10 6" width="10" height="6" aria-hidden="true" focusable="false">
                        <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
                      </svg>
                    </button>
                    <div className="gallery-menu-months">
                      <div>
                        {months.map((m) => (
                          <button key={m} type="button" role="menuitemradio" aria-checked={order === 'month' && picked === m}
                            className="gallery-menu-item gallery-menu-month" tabIndex={menu && monthsOpen ? 0 : -1} onClick={() => pick('month', m)}>
                            {monthLabel(m)}
                            {order === 'month' && picked === m && <Check />}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : (
                  <button key={o.key} type="button" role="menuitemradio" aria-checked={order === o.key} className="gallery-menu-item"
                    tabIndex={menu ? 0 : -1} onClick={() => pick(o.key)}>
                    {o.label}
                    {order === o.key && <Check />}
                  </button>
                )))}
            </div>
          </div>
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
        <ul className="gallery-grid" ref={gridRef} style={gridStyle}>
          {shownItems.map((j) => {
            const name = j.name || j.job_id.slice(0, 8)
            const date = new Date(time(j)).toLocaleDateString('ko-KR')
            const meta = cardMeta(j, mode)
            return (
              <li key={j.job_id} className="pin-card">
                <button
                  type="button"
                  className={`pin-button${picking && pickedIds.has(j.job_id) ? ' is-picked' : ''}`}
                  aria-pressed={picking ? pickedIds.has(j.job_id) : j.job_id === selectedId}
                  disabled={picking && deleting}
                  onClick={() => (picking ? toggle(j.job_id) : onSelect(j.job_id))}
                >
                  <CardThumb job={j} name={name} tone={CARD_TONE} />
                  {picking && pickedIds.has(j.job_id) && <span className="mypage-picked-mark pin-picked-mark" aria-hidden="true">✓</span>}
                  <span className="pin-meta">
                    {date}
                    {/* 공개 범위 (로그인이 켜진 서버만): 공개 범위는 아이콘만(🌐 전체 공개 / 🔒 나만 보기, 올리면 글), 둘러보기는 만든 사람 이메일(예시는 예시 배지) (src/lib/galleryView.js) */}
                    {meta.badge && (
                      <span className={`pin-share pin-share-${meta.badge.tone}`}>
                        {' '}
                        {meta.badge.label
                          ? <span role="img" aria-label={meta.badge.label} title={meta.badge.label}>{meta.badge.text}</span>
                          : meta.badge.text}
                      </span>
                    )}
                    {meta.owner && <span className="pin-owner">{meta.owner}</span>}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {/* 쪽 넘기기: 마이페이지에서 영상이 한 쪽보다 많을 때만 */}
      {paged && pages > 1 && (
        <nav className="gallery-pager" aria-label="내 영상 쪽 넘기기">
          <button type="button" className="gallery-pager-btn" disabled={current === 0} onClick={() => setPage(current - 1)} aria-label="이전 쪽" title="이전 쪽">
            <Arrow d="m15 18-6-6 6-6" />
          </button>
          <span className="gallery-pager-count" aria-live="polite">{current + 1} / {pages}</span>
          <button type="button" className="gallery-pager-btn" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} aria-label="다음 쪽" title="다음 쪽">
            <Arrow d="m9 18 6-6-6-6" />
          </button>
        </nav>
      )}
      {errorLine}
    </section>
  )
}
