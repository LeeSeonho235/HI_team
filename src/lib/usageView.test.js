import test from 'node:test'
import assert from 'node:assert/strict'
import { axisMax, budgetLevel, dayChart, monthLabel, providerCards, shareText, shiftMonth, todayText, won } from './usageView.js'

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

test('날짜 막대는 그 달 모든 날, 세로축은 가장 큰 날보다 높게', () => {
  const c = dayChart('2026-02', [{ day: '2026-02-03', krw: 200 }, { day: '2026-02-10', krw: 50 }])
  assert.equal(c.bars.length, 28)
  assert.equal(c.max, 400) // 200 × 1.2 = 240 → 4칸 × 100
  assert.deepEqual(c.ticks, [400, 300, 200, 100, 0])
  assert.deepEqual([c.bars[2].pct, c.bars[9].pct, c.bars[0].pct], [50, 12.5, 0])
  assert.deepEqual([c.activeDays, c.avg], [2, 125])
  assert.ok(c.bars.every((b) => b.pct < 100))
  assert.equal(axisMax(3095), 4000)
  assert.equal(axisMax(0), 0)
  assert.deepEqual(dayChart('2026-12', []).ticks, [])
  const v = dayChart('2026-12', [{ day: '2026-12-04', krw: 3000, videos: 2 }, { day: '2026-12-05', krw: 600, videos: 1 }, { day: '2026-12-06', krw: 300 }])
  assert.deepEqual([v.videos, v.perVideo, v.bars[3].videos, v.bars[5].videos], [3, 1300, 2, 0]) // 3,900원 ÷ 3편
  assert.deepEqual([c.videos, c.perVideo], [0, 0])
})

test('서비스별 카드와 오늘 글자', () => {
  const cards = providerCards({ anthropic: { calls: 4, cached: 1, input_tokens: 1000, output_tokens: 234, krw: 30 }, elevenlabs: { calls: 2, chars: 1500, krw: 270, failed: 1 } })
  assert.deepEqual(cards.map((c) => [c.key, c.title, c.calls, c.amount, c.cache, Math.round(c.share)]),
    [['elevenlabs', '음성', '2회', '1,500자', '—', 90], ['anthropic', '대본·화면', '4회', '1,234', '1회 (25%)', 10]])
  assert.equal(cards[0].failed, 1)
  assert.deepEqual([shareText(0), shareText(0.3), shareText(48.8)], ['0%', '1% 미만', '49%'])
  assert.equal(todayText({ chars: 1200, daily_chars: 6000 }), '1,200 / 6,000자')
  assert.equal(todayText({ chars: 5, daily_chars: 0 }), '5자 (하루 상한 없음)')
})
