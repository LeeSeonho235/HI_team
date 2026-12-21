import { useEffect, useState } from 'react'
import { getUsage } from '../api'
import { errorText } from '../lib/format'
import { budgetLevel, dayBars, monthLabel, providerRows, shiftMonth, todayText, won } from '../lib/usageView'
import './Usage.css'

// 사용량·비용 (관리자, 주소 #usage). server/api/usage_report.py 의 GET /api/usage?month=YYYY-MM
//   이번 달 추정 비용 / 예산 막대 → 서비스별(음성·Claude·도우미) → 날짜별 막대 → 오늘 글자 → 사용자별 예약 글자
// 비용은 요금표 기반 추정치라 실제 청구액과 다를 수 있다고 늘 적는다. 예산을 다 쓰면 새 영상 만들기가 막힌다는 것도 알린다.
const LEVEL_TEXT = {
  ok: '',
  warn: '예산의 대부분을 썼어요',
  over: '이번 달 예산을 다 썼어요. 새 영상은 만들 수 없어요 (이미 만드는 영상은 그대로 끝나요)',
}

export default function UsagePage() {
  const [month, setMonth] = useState(null) // null = 이번 달 (서버가 정한다)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    getUsage(month).then((b) => { if (live) { setData(b); setError('') } }).catch((e) => { if (live) setError(errorText(e.code)) })
    return () => { live = false }
  }, [month])

  const shown = data ? data.month : month
  const level = data ? budgetLevel(data.budget) : 'none'
  const bars = data ? dayBars(data.month, data.days) : []
  const rows = data ? providerRows(data.providers) : []
  return (
    <section className="panel usage" aria-labelledby="usage-title">
      <div className="usage-head">
        <h2 id="usage-title" className="panel-title">사용량·비용</h2>
        <div className="usage-month" role="group" aria-label="달 고르기">
          <button type="button" className="chip" disabled={!shown} onClick={() => setMonth(shiftMonth(shown, -1))} aria-label="이전 달">‹</button>
          <span className="usage-month-label">{monthLabel(shown)}</span>
          <button type="button" className="chip" disabled={!data || data.current} onClick={() => setMonth(shiftMonth(shown, 1))} aria-label="다음 달">›</button>
        </div>
      </div>
      {error && <p className="error-text" role="alert">사용량을 받지 못했어요. {error}</p>}
      {!data && !error && <p className="muted" role="status">불러오는 중…</p>}
      {data && (
        <>
          <div className={`usage-total is-${level}`}>
            <p className="usage-total-label">{data.current ? '이번 달 추정 비용' : '그 달 추정 비용'}</p>
            <p className="usage-total-value">{won(data.total.krw)}{data.budget.krw > 0 && <span className="usage-total-of"> / 예산 {won(data.budget.krw)}</span>}</p>
            {data.budget.krw > 0 && (
              <div className="usage-meter" role="meter" aria-label="예산 사용" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(Math.min(1, data.budget.ratio) * 100)}>
                <span style={{ width: `${Math.min(100, data.budget.ratio * 100)}%` }} />
              </div>
            )}
            {data.budget.krw > 0 && data.current && LEVEL_TEXT[level] && <p className="usage-total-note" role="status">{LEVEL_TEXT[level]}</p>}
            {data.budget.krw <= 0 && <p className="muted usage-total-note">달 예산이 없어요 (서버 설정 USAGE_MONTHLY_BUDGET_KRW)</p>}
          </div>

          <h3 className="usage-sub">서비스별</h3>
          {rows.length === 0 ? <p className="muted">이 달에는 외부 호출이 없어요</p> : (
            <ul className="usage-providers">
              {rows.map((r) => (
                <li key={r.key}><span className="usage-provider-name">{r.name}</span><span className="muted">{r.detail}</span><strong>{won(r.krw)}</strong></li>
              ))}
            </ul>
          )}

          <h3 className="usage-sub">날짜별</h3>
          <div className="usage-bars" role="img" aria-label={`${monthLabel(data.month)} 날짜별 추정 비용`}>
            {bars.map((b) => (
              <div key={b.day} className="usage-bar" title={`${b.label}일 ${won(b.krw)}`}>
                <span style={{ height: `${Math.max(b.krw > 0 ? 4 : 0, b.pct)}%` }} />
                <em>{Number(b.label) % 5 === 1 ? b.label : ''}</em>
              </div>
            ))}
          </div>

          {data.today && (
            <>
              <h3 className="usage-sub">오늘 음성 글자</h3>
              <p>{todayText(data.today)}{data.today.user_daily_chars > 0 && <span className="muted"> · 한 사람 하루 {data.today.user_daily_chars.toLocaleString('ko-KR')}자</span>}</p>
            </>
          )}

          <h3 className="usage-sub">사용자별 (이 달 예약 글자)</h3>
          {data.users.length === 0 ? <p className="muted">기록이 없어요 (로그인이 켜진 날만 사용자별로 남아요)</p> : (
            <table className="usage-users">
              <thead><tr><th scope="col">사용자</th><th scope="col">글자</th></tr></thead>
              <tbody>{data.users.map((u) => <tr key={u.user}><td>{u.user}</td><td>{u.chars.toLocaleString('ko-KR')}자</td></tr>)}</tbody>
            </table>
          )}
          <p className="muted usage-foot">요금표 기준 추정치예요. 실제 청구액과 다를 수 있어요 (환율 1달러 = {data.krw_per_usd.toLocaleString('ko-KR')}원).</p>
        </>
      )}
    </section>
  )
}
