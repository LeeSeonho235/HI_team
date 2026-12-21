// 사용량·비용 화면의 순수 함수 (React 없음). 서버: server/api/usage_report.py, 화면: components/UsagePage.jsx

// 원 표시: 1234567 → "1,234,567원"
export const won = (n) => `${Math.round(Number(n) || 0).toLocaleString('ko-KR')}원`

// 'YYYY-MM' 에서 delta 달 옮긴 달
export function shiftMonth(month, delta) {
  const m = /^(\d{4})-(\d{2})$/.exec(month || '')
  if (!m) return month
  const total = Number(m[1]) * 12 + (Number(m[2]) - 1) + delta
  return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, '0')}`
}
export const monthLabel = (month) => {
  const m = /^(\d{4})-(\d{2})$/.exec(month || '')
  return m ? `${m[1]}년 ${Number(m[2])}월` : ''
}

// 예산 단계: none(예산 없음) | ok | warn(경고 비율 이상) | over(다 씀)
export function budgetLevel(budget) {
  if (!budget || !(budget.krw > 0) || budget.ratio === null || budget.ratio === undefined) return 'none'
  if (budget.ratio >= 1) return 'over'
  return budget.ratio >= (budget.warn_ratio || 0.8) ? 'warn' : 'ok'
}

// 그 달의 날짜마다 막대 (비용이 없는 날도 0 으로): [{day, label, krw, pct}]. pct 는 가장 큰 날 대비 0~100
export function dayBars(month, days) {
  const m = /^(\d{4})-(\d{2})$/.exec(month || '')
  if (!m) return []
  const count = new Date(Number(m[1]), Number(m[2]), 0).getDate()
  const by = new Map((days || []).map((d) => [d.day, d.krw]))
  const rows = Array.from({ length: count }, (_, i) => {
    const day = `${month}-${String(i + 1).padStart(2, '0')}`
    return { day, label: String(i + 1), krw: by.get(day) || 0 }
  })
  const top = Math.max(0, ...rows.map((r) => r.krw))
  return rows.map((r) => ({ ...r, pct: top > 0 ? Math.round((r.krw / top) * 100) : 0 }))
}

const PROVIDER_LABELS = {
  elevenlabs: { name: '음성 (ElevenLabs)', unit: 'chars' },
  anthropic: { name: '대본·화면 (Claude)', unit: 'tokens' },
  openrouter: { name: 'AI 도우미 (OpenRouter)', unit: 'tokens' },
  other: { name: '기타', unit: 'calls' },
}

// 서비스별 줄: [{key, name, krw, detail}] 비용 큰 순
export function providerRows(providers) {
  return Object.entries(providers || {}).map(([key, p]) => {
    const meta = PROVIDER_LABELS[key] || PROVIDER_LABELS.other
    const usage = meta.unit === 'chars' ? `${(p.chars || 0).toLocaleString('ko-KR')}자`
      : meta.unit === 'tokens' ? `토큰 ${((p.input_tokens || 0) + (p.output_tokens || 0)).toLocaleString('ko-KR')}` : ''
    const parts = [`${p.calls}회`, usage, p.cached ? `캐시 ${p.cached}회` : '', p.failed ? `실패 ${p.failed}회` : ''].filter(Boolean)
    return { key, name: meta.name, krw: p.krw || 0, detail: parts.join(' · ') }
  }).sort((a, b) => b.krw - a.krw)
}

// 오늘 글자: "1,200 / 6,000자" (상한 0 = 제한 없음)
export function todayText(today) {
  if (!today) return ''
  const used = (today.chars || 0).toLocaleString('ko-KR')
  return today.daily_chars > 0 ? `${used} / ${today.daily_chars.toLocaleString('ko-KR')}자` : `${used}자 (하루 상한 없음)`
}
