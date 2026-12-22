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
//  explain_table: 행 이름 칸 620px = 안쪽 여백 28 + 글 폭 560px + 32. 열 칸 {2: 320, 3: 280, 4: 240}px = 안쪽 여백 28 x 2 + 글 폭 (TABLE_COL_TEXT_W).
//  explain_flow: 단계 상자 {2: 520, 3: 440, 4: 320}px = 테두리 4 x 2 + 안쪽 여백 28 x 2 + 글 폭 (FLOW_TEXT_W).
//  explain_callout: 상자 1600px = 테두리 4 + 안쪽 여백 40 + 아이콘 80 + 간격 28 + 글 폭 1384px + 오른쪽 64 (그중 테두리 4 + 여백 40). 강조 라벨(badge) 글 폭 720px.
//  explain_contrast: 상자 752px x 2 + 가운데 화살표 칸 96 = 1600. 상자 = 테두리 4 x 2 + 안쪽 여백 28 x 2 + 글 폭 688px.
//                    칸 라벨 글 폭 604px = 688 - 아이콘 64 - 간격 20 (아이콘이 없어도 같은 폭으로 센다).
//  explain_checklist: 항목 줄 = 체크 아이콘 64 + 간격 36 + 글 폭 1360px (explain_lines 와 같다, 오른쪽 끝 1760).
export const TEXT_W = { lines: 1360, hub: 456, item: 576, title: 1600, tableRow: 560, callout: 1384, badge: 720, contrast: 688, contrastLabel: 604, checklist: 1360 } as const;
export const TABLE_COL_TEXT_W: Record<number, number> = { 2: 264, 3: 224, 4: 184 };
// 글 칸 표(texts): 행 이름 칸과 열 칸이 같은 폭 floor(1600 / (열 수 + 1)) = {2: 533, 3: 400, 4: 320}px, 글 폭은 안쪽 여백 28 x 2 를 뺀 값.
export const TABLE_TEXT_W: Record<number, number> = { 2: 477, 3: 344, 4: 264 };
export const FLOW_TEXT_W: Record<number, number> = { 2: 456, 3: 376, 4: 256 };

// 글자 크기 단계 (큰 것부터). 줄 높이는 단계마다 정수로 고정한다.
export const STEPS = {
  // 본문은 48 한 단계 (44 단계는 프레임 비교 결과 여백 이득이 35px 뿐이고 한 줄이 길어져 넣지 않음, Architecture 7장. 넣으려면 이 배열에 한 줄을 더한다)
  lines: [ { size: 48, lineH: 70 } ],
  hub: [ { size: 56, lineH: 70 }, { size: 48, lineH: 60 }, { size: 42, lineH: 53 } ],
  item: [ { size: 48, lineH: 70 }, { size: 44, lineH: 70 }, { size: 40, lineH: 70 } ], // 항목 줄 높이는 같게 (행 간격 고정)
  tableRow: [ { size: 48, lineH: 70 }, { size: 44, lineH: 70 }, { size: 40, lineH: 70 } ],
  tableCol: [ { size: 40, lineH: 48 }, { size: 36, lineH: 44 }, { size: 32, lineH: 40 } ],
  tableCell: [ { size: 40, lineH: 48 }, { size: 36, lineH: 44 }, { size: 32, lineH: 40 } ],
  flow: [ { size: 48, lineH: 60 }, { size: 44, lineH: 56 }, { size: 40, lineH: 52 } ],
  badge: [ { size: 80, lineH: 96 }, { size: 72, lineH: 86 }, { size: 64, lineH: 77 } ],
  callout: [ { size: 56, lineH: 80 }, { size: 48, lineH: 70 } ],
  contrast: [ { size: 48, lineH: 60 }, { size: 44, lineH: 56 }, { size: 40, lineH: 52 } ],
  contrastLabel: [ { size: 40, lineH: 52 } ],
  checklist: [ { size: 48, lineH: 66 }, { size: 44, lineH: 60 } ],
} as const;
// 계약 위반(서버가 거절할 입력)일 때 렌더러가 덜 넘치게 쓰는 크기. 계약 판정에는 쓰지 않는다.
export const OVER = { lines: { size: 40, lineH: 58 }, callout: { size: 40, lineH: 58 }, checklist: { size: 40, lineH: 56 } } as const;

export const LIMITS = {
  title: { size: 60, maxLines: 1 },
  lines: { maxLinesEach: 2, maxLinesTotal: 6, minItems: 1, maxItems: 4, markMaxChars: 12 },
  fanout: { hubMaxLines: 2, itemMaxLines: 1, minItems: 2, maxItems: 4 },
  table: { rowMaxLines: 1, colMaxLines: 1, cellMaxLines: 2, minRows: 2, maxRows: 4, minCols: 2, maxCols: 4 },
  flow: { maxLines: 2, minItems: 2, maxItems: 4 },
  callout: { badgeMaxLines: 1, maxLinesEach: 2, maxLinesTotal: 4, minItems: 1, maxItems: 2 },
  contrast: { maxLinesEach: 3, labelMaxLines: 1, items: 2 },
  checklist: { maxLinesEach: 2, maxLinesTotal: 7, minItems: 3, maxItems: 5 },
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

// explain_table 칸 값. 모르는 값이나 빠진 칸은 빈칸으로 그린다 (계약에서는 거절).
export const CELL_VALUES = ["check", "x", "none"] as const;
export type CellValue = (typeof CELL_VALUES)[number];
export const cellAt = (cells: unknown, r: number, c: number): CellValue => {
  const row = Array.isArray(cells) ? cells[r] : undefined;
  const v = Array.isArray(row) ? row[c] : undefined;
  return v === "check" || v === "x" ? v : "none";
};
const inRange = (n: number, min: number, max: number) => n >= min && n <= max;
const lastOf = <T>(steps: readonly T[]) => steps[steps.length - 1];

// explain_table: 행 이름은 모두 한 줄에 들어가는 가장 큰 단계(48 -> 44 -> 40, 글 폭 560px), 열 이름은 모두 한 줄에 들어가는 가장 큰 단계
// (40 -> 36 -> 32, 글 폭은 열 수에 따라 TABLE_COL_TEXT_W). 계약 = 가장 작은 단계에서 모두 한 줄, 행 2~4개, 열 2~4개, cells 가 행 x 열 모양이고 값이 check·x·none.
export const tableStep = (rows: string[], columns: string[], cells?: unknown) => {
  const L = LIMITS.table;
  const shapeOk =
    inRange(rows.length, L.minRows, L.maxRows) &&
    inRange(columns.length, L.minCols, L.maxCols) &&
    Array.isArray(cells) &&
    cells.length === rows.length &&
    cells.every((r) => Array.isArray(r) && r.length === columns.length && r.every((v) => (CELL_VALUES as readonly unknown[]).includes(v)));
  const colW = TABLE_COL_TEXT_W[columns.length] ?? TABLE_COL_TEXT_W[L.maxCols];
  const row = STEPS.tableRow.find((s) => rows.every((t) => estimateLines(t, cap(TEXT_W.tableRow, s.size)) <= L.rowMaxLines));
  const col = STEPS.tableCol.find((s) => columns.every((t) => estimateLines(t, cap(colW, s.size)) <= L.colMaxLines));
  return { row: row ?? lastOf(STEPS.tableRow), col: col ?? lastOf(STEPS.tableCol), ok: shapeOk && row !== undefined && col !== undefined };
};

// explain_table 글 칸 표(cells 대신 texts): 행 이름·열 이름·칸 글이 모두 같은 폭(TABLE_TEXT_W)에 들어가는 가장 큰 단계를 각각 고른다.
// 행 이름 48 -> 44 -> 40 한 줄, 열 이름 40 -> 36 -> 32 한 줄, 칸 글 40 -> 36 -> 32 두 줄 이내이고 단어 중간에서 끊기지 않음 (장면 전체에 한 크기).
// 계약 = 가장 작은 단계에서 그렇게 되는 것, 행 2~4개, 열 2~4개, texts 가 행 x 열 문자열이고 빈칸이 아닌 칸이 하나 이상.
export const tableTextStep = (rows: string[], columns: string[], texts?: unknown) => {
  const L = LIMITS.table;
  const shapeOk =
    inRange(rows.length, L.minRows, L.maxRows) &&
    inRange(columns.length, L.minCols, L.maxCols) &&
    Array.isArray(texts) &&
    texts.length === rows.length &&
    texts.every((r) => Array.isArray(r) && r.length === columns.length && r.every((v) => typeof v === "string"));
  const filled: string[] = shapeOk ? (texts as string[][]).flat().filter((v) => v.trim() !== "") : [];
  const w = TABLE_TEXT_W[columns.length] ?? TABLE_TEXT_W[L.maxCols];
  const row = STEPS.tableRow.find((s) => rows.every((t) => estimateLines(t, cap(w, s.size)) <= L.rowMaxLines));
  const col = STEPS.tableCol.find((s) => columns.every((t) => estimateLines(t, cap(w, s.size)) <= L.colMaxLines));
  const cell = STEPS.tableCell.find((s) => filled.every((t) => estimateLines(t, cap(w, s.size)) <= L.cellMaxLines && longestWordEm(t) <= cap(w, s.size)));
  return {
    row: row ?? lastOf(STEPS.tableRow),
    col: col ?? lastOf(STEPS.tableCol),
    cell: cell ?? lastOf(STEPS.tableCell),
    ok: shapeOk && filled.length > 0 && row !== undefined && col !== undefined && cell !== undefined,
  };
};

// 칸 글 하나 (글 칸 표). 문자열이 아니거나 빠진 칸은 빈칸.
export const textAt = (texts: unknown, r: number, c: number): string => {
  const row = Array.isArray(texts) ? texts[r] : undefined;
  const v = Array.isArray(row) ? row[c] : undefined;
  return typeof v === "string" ? v : "";
};

// 글 칸 표 숫자 강조 (표시만, 계약 계산 tableTextStep 은 그대로): 칸 글이 숫자로 시작하면("12장면", "1,000원", "2.5배")
// 숫자는 포인트 색·굵게·NUMBER_SCALE 배, 나머지(단위)는 본문 색. 넘침을 막기 위해 숫자 칸이 모두 숫자 폭을 NUMBER_SCALE 배로 셌을 때
// 한 줄에 들어가야 켠다 (하나라도 넘으면 장면 전체를 평소처럼: 칸마다 모양이 달라지지 않게). 숫자 칸이 없으면 끈다.
export const NUMBER_SCALE = 1.25;
const LEAD_NUMBER = /^\d+(?:[.,]\d+)*/;
export const numberLead = (text: string): { num: string; rest: string } | null => {
  const m = LEAD_NUMBER.exec(text);
  return m ? { num: m[0], rest: text.slice(m[0].length) } : null;
};
export const numberEmphasis = (texts: unknown, columns: number, cellSize: number): boolean => {
  if (!Array.isArray(texts)) return false;
  const w = TABLE_TEXT_W[columns] ?? TABLE_TEXT_W[LIMITS.table.maxCols];
  const leads = texts.flat().filter((v): v is string => typeof v === "string").map((t) => numberLead(t.trim())).filter((x): x is { num: string; rest: string } => x !== null);
  return leads.length > 0 && leads.every(({ num, rest }) => widthEm(num) * NUMBER_SCALE + widthEm(rest) <= cap(w, cellSize));
};

// 배치 버전 3 글 칸 표: 칸 안의 숫자 전부("최대 12장면" -> 12, "30MB·PPT 60장" -> 30·60)를 강조한다 (버전 1·2 는 위 numberLead·numberEmphasis 그대로).
// 숫자 = 바로 앞이 영문자·숫자·마침표·쉼표가 아닌 곳에서 시작하는 숫자 덩어리. "MP4", "H2", "v1.2" 의 숫자는 낱말의 일부라 뺀다.
const NUMBER_RUN = /(?<![A-Za-z0-9.,])\d+(?:[.,]\d+)*/g;
export type TextPiece = { text: string; num: boolean };
export const numberPieces = (text: string): TextPiece[] => {
  const out: TextPiece[] = [];
  let at = 0;
  for (const m of text.matchAll(NUMBER_RUN)) {
    const i = m.index ?? 0;
    if (i > at) out.push({ text: text.slice(at, i), num: false });
    out.push({ text: m[0], num: true });
    at = i + m[0].length;
  }
  if (at < text.length) out.push({ text: text.slice(at), num: false });
  return out;
};
// 버전 3 의 NUMBER_SCALE 배 판정: numberEmphasis 와 같은 규칙을 숫자 위치와 상관없이 쓴다. 숫자가 있는 칸이 모두 숫자 폭을 NUMBER_SCALE 배로 셌을 때
// 한 줄에 들어가야 켠다 (하나라도 넘으면 장면 전체가 1배: 색·굵게·카운트업은 그대로). 숫자로 시작하는 칸만 있으면 numberEmphasis 와 결과가 같다.
export const numberScaleFits = (texts: unknown, columns: number, cellSize: number): boolean => {
  if (!Array.isArray(texts)) return false;
  const w = TABLE_TEXT_W[columns] ?? TABLE_TEXT_W[LIMITS.table.maxCols];
  const cells = texts.flat().filter((v): v is string => typeof v === "string").map((t) => numberPieces(t.trim())).filter((ps) => ps.some((p) => p.num));
  return cells.length > 0 && cells.every((ps) => ps.reduce((sum, p) => sum + widthEm(p.text) * (p.num ? NUMBER_SCALE : 1), 0) <= cap(w, cellSize));
};

// explain_flow: 모든 단계가 2줄 안에 들어가고 단어 중간에서 끊기지 않는 가장 큰 단계 하나를 장면 전체에 쓴다 (48 -> 44 -> 40, 글 폭은 단계 수에 따라 FLOW_TEXT_W).
// 계약 = 가장 작은 단계(40)에서 그렇게 되는 것, 단계 2~4개. lines 는 가장 줄이 많은 단계의 줄 수 (상자 높이를 맞춘다).
export const flowStep = (steps: string[]) => {
  const L = LIMITS.flow;
  const countOk = inRange(steps.length, L.minItems, L.maxItems);
  const w = FLOW_TEXT_W[steps.length] ?? FLOW_TEXT_W[L.maxItems];
  const linesAt = (size: number) => Math.max(1, ...steps.map((t) => estimateLines(t, cap(w, size))));
  for (const s of STEPS.flow) {
    const c = cap(w, s.size);
    if (steps.every((t) => estimateLines(t, c) <= L.maxLines && longestWordEm(t) <= c)) return { ...s, lines: linesAt(s.size), ok: countOk };
  }
  const s = lastOf(STEPS.flow);
  return { ...s, lines: linesAt(s.size), ok: false };
};

// explain_callout 강조 라벨(badge, 마커 없음): 한 줄에 들어가는 가장 큰 단계 (80 -> 72 -> 64, 글 폭 720px). 계약 = 64px 에서 한 줄이고 비어 있지 않음.
export const calloutBadgeStep = (badge: string) => {
  const s = STEPS.badge.find((st) => estimateLines(badge, cap(TEXT_W.badge, st.size)) <= LIMITS.callout.badgeMaxLines);
  const used = s ?? lastOf(STEPS.badge);
  return { ...used, lines: estimateLines(badge, cap(TEXT_W.badge, used.size)), ok: s !== undefined && badge.trim().length > 0 };
};

// explain_callout 문장: 문장당 2줄, 합계 4줄 안에 들어가는 가장 큰 단계 (56 -> 48, 글 폭 1384px). 계약 = 48px 에서 그렇게 되는 것, 문장 1~2개.
// 넘는 입력은 40px 로 줄여 덜 넘치게만 한다 (explain_lines 와 같은 방식).
export const calloutStep = (bullets: string[], marks?: (string | null)[]) => {
  const L = LIMITS.callout;
  const count = (size: number) => bullets.map((b, i) => estimateLines(b, cap(TEXT_W.callout, size), validMark(b, marks?.[i])));
  const countOk = inRange(bullets.length, L.minItems, L.maxItems);
  for (const s of STEPS.callout) {
    const each = count(s.size);
    if (countOk && each.every((n) => n <= L.maxLinesEach) && each.reduce((a, b) => a + b, 0) <= L.maxLinesTotal) return { ...s, lines: each, ok: true };
  }
  return { ...OVER.callout, lines: count(OVER.callout.size), ok: false };
};

// explain_contrast [전, 후] 글: 칸마다 3줄 안에 들어가고 단어 중간에서 끊기지 않는 가장 큰 단계 하나를 두 칸에 쓴다 (48 -> 44 -> 40, 글 폭 688px).
// 계약 = 가장 작은 단계(40)에서 그렇게 되는 것, 항목 정확히 2개. 3줄 x 60 = 180 으로 상자 높이(332)를 고정한다.
export const contrastStep = (bullets: string[]) => {
  const L = LIMITS.contrast;
  const countOk = bullets.length === L.items;
  const count = (size: number) => bullets.map((b) => estimateLines(b, cap(TEXT_W.contrast, size)));
  for (const s of STEPS.contrast) {
    const c = cap(TEXT_W.contrast, s.size);
    if (bullets.every((b) => estimateLines(b, c) <= L.maxLinesEach && longestWordEm(b) <= c)) return { ...s, lines: count(s.size), ok: countOk };
  }
  const s = lastOf(STEPS.contrast);
  return { ...s, lines: count(s.size), ok: false };
};

// explain_contrast 칸 라벨 2개(마커 없음): 40px 한 줄 (글 폭 604px). 계약 = 2개, 비어 있지 않고 한 줄.
export const contrastLabelStep = (labels: string[]) => {
  const L = LIMITS.contrast;
  const s = lastOf(STEPS.contrastLabel);
  const lines = labels.map((t) => estimateLines(t, cap(TEXT_W.contrastLabel, s.size)));
  const ok = labels.length === L.items && labels.every((t) => t.trim().length > 0) && lines.every((n) => n <= L.labelMaxLines);
  return { ...s, lines, ok };
};

// explain_checklist 확인 항목: 항목당 2줄, 합계 7줄 안에 들어가는 가장 큰 단계 (48 -> 44, 글 폭 1360px). 계약 = 44px 에서 그렇게 되는 것, 항목 3~5개.
// 최악(48px 7줄 + 간격 28 x 4) = 66 x 7 + 112 = 574 <= 624 (본문 시작 y 316 에서 안전 영역 940 까지). 넘는 입력은 40px 로 줄여 덜 넘치게만 한다.
export const checklistStep = (bullets: string[]) => {
  const L = LIMITS.checklist;
  const count = (size: number) => bullets.map((b) => estimateLines(b, cap(TEXT_W.checklist, size)));
  const countOk = inRange(bullets.length, L.minItems, L.maxItems);
  for (const s of STEPS.checklist) {
    const each = count(s.size);
    if (countOk && each.every((n) => n <= L.maxLinesEach) && each.reduce((a, b) => a + b, 0) <= L.maxLinesTotal) return { ...s, lines: each, ok: true };
  }
  return { ...OVER.checklist, lines: count(OVER.checklist.size), ok: false };
};

export const titleFits = (title: string) => estimateLines(title, cap(TEXT_W.title, LIMITS.title.size)) <= LIMITS.title.maxLines;

// ---------------------------------------------------------------------------------------------------------------
// 배치 버전 4 (src/v4) 글 한도. 모양마다 글 칸 폭(px)과 높이(px) 안에 들어가는 가장 큰 글자 단계를 고른다.
// 첫 단계 = 지금 컴포넌트의 글자 크기(한도 안의 글은 화면이 그대로), 넘치면 한 단계씩 줄인다 (본문 최소 28).
// 가장 작은 단계에서도 넘치면 ok: false (자르지 않고 그 크기로 그린다). 서버 계약(v3 한도)은 그대로이고,
// 이 함수들은 렌더러가 글자 크기를 고를 때와 서버(text_budget.py, 같은 사례 파일)가 넘침을 미리 볼 때 쓴다.
// 폭·높이 값은 src/v4/*.tsx 의 배치와 같아야 한다 (근거는 각 함수 주석, docs/Architecture.md 7장 "배치 버전 4").
type V4Step = { size: number; lineH: number };
const v = (size: number, lineH: number): V4Step => ({ size, lineH });
const V4_INNER_W = 1680; // 1920 - 120 x 2
const V4_GAP = 28;
const V4_CONTENT_H = 500; // 380 ~ 880
const evenW = (n: number, gap = V4_GAP) => Math.floor((V4_INNER_W - (n - 1) * gap) / Math.max(n, 1));
export const V4_STEPS = {
  columns: [v(40, 54), v(36, 48), v(32, 44), v(28, 38)],
  bentoBig: [v(44, 62), v(40, 56), v(36, 50), v(32, 46), v(28, 40)],
  bentoSmall: [v(42, 56), v(38, 52), v(34, 46), v(30, 42), v(28, 38)],
  listRed: [v(54, 68), v(48, 60), v(42, 54), v(36, 48), v(30, 40)],
  labelRows3: [v(54, 68), v(48, 60), v(42, 54), v(36, 48)],
  labelRows4: [v(44, 56), v(40, 52), v(36, 46), v(32, 42), v(28, 38)],
  labelRows5: [v(36, 46), v(32, 42), v(28, 38)],
  fanoutTop3: [v(42, 56), v(38, 50), v(34, 46), v(30, 40), v(28, 38)],
  fanoutTop4: [v(36, 48), v(32, 44), v(28, 38)],
  fanoutLeft3: [v(46, 60), v(42, 56), v(38, 50), v(34, 46), v(30, 40)],
  fanoutLeft4: [v(38, 50), v(34, 46), v(30, 40), v(28, 38)],
  stepTitle: [v(40, 54), v(36, 48), v(32, 44), v(28, 38)], // 가로 단계, 설명 없음
  stepTitleDesc: [v(38, 50), v(34, 46), v(30, 40), v(28, 38)], // 가로 단계, 설명 있음
  stepRow3: [v(42, 54), v(38, 50), v(34, 46), v(30, 40), v(28, 38)], // 세로 단계 2~3개
  stepRow4: [v(34, 44), v(30, 40), v(28, 38)], // 세로 단계 4개
  compare: [v(42, 60), v(38, 54), v(34, 48), v(30, 42), v(28, 40)],
  callout: [v(88, 114), v(76, 98), v(64, 84), v(56, 74), v(48, 64)],
  cover: [v(120, 140), v(104, 122), v(88, 104), v(76, 90)],
} as const;
export const V4_TABLE_CELL = { wide: [36, 32, 28], dense: [28] } as const; // 칸 글 크기 (행 이름은 +4, 줄 높이 칸 +12·행 이름 +16)

// 글마다 (줄 수 x 줄 높이) <= height 인 가장 큰 단계
const v4FitEach = (texts: string[], textW: number, steps: readonly V4Step[], height: number) => {
  for (const s of steps) {
    if (texts.every((t) => estimateLines(t, cap(textW, s.size)) * s.lineH <= height)) return { size: s.size, lineH: s.lineH, ok: true };
  }
  const s = steps[steps.length - 1];
  return { size: s.size, lineH: s.lineH, ok: false };
};

// columns: 칸 폭 evenW(n) - 안쪽 여백 38 x 2, 글 높이 = 500 - 위아래 여백 48 + 52 - 번호 88 = 312
export const v4ColumnsStep = (bullets: string[]) => v4FitEach(bullets, evenW(bullets.length) - 76, V4_STEPS.columns, 312);

// bento: 큰 칸(첫 항목) 폭 720 - 96 = 624, 높이 500 - 106 - 번호 88 = 306.
// 작은 칸(나머지 m 개) 폭 1680 - 720 - 28 - 여백 96 - 번호 72 - 간격 32 = 732, 높이 floor((500 - (m - 1) x 28) / m)
export const v4BentoStep = (bullets: string[]) => {
  const big = v4FitEach(bullets.slice(0, 1), 624, V4_STEPS.bentoBig, 306);
  const rest = bullets.slice(1);
  const small = v4FitEach(rest, 732, V4_STEPS.bentoSmall, Math.floor((V4_CONTENT_H - (rest.length - 1) * V4_GAP) / Math.max(rest.length, 1)));
  return { big: { size: big.size, lineH: big.lineH }, small: { size: small.size, lineH: small.lineH }, ok: big.ok && small.ok };
};

// list_red: 글 폭 1680 - 번호 110 - 간격 48 - 강조 밀기 14 = 1508, 줄 높이 floor(500 / n)
export const v4ListRedStep = (bullets: string[]) => v4FitEach(bullets, 1508, V4_STEPS.listRed, Math.floor(V4_CONTENT_H / Math.max(bullets.length, 1)));

// label_rows: 글 폭 1680 - 안쪽 여백 56 x 2 - 알약(4개 이상 260, 아니면 300) - 간격(4개 이상 40, 아니면 56),
// 줄 높이 floor((500 - 위아래 여백 x 2) / n) (여백 5개 16, 아니면 24)
export const v4LabelRowsStep = (bullets: string[]) => {
  const n = bullets.length;
  const textW = V4_INNER_W - 112 - (n >= 4 ? 260 : 300) - (n >= 4 ? 40 : 56);
  const rowH = Math.floor((V4_CONTENT_H - 2 * (n >= 5 ? 16 : 24)) / Math.max(n, 1));
  return v4FitEach(bullets, textW, n >= 5 ? V4_STEPS.labelRows5 : n === 4 ? V4_STEPS.labelRows4 : V4_STEPS.labelRows3, rowH);
};

// fanout: 8자 이하 항목은 크게(52) 그리므로 9자 이상 항목만 본다.
// top: 카드 폭 evenW(n) - 안쪽 여백 80, 글 높이 334 - 위아래 여백 78 - 아이콘 60 = 196.
// left: 글 폭 942 - 여백 96 - 아이콘 68 - 간격 32 x 2 - 번호 56 = 658, 카드 높이 min(248, floor((680 - (n - 1) x 간격) / n)) - 32
export const FANOUT_SHORT_CHARS = 8;
export const v4FanoutStep = (items: string[], variant: string) => {
  const n = items.length;
  const long = items.filter((t) => Array.from(t).length > FANOUT_SHORT_CHARS);
  if (variant === "top") return v4FitEach(long, evenW(n) - 80, n >= 4 ? V4_STEPS.fanoutTop4 : V4_STEPS.fanoutTop3, 196);
  const cardH = Math.min(248, Math.floor((680 - (n - 1) * (n >= 4 ? 22 : 30)) / Math.max(n, 1)));
  return v4FitEach(long, 658, n >= 4 ? V4_STEPS.fanoutLeft4 : V4_STEPS.fanoutLeft3, cardH - 32);
};

// timeline: 단계마다 제목 줄 x 줄 높이 + (설명이 있으면 간격 + 설명 줄 x 설명 줄 높이) <= 높이. 설명은 본문 최소(28)라 줄이지 않는다.
// horizontal: 글 폭 evenW(n) - 안쪽 여백 68, 높이 388 - 여백 68 - STEP 줄 52 - 간격 28 = 240, 설명 28/40·간격 14.
// vertical: 글 폭 1560 - 여백 96 - STEP 124 - 간격 36 x 2 - 아이콘 58 = 1210, 높이 floor((500 - (n - 1) x 간격) / n) - 8, 설명 28/38·간격 4.
export const v4TimelineStep = (titles: string[], descs: string[], variant: string) => {
  const n = titles.length;
  const hasDesc = descs.some((d) => d.trim() !== "");
  const vertical = variant === "vertical";
  const textW = vertical ? 1210 : evenW(n) - 68;
  const height = vertical ? Math.floor((V4_CONTENT_H - (n - 1) * (n >= 4 ? 18 : 26)) / Math.max(n, 1)) - 8 : 240;
  const descLH = vertical ? 38 : 40;
  const descGap = vertical ? 4 : 14;
  const steps = vertical ? (n >= 4 ? V4_STEPS.stepRow4 : V4_STEPS.stepRow3) : hasDesc ? V4_STEPS.stepTitleDesc : V4_STEPS.stepTitle;
  const need = (s: V4Step, i: number) => {
    const d = descs[i] ?? "";
    return estimateLines(titles[i], cap(textW, s.size)) * s.lineH + (d.trim() ? descGap + estimateLines(d, cap(textW, 28)) * descLH : 0);
  };
  for (const s of steps) if (titles.every((_, i) => need(s, i) <= height)) return { size: s.size, lineH: s.lineH, ok: true };
  const s = steps[steps.length - 1];
  return { size: s.size, lineH: s.lineH, ok: false };
};

// table: 행 이름 칸 = 4열 320 / 3열 380 / 2열 420 (글 폭은 막대·간격 28 을 뺀 값), 열 칸 = (1584 - 행 이름 칸 - 28 x 열 수) / 열 수.
// 행 높이 min(168, floor((430 - (n - 1) x 간격) / n)) (행 카드는 위아래 여백 없이 가운데 정렬, 간격 4행 이상 16, 아니면 22). 칸 글 크기 c: 행 이름 c+4 (줄 높이 c+16), 칸 c (줄 높이 c+12).
// 시작 크기는 4행 또는 4열이면 28, 아니면 36. texts 가 없으면(체크 표) 행 이름만 본다.
export const v4TableStep = (rows: string[], columns: string[], texts?: string[][] | null) => {
  const n = rows.length;
  const k = columns.length;
  const labelW = k >= 4 ? 320 : k === 3 ? 380 : 420;
  const colW = (1584 - labelW - 28 * k) / Math.max(k, 1);
  const rowH = Math.min(168, Math.floor((430 - (n - 1) * (n >= 4 ? 16 : 22)) / Math.max(n, 1)));
  const sizes = n >= 4 || k >= 4 ? V4_TABLE_CELL.dense : V4_TABLE_CELL.wide;
  const cells = Array.isArray(texts) ? texts.flat().filter((t) => typeof t === "string" && t.trim() !== "") : [];
  const fits = (c: number) =>
    rows.every((r) => estimateLines(r, cap(labelW - 28, c + 4)) * (c + 16) <= rowH) && cells.every((t) => estimateLines(t, cap(colW, c)) * (c + 12) <= rowH);
  for (const c of sizes) if (fits(c)) return { size: c, labelSize: c + 4, ok: true };
  const c = sizes[sizes.length - 1];
  return { size: c, labelSize: c + 4, ok: false };
};

// compare: 칸 폭 (1680 - 56) / 2 = 812 - 여백 96 - 아이콘 44 - 간격 20 = 652, 항목 높이 500 - 여백 92 - 머리 46 - 32 - 선 2 - 30 = 298
export const v4CompareStep = (items: string[]) => v4FitEach(items, 652, V4_STEPS.compare, 298);

// callout: 밝은 바탕 가운데 강조색 카드 (src/v4/Callout.tsx 가 이 배치값을 그대로 쓴다). 글 폭 = 1680 - 안쪽 여백 x 2 = 1520.
// 문장 줄 합계 x 줄 높이 <= 카드 높이 - 위아래 여백 - 칩 - 칩 간격 - 선 간격 - 선 (- 부제 간격 - 부제 한 줄) = 336 (부제 있음) / 422 (부제 없음)
export const V4_CALLOUT = { top: 180, height: 680, padY: 64, padX: 80, line: 8, chipH: 52, chipGap: 40, barGap: 32, barH: 6, subtitleH: 54 } as const;
export const v4CalloutStep = (lines: string[], hasSubtitle: boolean) => {
  const C = V4_CALLOUT;
  const textW = V4_INNER_W - 2 * C.padX;
  const height = C.height - 2 * C.padY - C.chipH - C.chipGap - C.barGap - C.barH - (hasSubtitle ? C.barGap + C.subtitleH : 0);
  for (const s of V4_STEPS.callout) {
    if (lines.reduce((sum, t) => sum + estimateLines(t, cap(textW, s.size)), 0) * s.lineH <= height) return { size: s.size, lineH: s.lineH, ok: true };
  }
  const s = V4_STEPS.callout[V4_STEPS.callout.length - 1];
  return { size: s.size, lineH: s.lineH, ok: false };
};

// cover: 제목 줄(adapter 가 둘로 나눈 것)마다 폭 1180 안에 한 줄
export const v4CoverStep = (titleLines: string[]) => {
  for (const s of V4_STEPS.cover) if (titleLines.every((t) => estimateLines(t, cap(1180, s.size)) <= 1)) return { size: s.size, lineH: s.lineH, ok: true };
  const s = V4_STEPS.cover[V4_STEPS.cover.length - 1];
  return { size: s.size, lineH: s.lineH, ok: false };
};

// 머리글 제목 (src/v4/common.tsx V4Header): 폭 1680. 한 줄에 들어가면 92 (줄높이 112),
// 아니면 두 줄 안에 들어가는 가장 큰 단계 80/96 -> 72/88 -> 64/78. 제목 시작 y 152 (머리 92 + 라벨 44 + 간격 16),
// 두 줄이면 152 + 96 x 2 = 344 라 본문 시작 380 까지 36px (최소 24). 가장 작은 단계에서도 두 줄을 넘으면 ok: false.
// Bold 실측(라틴 최대 0.999em, 숫자 최대 0.66em, 한글 0.864em)은 추정 폭(1 / 1 / 0.88) 이하라 Bold 제목도 보수적이다.
export const V4_TITLE = { one: v(92, 112), two: [v(80, 96), v(72, 88), v(64, 78)] } as const;
export const v4TitleStep = (title: string) => {
  const one = V4_TITLE.one;
  if (estimateLines(title, cap(V4_INNER_W, one.size)) <= 1) return { size: one.size, lineH: one.lineH, lines: 1, ok: true };
  for (const s of V4_TITLE.two) {
    const lines = estimateLines(title, cap(V4_INNER_W, s.size));
    if (lines <= 2) return { size: s.size, lineH: s.lineH, lines, ok: true };
  }
  const s = V4_TITLE.two[V4_TITLE.two.length - 1];
  return { size: s.size, lineH: s.lineH, lines: estimateLines(title, cap(V4_INNER_W, s.size)), ok: false };
};
