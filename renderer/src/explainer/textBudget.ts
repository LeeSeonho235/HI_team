// 설명형 템플릿의 화면 글 길이 한도와 글자 크기 단계. 글자 수가 아니라 "줄 수"로 정하고, 줄 수는 글자 폭 추정(em)으로 줄바꿈을 흉내 내서 센다.
// 서버 계약(templates.py)을 만들 때 이 파일의 규칙을 그대로 옮긴다 (예시 입력과 기대값: docs/Architecture.md 7장 "설명형"). 렌더러는 측정(DOM)을 하지 않는다.
//
// 글자 폭(Pretendard woff2 의 advance 를 fontTools 로 측정, 2026-10-23): 한글 음절은 모두 0.864em(Regular·Bold 같음), 가장 넓은 라틴 W 0.915(Regular)/0.999(Bold),
// 공백·마침표·쉼표·괄호·따옴표·하이픈·빗금·가운뎃점은 0.5em 이하, ℃ ㎞ 만 1em 을 넘는다(최대 1.44).
// 추정 폭(한글 0.88, 좁은 글자 0.5, 그 외 1, ℃㎞ 1.5)은 실제 폭 이상이므로(보수적) 흉내 낸 줄 수는 실제 줄 수 이상이다
// (그리디 줄바꿈은 글자 폭이 커지면 줄이 줄지 않는다).
const NBSP = " ";
const NARROW = new Set(` .,!:;'"()[]-/·${NBSP}`);
const WIDE = new Set("℃㎞");
export const HANGUL_EM = 0.88;
const isHangul = (ch: string) => ch >= "가" && ch <= "힣";
export const charEm = (ch: string) => (isHangul(ch) ? HANGUL_EM : NARROW.has(ch) ? 0.5 : WIDE.has(ch) ? 1.5 : 1);
const widthEm = (s: string) => Array.from(s).reduce((w, ch) => w + charEm(ch), 0);

// 줄바꿈 단위(띄어쓰기 덩어리). mark(밑줄 핵심어)는 nowrap 이라 핵심어 안의 띄어쓰기에서는 줄을 넘기지 않는다 (줄바꿈 없는 공백으로 바꿔 센다).
const words = (text: string, mark?: string | null) => {
  const at = mark ? text.indexOf(mark) : -1;
  const glued = mark && at >= 0 ? text.slice(0, at) + mark.split(" ").join(NBSP) + text.slice(at + mark.length) : text;
  return glued.split(" ").filter((w) => w.length > 0);
};

// word-break: keep-all + overflow-wrap: anywhere 를 흉내 낸다: 띄어쓰기 단위로 줄을 넘기고, 한 줄보다 긴 덩어리는 글자 단위로 자른다.
export const estimateLines = (text: string, capacityEm: number, mark?: string | null): number => {
  let lines = 1;
  let used = 0;
  for (const word of words(text, mark)) {
    const w = widthEm(word);
    const need = used === 0 ? w : used + charEm(" ") + w;
    if (need <= capacityEm) { used = need; continue; }
    if (used > 0) { lines += 1; used = 0; }
    if (w <= capacityEm) { used = w; continue; }
    for (const ch of Array.from(word)) { // 한 줄보다 긴 덩어리: 글자 단위로 자른다 (단어 중간 끊김)
      if (used + charEm(ch) > capacityEm) { lines += 1; used = 0; }
      used += charEm(ch);
    }
  }
  return lines;
};

// 가장 긴 줄바꿈 단위의 폭. 한 줄 폭보다 크면 단어 중간에서 끊긴다.
export const longestWordEm = (text: string, mark?: string | null) => Math.max(0, ...words(text, mark).map(widthEm));

// 글 폭(px). 레이아웃이 이 값을 쓴다. 한 줄 폭(em) = 글 폭 / 글자 크기.
//  explain_lines: 아이콘 열(64 + 36) 오른쪽 글 폭 1360px. 본문 시작 y 316, 안전 영역 940 까지 624px.
//  explain_fanout: 중심 상자 폭 520px = 테두리 4 x 2 + 안쪽 여백 28 x 2 + 글 폭 456px.
//                  항목 칸 = 아이콘 64 + 간격 36 + 글 폭 576px + 오른쪽 여백 40 (글 끝과 안전 영역 오른쪽 끝 1760 사이).
export const TEXT_W = { lines: 1360, hub: 456, item: 576, title: 1600 } as const;

// 글자 크기 단계 (큰 것부터). 줄 높이는 단계마다 정수로 고정한다.
export const STEPS = {
  // 본문은 48 한 단계 (44 단계는 프레임 비교 결과 여백 이득이 35px 뿐이고 한 줄이 길어져 넣지 않음, Architecture 7장. 넣으려면 이 배열에 한 줄을 더한다)
  lines: [ { size: 48, lineH: 70 } ],
  hub: [ { size: 56, lineH: 70 }, { size: 48, lineH: 60 }, { size: 42, lineH: 53 } ],
  item: [ { size: 48, lineH: 70 }, { size: 44, lineH: 70 }, { size: 40, lineH: 70 } ], // 항목 줄 높이는 같게 (행 간격 고정)
} as const;
// 계약 위반(서버가 거절할 입력)일 때 렌더러가 덜 넘치게 쓰는 크기. 계약 판정에는 쓰지 않는다.
export const OVER = { lines: { size: 40, lineH: 58 } } as const;

export const LIMITS = {
  title: { size: 60, maxLines: 1 },
  lines: { maxLinesEach: 2, maxLinesTotal: 6, minItems: 1, maxItems: 4, markMaxChars: 12 },
  fanout: { hubMaxLines: 2, itemMaxLines: 1, minItems: 2, maxItems: 4 },
} as const;

const cap = (textW: number, size: number) => textW / size;

// 밑줄 핵심어: 그 문장 안의 부분 문자열이고 12자 이하일 때만 쓴다. 아니면 밑줄 없음.
export const validMark = (text: string, mark?: string | null): string | null =>
  typeof mark === "string" && mark.length > 0 && Array.from(mark).length <= LIMITS.lines.markMaxChars && text.includes(mark) ? mark : null;

// explain_lines: 문장당 2줄, 합계 6줄 안에 들어가는 가장 큰 단계. 계약 = 가장 작은 단계(지금은 48 하나)에서 그렇게 되는 것.
// 48px 6줄 = 70 x 6 + 48 x 3 = 564 <= 624 (본문 시작 y 316 에서 안전 영역 940 까지).
export const linesStep = (bullets: string[], marks?: (string | null)[]) => {
  const count = (size: number) => bullets.map((b, i) => estimateLines(b, cap(TEXT_W.lines, size), validMark(b, marks?.[i])));
  const countOk = bullets.length >= LIMITS.lines.minItems && bullets.length <= LIMITS.lines.maxItems;
  for (const s of STEPS.lines) {
    const each = count(s.size);
    if (countOk && each.every((n) => n <= LIMITS.lines.maxLinesEach) && each.reduce((a, b) => a + b, 0) <= LIMITS.lines.maxLinesTotal)
      return { ...s, lines: each, ok: true };
  }
  return { ...OVER.lines, lines: count(OVER.lines.size), ok: false };
};

// explain_fanout 중심 개념: 2줄 안에 들어가고 단어 중간에서 끊기지 않는 가장 큰 단계. 계약 = 가장 작은 단계(42)에서 그렇게 되는 것.
// 넘으면 가장 작은 단계로 그린다 (단어 중간에서 끊길 수 있다).
export const hubStep = (hub: string) => {
  for (const s of STEPS.hub) {
    const c = cap(TEXT_W.hub, s.size);
    const lines = estimateLines(hub, c);
    if (lines <= LIMITS.fanout.hubMaxLines && longestWordEm(hub) <= c) return { ...s, lines, ok: true };
  }
  const s = STEPS.hub[STEPS.hub.length - 1];
  return { ...s, lines: estimateLines(hub, cap(TEXT_W.hub, s.size)), ok: false };
};

// explain_fanout 항목: 모든 항목이 한 줄에 들어가는 가장 큰 단계 하나를 장면 전체에 쓴다 (48px 에서 12em 을 넘으면 44, 13.1em 을 넘으면 40).
// 계약 = 가장 작은 단계(40, 한 줄 14.4em)에서 모든 항목이 한 줄.
export const itemStep = (items: string[]) => {
  const countOk = items.length >= LIMITS.fanout.minItems && items.length <= LIMITS.fanout.maxItems;
  for (const s of STEPS.item) {
    if (items.every((t) => estimateLines(t, cap(TEXT_W.item, s.size)) <= LIMITS.fanout.itemMaxLines)) return { ...s, ok: countOk };
  }
  return { ...STEPS.item[STEPS.item.length - 1], ok: false };
};

export const titleFits = (title: string) => estimateLines(title, cap(TEXT_W.title, LIMITS.title.size)) <= LIMITS.title.maxLines;
