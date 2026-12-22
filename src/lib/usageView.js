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

// 예산 입력칸: 쉼표와 앞뒤 공백은 허용 ("50,000" → 50000). 저장할 수 없으면 krw 는 null 이고 hint 가 이유다 (서버 BUDGET_MAX_KRW 와 같은 상한)
export const BUDGET_MAX_KRW = 1_000_000_000
export const NO_LIMIT_TEXT = '0 = 제한 없음 (.env 예산도 무시)'
export function parseBudget(text) {
  const raw = String(text ?? '').trim()
  if (!raw) return { krw: null, hint: '' }
  const digits = raw.replaceAll(',', '')
  if (!/^[0-9]+$/.test(digits)) return { krw: null, hint: '숫자만 적어 주세요 (예: 50,000)' }
  const krw = Number(digits)
  if (krw > BUDGET_MAX_KRW) return { krw: null, hint: `${won(BUDGET_MAX_KRW)}까지 정할 수 있어요` }
  return { krw, hint: krw === 0 ? '저장하면 비용이 얼마가 되어도 새 영상을 막지 않아요' : `한 달 ${won(krw)}까지 쓸 수 있어요` }
}

// 웹에서 바꾼 예산이면 "마지막 변경: 12/21 22:40 · 이메일" (서울 시간). 서버 설정 값이면 빈 문자열
export function budgetChangedText(budget) {
  const at = budget?.source === 'web' ? Date.parse(budget.updated_at) : NaN
  if (Number.isNaN(at)) return ''
  const t = new Date(at + 9 * 3600 * 1000)
  const two = (n) => String(n).padStart(2, '0')
  const who = budget.updated_by === 'local' ? '로그인 없이 변경' : budget.updated_by
  return `마지막 변경: ${t.getUTCMonth() + 1}/${t.getUTCDate()} ${two(t.getUTCHours())}:${two(t.getUTCMinutes())}${who ? ` · ${who}` : ''}`
}

// 그 달의 날짜마다 막대 (비용이 없는 날도 0 으로): [{day, label, krw, pct}]. pct 는 세로축 위끝(axisMax) 대비 0~100
// 세로축은 가장 큰 날보다 20% 이상 높은 깔끔한 값(1·2·2.5·5 × 10ⁿ 의 4칸)이라 가장 긴 막대도 위에 닿지 않는다
export function axisMax(top) {
  if (!(top > 0)) return 0
  const raw = (top * 1.2) / 4
  const p = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((k) => k * p).find((v) => v >= raw)
  return step * 4
}

export function dayChart(month, days) {
  const m = /^(\d{4})-(\d{2})$/.exec(month || '')
  if (!m) return { bars: [], max: 0, ticks: [], activeDays: 0, avg: 0, videos: 0, perVideo: 0 }
  const count = new Date(Number(m[1]), Number(m[2]), 0).getDate()
  const by = new Map((days || []).map((d) => [d.day, d]))
  const rows = Array.from({ length: count }, (_, i) => {
    const day = `${month}-${String(i + 1).padStart(2, '0')}`
    const d = by.get(day) || {}
    return { day, label: String(i + 1), krw: d.krw || 0, videos: d.videos || 0 }
  })
  const max = axisMax(Math.max(0, ...rows.map((r) => r.krw)))
  const active = rows.filter((r) => r.krw > 0)
  const sum = active.reduce((a, r) => a + r.krw, 0)
  const videos = rows.reduce((a, r) => a + r.videos, 0)
  return {
    bars: rows.map((r) => ({ ...r, pct: max > 0 ? (r.krw / max) * 100 : 0 })),
    max,
    ticks: max > 0 ? [4, 3, 2, 1, 0].map((k) => (max / 4) * k) : [],
    activeDays: active.length,
    avg: active.length ? Math.round(sum / active.length) : 0,
    videos,
    perVideo: videos ? Math.round(sum / videos) : 0,
  }
}

const PROVIDER_LABELS = {
  anthropic: { title: '대본·화면', vendor: 'Claude', unit: 'tokens', color: '#a50034' },
  elevenlabs: { title: '음성', vendor: 'ElevenLabs', unit: 'chars', color: '#e59ab2' },
  openrouter: { title: 'AI 도우미', vendor: 'OpenRouter', unit: 'tokens', color: '#6b6b66' },
  other: { title: '기타', vendor: '', unit: 'calls', color: '#c9c9c2' },
}

const num = (n) => (Number(n) || 0).toLocaleString('ko-KR')

// 비중 표시: 0 이면 '0%', 0 보다 크지만 1% 가 안 되면 '1% 미만'
export const shareText = (pct) => (pct > 0 && pct < 0.5 ? '1% 미만' : `${Math.round(pct)}%`)

// 서비스별 카드: [{key, title, vendor, color, krw, share, calls, amountLabel, amount, cache, failed}] 비용 큰 순
export function providerCards(providers) {
  const list = Object.entries(providers || {})
  const total = list.reduce((a, [, p]) => a + (p.krw || 0), 0)
  return list.map(([key, p]) => {
    const meta = PROVIDER_LABELS[key] || PROVIDER_LABELS.other
    const calls = p.calls || 0
    const amount = meta.unit === 'chars' ? { amountLabel: '글자', amount: `${num(p.chars)}자` }
      : meta.unit === 'tokens' ? { amountLabel: '토큰', amount: num((p.input_tokens || 0) + (p.output_tokens || 0)) } : { amountLabel: '', amount: '' }
    return {
      key, title: meta.title, vendor: meta.vendor, color: meta.color, krw: p.krw || 0,
      share: total > 0 ? ((p.krw || 0) / total) * 100 : 0,
      calls: `${num(calls)}회`, ...amount,
      cache: p.cached ? `${num(p.cached)}회 (${Math.round((p.cached / Math.max(1, calls)) * 100)}%)` : '—',
      failed: p.failed || 0,
    }
  }).sort((a, b) => b.krw - a.krw)
}

// 오늘 글자: "1,200 / 6,000자" (상한 0 = 제한 없음)
export function todayText(today) {
  if (!today) return ''
  const used = (today.chars || 0).toLocaleString('ko-KR')
  return today.daily_chars > 0 ? `${used} / ${today.daily_chars.toLocaleString('ko-KR')}자` : `${used}자 (하루 상한 없음)`
}
