// 영어 자막 그리기의 순수 함수 (React 없음). 화면: components/EnglishSubtitleLayer.jsx, 서버: server/api/translate.py
// 영상에는 한국어 자막이 구워져 있다. 자막 자리(1920x1080 의 y 910 아래, 내용은 898 에서 끝난다)를 바로 위 줄을 늘려 덮고 영어 띠를 그린다.
import { FILL_MARGIN, SAFE_TOP, SOURCE_STRIP } from './subtitleSize.js'

export const COVER_Y = SAFE_TOP - FILL_MARGIN // 덮기 시작 (1080 기준)
export const COVER_SRC_Y = COVER_Y - SOURCE_STRIP
// 영어 띠 (1080 기준): 글자 40, 줄 52, 위아래 12, 양옆 28, 아래 여백 28. 두 줄이어도 윗변이 COVER_Y 아래다
export const EN_BAND = { font: 40, line: 52, padY: 12, padX: 28, radius: 8, bottom: 28, maxLines: 2, maxWidth: 1700 }

// 시각 t 의 줄 (없으면 null). cues 는 시작 순
export function cueAt(cues, t) {
  let lo = 0
  let hi = (cues || []).length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const c = cues[mid]
    if (t < c.start) hi = mid - 1
    else if (t >= c.end) lo = mid + 1
    else return c
  }
  return null
}

// 낱말 단위 줄바꿈: measure(text) 는 그 글자 크기의 폭. 최대 maxLines 줄, 넘치면 마지막 줄을 그대로 둔다 (자르지 않는다)
export function wrap(text, measure, maxWidth, maxLines = EN_BAND.maxLines) {
  const words = String(text || '').split(/\s+/).filter(Boolean)
  const lines = []
  let cur = ''
  for (const w of words) {
    const next = cur ? `${cur} ${w}` : w
    if (cur && measure(next) > maxWidth && lines.length < maxLines - 1) {
      lines.push(cur)
      cur = w
    } else {
      cur = next
    }
  }
  if (cur) lines.push(cur)
  return lines
}

// 띠 사각형 (1080 기준 좌표에 r 을 곱한 표시 px): 줄 수와 가장 긴 줄 폭(1080 기준 px)
export function bandBox(lineCount, textWidth, r) {
  const b = EN_BAND
  const w = textWidth + b.padX * 2
  const h = b.line * lineCount + b.padY * 2
  return { x: ((1920 - w) / 2) * r, y: (1080 - b.bottom - h) * r, w: w * r, h: h * r, radius: b.radius * r }
}
