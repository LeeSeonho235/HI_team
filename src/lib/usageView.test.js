import test from 'node:test'
import assert from 'node:assert/strict'
import { budgetLevel, dayBars, monthLabel, providerRows, shiftMonth, todayText, won } from './usageView.js'

test('원·달 표시', () => {
  assert.equal(won(1234567.4), '1,234,567원')
  assert.equal(shiftMonth('2026-12', 1), '2027-01')
  assert.equal(shiftMonth('2026-01', -1), '2025-12')
  assert.equal(monthLabel('2026-12'), '2026년 12월')
})

test('예산 단계', () => {
  assert.equal(budgetLevel({ krw: 0, ratio: null }), 'none')
  assert.equal(budgetLevel({ krw: 100, ratio: 0.5, warn_ratio: 0.8 }), 'ok')
  assert.equal(budgetLevel({ krw: 100, ratio: 0.8, warn_ratio: 0.8 }), 'warn')
  assert.equal(budgetLevel({ krw: 100, ratio: 1.2 }), 'over')
})

test('날짜 막대는 그 달 모든 날', () => {
  const bars = dayBars('2026-02', [{ day: '2026-02-03', krw: 200 }, { day: '2026-02-10', krw: 50 }])
  assert.equal(bars.length, 28)
  assert.deepEqual([bars[2].krw, bars[2].pct, bars[9].pct, bars[0].pct], [200, 100, 25, 0])
})

test('서비스별 줄과 오늘 글자', () => {
  const rows = providerRows({ anthropic: { calls: 3, input_tokens: 100, output_tokens: 20, krw: 30 }, elevenlabs: { calls: 2, chars: 1500, cached: 1, krw: 300 } })
  assert.deepEqual(rows.map((r) => [r.key, r.detail]), [['elevenlabs', '2회 · 1,500자 · 캐시 1회'], ['anthropic', '3회 · 토큰 120']])
  assert.equal(todayText({ chars: 1200, daily_chars: 6000 }), '1,200 / 6,000자')
  assert.equal(todayText({ chars: 5, daily_chars: 0 }), '5자 (하루 상한 없음)')
})
