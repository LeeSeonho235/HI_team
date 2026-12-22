import { useEffect, useRef, useState } from 'react'
import { getUsage, setUsageBudget } from '../api'
import { errorText } from '../lib/format'
import { NO_LIMIT_TEXT, budgetChangedText, budgetLevel, dayChart, monthLabel, parseBudget, providerCards, shareText, shiftMonth, won } from '../lib/usageView'
import './Usage.css'

// 사용량·비용 (관리자, 주소 #usage). server/api/usage_report.py 의 GET /api/usage?month=YYYY-MM
//   머리(제목 + ‹ 달 ›) → 비용(합계·예산, 서비스별 비중, 서비스 카드) → 날짜별 비용(막대 위 금액) → 음성 글자 한도(오늘, 사용자별)
// 예산 옆 [변경] (이번 달만): 입력칸 → POST /api/usage/budget → 받은 이번 달 report 로 화면을 바로 바꾼다. 서버 재시작은 필요 없다
// 비용은 요금표 기반 추정치라 실제 청구액과 다를 수 있다고 늘 적는다. 예산을 다 쓰면 새 영상 만들기가 막힌다는 것도 알린다.
const LEVEL_TEXT = {
  ok: '',
  warn: '예산의 대부분을 썼어요',
  over: '이번 달 예산을 다 썼어요. 새 영상은 만들 수 없어요 (이미 만드는 영상은 그대로 끝나요)',
}

const num = (n) => (Number(n) || 0).toLocaleString('ko-KR')
const Chevron = ({ dir }) => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={dir === 'left' ? 'M15 6l-6 6 6 6' : 'M9 6l6 6-6 6'} />
  </svg>
)

// 달 예산 입력: 0 을 적으면 저장 전에 "제한 없음" 상자를 크게 보인다
function BudgetForm({ budget, onSaved, onClose }) {
  const [text, setText] = useState(budget.krw > 0 ? num(budget.krw) : '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const { krw, hint } = parseBudget(text)
  const save = (e) => {
    e.preventDefault()
    if (krw === null || saving) return
    setSaving(true)
    setError('')
    setUsageBudget(krw).then(onSaved).catch((err) => { setError(errorText(err.code)); setSaving(false) })
  }
  return (
    <form className="usage-budget" onSubmit={save} onKeyDown={(e) => { if (e.key === 'Escape' && !saving) onClose() }}>
      <label htmlFor="usage-budget-krw">월 예산 (원)</label>
      <div className="usage-budget-row">
        <input id="usage-budget-krw" type="text" inputMode="numeric" autoComplete="off" autoFocus placeholder="예: 50,000" value={text} disabled={saving}
          aria-describedby="usage-budget-hint" aria-invalid={Boolean(hint && krw === null)} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="primary" disabled={krw === null || saving}>{saving ? '저장하는 중…' : '저장'}</button>
        <button type="button" className="ghost" disabled={saving} onClick={onClose}>취소</button>
      </div>
      <p id="usage-budget-hint" className={`usage-budget-hint${krw === 0 ? ' is-zero' : ''}`} aria-live="polite">
        {krw === 0 ? <strong>{NO_LIMIT_TEXT}</strong> : <span className="muted">{NO_LIMIT_TEXT}</span>}
        {hint && <span className={krw === null ? 'error-text' : undefined}>{hint}</span>}
      </p>
      {error && <p className="error-text" role="alert">예산을 저장하지 못했어요. {error}</p>}
    </form>
  )
}

export default function UsagePage() {
  const [month, setMonth] = useState(null) // null = 이번 달 (서버가 정한다)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false) // 예산 입력칸을 열었는지
  const changeRef = useRef(null)
  const refocus = useRef(false) // 입력칸을 닫으면 [변경] 버튼으로 포커스를 돌려준다
  useEffect(() => {
    if (!editing && refocus.current) { refocus.current = false; changeRef.current?.focus() }
  }, [editing])
  useEffect(() => {
    let live = true
    getUsage(month).then((b) => { if (live) { setData(b); setError('') } }).catch((e) => { if (live) setError(errorText(e.code)) })
    return () => { live = false }
  }, [month])

  const goMonth = (delta) => { setEditing(false); setMonth(shiftMonth(shown, delta)) }
  const closeBudget = () => { refocus.current = true; setEditing(false) }
  const budgetSaved = (b) => { setData((d) => (d && d.current ? b : d)); closeBudget() } // 그사이 다른 달로 갔으면 그 달 화면을 그대로 둔다
  const shown = data ? data.month : month
  const level = data ? budgetLevel(data.budget) : 'none'
  const chart = data ? dayChart(data.month, data.days) : null
  const cards = data ? providerCards(data.providers) : []
  const todayDay = data?.today?.day || ''
  const changed = data ? budgetChangedText(data.budget) : ''
  const changeButton = data?.current && !editing && <button ref={changeRef} type="button" className="ghost usage-budget-open" aria-label="월 예산 변경" onClick={() => setEditing(true)}>변경</button>
  return (
    <section className="panel usage" aria-labelledby="usage-title">
      <div className="usage-head">
        <div>
          <h2 id="usage-title" className="panel-title">사용량·비용</h2>
          <p className="muted usage-lead">외부 AI 서비스를 얼마나 썼는지, 요금표로 계산한 추정치예요</p>
        </div>
        <div className="usage-month" role="group" aria-label="달 고르기">
          <button type="button" className="usage-month-btn" disabled={!shown} onClick={() => goMonth(-1)} aria-label="이전 달"><Chevron dir="left" /></button>
          <strong className="usage-month-label" aria-live="polite">{monthLabel(shown)}</strong>
          <button type="button" className="usage-month-btn" disabled={!data || data.current} onClick={() => goMonth(1)} aria-label="다음 달"><Chevron dir="right" /></button>
        </div>
      </div>
      {error && <p className="error-text" role="alert">사용량을 받지 못했어요. {error}</p>}
      {!data && !error && <p className="muted" role="status">불러오는 중…</p>}
      {data && (
        <>
          <section className="usage-group" aria-labelledby="usage-cost">
            <h3 id="usage-cost" className="usage-group-title">비용</h3>
            <div className={`usage-card usage-total is-${level}`}>
              <div>
                <p className="usage-label">{data.current ? '이번 달 추정 비용' : '그 달 추정 비용'}</p>
                <p className="usage-total-value">{num(data.total.krw)}<span className="usage-unit">원</span>
                  {data.budget.krw > 0 && <span className="usage-total-of"> / 예산 {won(data.budget.krw)}</span>}
                  {data.budget.krw > 0 && changeButton}
                </p>
                {data.budget.krw > 0 ? (
                  <>
                    <div className="usage-meter" role="meter" aria-label="예산 사용" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(Math.min(1, data.budget.ratio) * 100)}>
                      <span style={{ width: `${Math.min(100, data.budget.ratio * 100)}%` }} />
                    </div>
                    {data.current && LEVEL_TEXT[level] && <p className="usage-total-note" role="status">{LEVEL_TEXT[level]}</p>}
                  </>
                ) : (
                  <div className="usage-budget-none"><p className="usage-tag">예산 미설정 · 설정하면 여기 예산 막대가 보여요</p>{changeButton}</div>
                )}
                {changed && <p className="usage-budget-changed">{changed}</p>}
                {editing && data.current && <BudgetForm budget={data.budget} onSaved={budgetSaved} onClose={closeBudget} />}
              </div>
              {cards.length > 0 && (
                <div>
                  <p className="usage-label">서비스별 비중</p>
                  <div className="usage-share" role="img" aria-label={cards.map((c) => `${c.title} ${shareText(c.share)}`).join(', ')}>
                    {cards.filter((c) => c.share > 0).map((c) => <span key={c.key} style={{ width: `${c.share}%`, background: c.color }} />)}
                  </div>
                  <ul className="usage-legend">
                    {cards.map((c) => <li key={c.key}><i style={{ background: c.color }} />{c.title} {shareText(c.share)}</li>)}
                  </ul>
                </div>
              )}
            </div>
            {cards.length === 0 ? <p className="muted">이 달에는 외부 호출이 없어요</p> : (
              <ul className="usage-services">
                {cards.map((c) => (
                  <li key={c.key} className="usage-card">
                    <div className="usage-service-head">
                      <i style={{ background: c.color }} aria-hidden="true" />
                      <div>
                        <p className="usage-service-title">{c.title}</p>
                        {c.vendor && <p className="usage-service-vendor">{c.vendor}</p>}
                      </div>
                      <strong>{won(c.krw)}</strong>
                    </div>
                    <dl className="usage-stats">
                      <div><dt>호출</dt><dd>{c.calls}</dd></div>
                      {c.amountLabel && <div><dt>{c.amountLabel}</dt><dd>{c.amount}</dd></div>}
                      <div><dt>캐시로 아낌</dt><dd>{c.cache}</dd></div>
                    </dl>
                    {c.failed > 0 && <p className="usage-failed">실패 {num(c.failed)}회</p>}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="usage-group" aria-labelledby="usage-days">
            <h3 id="usage-days" className="usage-group-title">날짜별 비용</h3>
            <div className="usage-card">
              <p className="usage-chart-summary">
                {chart.activeDays > 0 ? (
                  <>
                    <strong>쓴 날 {chart.activeDays}일 · 하루 평균 {won(chart.avg)}</strong>
                    {chart.videos > 0 && <strong> · 영상 한 편당 평균 {won(chart.perVideo)}</strong>}
                  </>
                ) : <span className="muted">이 달에는 쓴 날이 없어요</span>}
              </p>
              <div className="usage-chart">
                <div className="usage-axis" aria-hidden="true">
                  {chart.ticks.map((t, i) => <span key={t}>{num(t)}{i === chart.ticks.length - 1 ? '원' : ''}</span>)}
                </div>
                <div className="usage-plot">
                  <div className="usage-grid" aria-hidden="true">{chart.ticks.map((t) => <i key={t} />)}</div>
                  <ol className="usage-bars" aria-label={`${monthLabel(data.month)} 날짜별 추정 비용`} style={{ gridTemplateColumns: `repeat(${chart.bars.length}, minmax(0, 1fr))` }}>
                    {chart.bars.map((b) => (
                      <li key={b.day} aria-label={`${b.label}일 ${won(b.krw)}${b.videos ? `, 영상 ${b.videos}편` : ''}`}>
                        <div className="usage-bar-area">
                          {b.krw > 0 && <span className="usage-bar-value" aria-hidden="true">{num(b.krw)}</span>}
                          <span className="usage-bar-fill" style={{ height: b.krw > 0 ? `max(4px, ${b.pct}%)` : 0 }} />
                        </div>
                        <span className={`usage-bar-day${b.day === todayDay ? ' is-today' : ''}`} aria-hidden="true">{b.label}</span>
                      </li>
                    ))}
                  </ol>
                </div>
              </div>
            </div>
          </section>

          <section className="usage-group" aria-labelledby="usage-chars">
            <h3 id="usage-chars" className="usage-group-title">음성 글자 한도</h3>
            <div className="usage-pair">
              {data.today && (
                <div className="usage-card">
                  <p className="usage-label">오늘 음성 글자</p>
                  <p className="usage-today-value">{num(data.today.chars)}<span className="usage-unit">자</span>
                    {data.today.daily_chars > 0 && <span className="usage-total-of"> / {num(data.today.daily_chars)}자</span>}
                  </p>
                  <p className="usage-sub-note">
                    하루 상한 {data.today.daily_chars > 0 ? `${num(data.today.daily_chars)}자` : '없음'}
                    {' · '}한 사람 하루 상한 {data.today.user_daily_chars > 0 ? `${num(data.today.user_daily_chars)}자` : '없음'}
                  </p>
                </div>
              )}
              <div className="usage-card">
                <p className="usage-label">사용자별 · 이 달 예약 글자</p>
                {data.users.length === 0 ? (
                  <p className="usage-empty">아직 기록이 없어요<br /><span className="muted">로그인이 켜진 날만 사용자별로 남아요</span></p>
                ) : (
                  <table className="usage-users">
                    <thead><tr><th scope="col">사용자</th><th scope="col">글자</th></tr></thead>
                    <tbody>{data.users.map((u) => <tr key={u.user}><td>{u.user}</td><td>{num(u.chars)}자</td></tr>)}</tbody>
                  </table>
                )}
              </div>
            </div>
          </section>
          <p className="muted usage-foot">요금표 기준 추정치예요. 실제 청구액과 다를 수 있어요 (환율 1달러 = {num(data.krw_per_usd)}원).</p>
        </>
      )}
    </section>
  )
}
