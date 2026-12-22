import type {
  ExplainCalloutProps,
  ExplainChecklistProps,
  ExplainContrastProps,
  ExplainFanoutProps,
  ExplainFlowProps,
  ExplainLinesProps,
  ExplainSlideProps,
  ExplainTableProps,
  SceneProps,
} from "../types";
import type { V4BarItem, V4CompareMode, V4DonutItem, V4LinePoint, V4Props } from "./common";
import type { V4IconName } from "./icons";

// 좌우 비교 칸 라벨의 짝 낱말 (서버 server/pipeline/outline.py 의 PAIR_WORDS 와 같은 묶음). [왼쪽 낱말, 오른쪽 낱말]
// 왼쪽·오른쪽이 같은 묶음의 제 쪽이면 방향이 있는 비교로 본다 (거꾸로 놓였거나 다른 라벨이면 나란한 비교).
const CONTRAST_PAIRS: { mode: Exclude<V4CompareMode, "parallel">; badges: [string, string]; sides: [string[], string[]] }[] = [
  { mode: "change", badges: ["BEFORE", "AFTER"], sides: [["바꾸기 전", "고치기 전", "전", "before"], ["바꾼 뒤", "바꾼 후", "고친 뒤", "고친 후", "후", "after"]] },
  { mode: "right_wrong", badges: ["BAD", "GOOD"], sides: [["나쁜 예", "잘못된 예", "틀린 예"], ["좋은 예", "올바른 예", "바른 예"]] },
  { mode: "right_wrong", badges: ["DON'T", "DO"], sides: [["하지 말 것", "하지 말아야 할 것"], ["할 것", "해야 할 것"]] },
  { mode: "right_wrong", badges: ["DON'T", "DO"], sides: [["금지"], ["허용"]] },
];
// 한두 글자 낱말("전", "후", "금지", "허용")은 라벨 끝에 올 때만 ("도입 전" 은 맞고 "전체 공개" 는 아니다)
const pairSide = (label: string, sides: [string[], string[]]): number => {
  const t = label.trim().toLowerCase().replace(/\s+/g, " ");
  let best = -1;
  let bestLen = 0;
  sides.forEach((words, side) => {
    for (const w of words) {
      const hit = w.length <= 2 ? t === w || t.endsWith(w) : t.includes(w);
      if (hit && w.length > bestLen) {
        best = side;
        bestLen = w.length;
      }
    }
  });
  return best;
};

export const contrastMode = (left: string, right: string): { mode: V4CompareMode; badges: [string, string] } => {
  for (const pair of CONTRAST_PAIRS) {
    if (pairSide(left, pair.sides) === 0 && pairSide(right, pair.sides) === 1) return { mode: pair.mode, badges: pair.badges };
  }
  return { mode: "parallel", badges: ["", ""] };
};

// 섹션 라벨("01 · ...", "02 · ...")의 앞 번호와 제목으로 결정적 변주 인덱스를 만든다 (무작위 없음).
const sectionNumber = (label?: string): number => {
  if (!label) return 0;
  const m = label.match(/\d+/);
  return m ? Number(m[0]) : 0;
};

const ICON_RULES: [RegExp, V4IconName][] = [
  [/목록|리스트|항목|요약|정리/, "list"],
  [/받기|다운|내려받|저장|내보내/, "download"],
  [/올리|업로드|넣기|입력|첨부/, "upload"],
  [/끌어|옮기|이동|드래그|위치/, "move"],
  [/고치|수정|편집|다듬|교정|바꾸/, "edit"],
  [/목소리|음성|발음|녹음|소리|읽/, "mic"],
  [/영상|재생|만들기|생성|그리/, "play"],
  [/다시|반복|갱신|새로|업데이트/, "refresh"],
  [/문서|자료|슬라이드|목차|ppt|파일|원문|표/i, "file"],
  [/확인|점검|체크|비교|검토|완료/, "check"],
  [/시간|분|초|일정|기간|속도/, "clock"],
  [/설정|조정|옵션|규칙|한도/, "sliders"],
  [/화면|카드|구성|계층|단계|흐름|배치/, "layers"],
];
const ICON_POOL: V4IconName[] = ["list", "layers", "file", "play", "edit", "upload", "download", "mic", "move", "check", "refresh", "sliders", "clock"];

const pickIconsForItems = (items: string[]): V4IconName[] => {
  const used = new Set<V4IconName>();
  return items.map((text, i) => {
    for (const [re, icon] of ICON_RULES) {
      if (re.test(text) && !used.has(icon)) {
        used.add(icon);
        return icon;
      }
    }
    for (let k = 0; k < ICON_POOL.length; k += 1) {
      const cand = ICON_POOL[(i + k) % ICON_POOL.length];
      if (!used.has(cand)) {
        used.add(cand);
        return cand;
      }
    }
    return ICON_POOL[i % ICON_POOL.length];
  });
};

const METRIC_RE = /(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(장면|편|번|회|분|초|시간|일|주|개월|명|개|건|단계|가지|배|%|만원|억원|천원|원|MB|GB|KB|TB|px|점)/g;
const YEAR_RE = /\b(19|20)\d{2}\s*년/;

// 도넛 그래프 조건 (server/media/v4_shape.py _is_donut_sum 과 같다): 2~4개, 모두 0보다 큰 %, 합계 100 (±0.5)
const isDonutSum = (items: { value: number; unit: string }[]): boolean => {
  if (items.length < 2 || items.length > 4) return false;
  if (!items.every((it) => it.unit === "%" && Number.isFinite(it.value) && it.value > 0)) return false;
  const sum = items.reduce((acc, it) => acc + it.value, 0);
  return Math.abs(sum - 100) <= 0.5;
};

type MetricHit = { num: string; value: number; unit: string; caption: string };

const cleanCaption = (raw: string): string =>
  raw
    .replace(/^[\s:：\-—·]+/, "")
    .replace(/[\s:：\-—·.,!?]+$/, "")
    .replace(/\s*(까지|이상|이하|이내|안팎|정도)?\s*(만들어요|할 수 있어요|가능해요|걸려요|필요해요|예요|이에요|입니다|됩니다|돼요)\s*$/u, "")
    .replace(/\s*(최대|약|총)\s*$/u, "")
    .replace(/\s{2,}/g, " ")
    .trim();

const extractMetric = (text: string): MetricHit | null => {
  if (YEAR_RE.test(text)) return null;
  const matches = Array.from(text.matchAll(METRIC_RE));
  if (matches.length !== 1) return null;
  const m = matches[0];
  const num = m[1];
  const unit = m[2];
  const value = Number(num.replace(/,/g, ""));
  if (!Number.isFinite(value) || value <= 0) return null;

  let caption = "";
  for (const sep of [" — ", " - ", ": ", "："]) {
    const idx = text.indexOf(sep);
    if (idx > 0) {
      const left = text.slice(0, idx).trim();
      const right = text.slice(idx + sep.length).trim();
      if (right.includes(m[0]) && !left.includes(m[0])) {
        caption = cleanCaption(left);
        break;
      }
    }
  }
  if (!caption) {
    const before = text.slice(0, m.index ?? 0);
    const after = text.slice((m.index ?? 0) + m[0].length);
    caption = cleanCaption(`${before} ${after}`);
  }
  if (caption.length < 2 || caption.length > 22) return null;
  return { num, value, unit, caption };
};

type TableValue = { label: string; note?: string; value: number; unit: string };

const extractTableValues = (ex: ExplainTableProps): TableValue[] | null => {
  if (!ex.texts || ex.texts.length < 2 || ex.texts.length > 4) return null;
  if (ex.bullets.length !== ex.texts.length) return null;
  // 2열 수치 표(columns 2개: 항목 + 값 -> texts 각 행 1칸 또는 2칸)에서 행마다 수치 하나를 읽는다.
  const valueIdx = ex.texts[0]?.length === 1 ? 0 : ex.texts[0]?.length === 2 ? 1 : -1;
  if (valueIdx < 0) return null;

  const parsed: TableValue[] = [];
  for (let i = 0; i < ex.bullets.length; i += 1) {
    const cell = ex.texts[i]?.[valueIdx] ?? "";
    const matches = Array.from(cell.matchAll(METRIC_RE));
    if (matches.length !== 1) return null;
    const value = Number(matches[0][1].replace(/,/g, ""));
    if (!Number.isFinite(value) || value <= 0) return null;
    const note = valueIdx === 1 ? ex.texts[i]?.[0]?.trim() : undefined;
    parsed.push({ label: ex.bullets[i], note: note && note !== ex.bullets[i] ? note : undefined, value, unit: matches[0][2] });
  }
  return parsed;
};

// ---- 꺾은선 그래프 (line_chart): 시기별 수치. server/media/v4_shape.py _period_point·_period_series·_table_period_series 와 같다 ----
// 기존 수치 읽기(extractMetric·METRIC_RE)는 "1분기"의 "1분", "1주차"의 "1주"를 수치로 읽고 연도가 있으면 포기한다. 그 동작은 그대로 두고,
// 꺾은선은 항목 맨 앞의 시기를 먼저 떼어 낸 뒤 나머지에서 숫자를 읽는 따로 된 함수로 판단한다.
// 시기: 항목 맨 앞, 바로 뒤에 숫자가 붙으면 시기로 보지 않는다 ("1분기12건" 은 아님, "1분기 12건" 은 맞음). "1단계" 같은 순서는 시기가 아니다.
const PERIOD_RES: [string, RegExp][] = [
  ["year", /^(?:19|20)\d{2}\s*년(?:도)?(?!\d)/],
  ["quarter", /^[1-4]\s*분기(?!\d)/],
  ["month", /^(?:1[0-2]|[1-9])\s*월(?!\d)/],
  ["week", /^\d{1,2}\s*주\s*차(?!\d)/],
  ["day", /^\d{1,3}\s*일\s*차(?!\d)/],
  ["round", /^\d{1,3}\s*회\s*차(?!\d)/],
];
const NUMBER_RE = /\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?/g; // METRIC_RE 의 숫자 모양
const LINE_UNITS = "장면|편|번|회|분|초|시간|일|주|개월|명|개|건|단계|가지|배|%|만원|억원|천원|원|MB|GB|KB|TB|px|점"; // METRIC_RE 의 단위 목록 그대로
const UNIT_AFTER_RE = new RegExp(`^\\s*(${LINE_UNITS})`);
const LINE_NO_UNITS = new Set(["단계"]); // 순서이지 수치가 아니다
const MONTH_DATE_UNITS = new Set(["일", "주"]); // "1월 10일" 은 날짜이지 수치가 아니다
const SIGN_RE = /(?:[-−+±]|[▲▼△▽]\s*)$/; // 숫자 바로 앞의 부호·증감 표시 (띄어 쓴 " - " 는 구분 기호라 막지 않는다)
const PARTICLE_RE = /^(에는|에선|에서는|에서|엔|에|은|는|의)(?=[\s:：\-—·,]|$)/; // 시기에 붙은 조사

type PeriodPoint = { kind: string; order: number; label: string; value: number; num: string; unit: string; caption: string };

const extractPeriodPoint = (text: string): PeriodPoint | null => {
  const s = typeof text === "string" ? text.trim() : "";
  let kind = "";
  let m: RegExpMatchArray | null = null;
  for (const [k, rx] of PERIOD_RES) {
    m = s.match(rx);
    if (m) {
      kind = k;
      break;
    }
  }
  if (!m) return null;
  const rest = s.slice(m[0].length);
  const nums = Array.from(rest.matchAll(NUMBER_RE));
  if (nums.length !== 1) return null;
  const n = nums[0];
  const nEnd = (n.index ?? 0) + n[0].length;
  const u = rest.slice(nEnd).match(UNIT_AFTER_RE);
  if (!u || SIGN_RE.test(rest.slice(0, n.index ?? 0))) return null;
  const unit = u[1];
  if (LINE_NO_UNITS.has(unit) || (kind === "month" && MONTH_DATE_UNITS.has(unit))) return null;
  const value = Number(n[0].replace(/,/g, ""));
  if (!Number.isFinite(value) || value < 0) return null;
  const before = rest.slice(0, n.index ?? 0).replace(PARTICLE_RE, "");
  const caption = cleanCaption(`${before} ${rest.slice(nEnd + u[0].length)}`);
  return { kind, order: parseInt(m[0], 10), label: m[0].trim(), value, num: n[0], unit, caption };
};

// 꺾은선 조건: 3~4개, 모두 같은 종류의 시기로 시작, 시기가 앞에서 뒤로 커지고 간격이 일정, 수치 하나씩·같은 단위,
// 수치를 뺀 글이 모두 같음(같은 대상), 값이 모두 같지는 않음. 아니면 null.
const extractPeriodSeries = (items: string[]): PeriodPoint[] | null => {
  if (!Array.isArray(items) || items.length < 3 || items.length > 4) return null;
  const pts = items.map(extractPeriodPoint);
  if (!pts.every((p): p is PeriodPoint => p !== null)) return null;
  const k0 = pts[0];
  if (!pts.every((p) => p.kind === k0.kind && p.unit === k0.unit && p.caption === k0.caption)) return null;
  const steps = new Set(pts.slice(1).map((p, i) => p.order - pts[i].order));
  if (steps.size !== 1 || [...steps][0] <= 0) return null;
  if (new Set(pts.map((p) => p.value)).size < 2) return null;
  return pts;
};

// 표의 꺾은선 조건: 행 이름(bullets)이 시기 그 자체이고, 2열 수치 표(extractTableValues 와 같은 칸: 행마다 [값] 또는 [설명, 값])의 값 칸이 수치 하나.
// 설명 칸이 있으면 모든 행에서 같아야 한다 (비어 있어도 된다). note = 그 설명 (대상 글로 쓴다).
const extractTablePeriodSeries = (ex: ExplainTableProps): { pts: PeriodPoint[]; note: string } | null => {
  const texts = ex.texts;
  if (!Array.isArray(texts) || texts.length === 0 || texts.length !== ex.bullets.length) return null;
  if (!ex.bullets.every((b) => typeof b === "string")) return null;
  const width = Array.isArray(texts[0]) ? texts[0].length : 0;
  if (width !== 1 && width !== 2) return null;
  if (!texts.every((r) => Array.isArray(r) && r.length === width && r.every((c) => typeof c === "string"))) return null;
  if (width === 2 && new Set(texts.map((r) => r[0].trim())).size !== 1) return null;
  const pts = extractPeriodSeries(ex.bullets.map((b, i) => `${b.trim()} ${texts[i][width - 1].trim()}`));
  if (!pts || pts.some((p, i) => p.label !== ex.bullets[i].trim())) return null;
  return { pts, note: width === 2 ? texts[0][0].trim() : "" };
};

// 공통 대상 글: 제목이나 라벨에 이미 있으면 보이지 않는다 (띄어쓰기는 보지 않는다). 원문 글만 쓴다.
const lineSubjectFor = (subject: string, title: string | undefined, label: string | undefined): string | undefined => {
  const s = subject.trim();
  if (!s) return undefined;
  const flat = (t: string | undefined) => (t ?? "").replace(/\s+/g, "");
  return flat(title).includes(flat(s)) || flat(label).includes(flat(s)) ? undefined : s;
};
const toLinePoints = (pts: PeriodPoint[]): V4LinePoint[] => pts.map((p) => ({ label: p.label, value: p.value, num: p.num, unit: p.unit }));

// 같은 단위 수치 비교 -> 가로 막대 그래프
const extractTableBars = (parsed: TableValue[] | null): V4BarItem[] | null => {
  if (!parsed) return null;
  const unit = parsed[0].unit;
  if (!parsed.every((p) => p.unit === unit)) return null;
  if (new Set(parsed.map((p) => p.value)).size < 2) return null;
  const max = Math.max(...parsed.map((p) => p.value));
  return parsed.map((p) => ({ label: p.label, note: p.note, value: p.value, max, unit: p.unit }));
};

const splitTitleLines = (title: string): string[] => {
  const t = title.trim();
  if (t.length <= 12 || !t.includes(" ")) return [t];
  const mid = Math.floor(t.length / 2);
  let best = -1;
  let bestDist = Infinity;
  for (let i = 1; i < t.length - 1; i += 1) {
    if (t[i] === " ") {
      const d = Math.abs(i - mid);
      if (d < bestDist) {
        bestDist = d;
        best = i;
      }
    }
  }
  if (best < 0) return [t];
  return [t.slice(0, best).trim(), t.slice(best + 1).trim()];
};

const splitStep = (raw: string): { title: string; desc: string } => {
  for (const sep of [" — ", " - ", ": "]) {
    const idx = raw.indexOf(sep);
    if (idx > 0 && idx < raw.length - sep.length) {
      return { title: raw.slice(0, idx).trim(), desc: raw.slice(idx + sep.length).trim() };
    }
  }
  return { title: raw, desc: "" };
};

const V4_KINDS = new Set(["cover", "list_red", "columns", "bento", "big_numbers", "bar_chart", "donut_chart", "line_chart", "callout", "timeline", "compare", "label_rows", "fanout", "table"]);
const validShape = (v: unknown): { kind: string; variant?: string } | null => {
  if (!v || typeof v !== "object") return null;
  const o = v as { kind?: unknown; variant?: unknown };
  if (typeof o.kind !== "string" || !V4_KINDS.has(o.kind)) return null;
  return { kind: o.kind, variant: typeof o.variant === "string" ? o.variant : undefined };
};

// 서버가 보내는 기존 SceneProps(layoutVersion: 4, v4 키 없음)를 v4 벤토 컴포넌트 13종(+레이아웃 변형)으로 자동 변환한다.
export const adaptToV4 = (p: SceneProps): V4Props | null => {
  const raw = p as unknown as Partial<V4Props> & ExplainSlideProps;
  if (raw.v4) return raw as V4Props;

  const sec = sectionNumber(raw.label);
  // 서버가 이웃 장면을 보고 정한 모양 (server/media/v4_shape.py, 같은 모양 연속 금지). 틀린 값·없는 값은 무시하고 아래 규칙대로
  const want = validShape(raw.v4Shape);
  const base = {
    ...p,
    layoutVersion: 4 as const,
    v4Theme: p.theme,
    chip: raw.label,
    slideIn: raw.slideIn,
    slideOut: raw.slideOut,
  };

  switch (p.template) {
    case "section_title":
      return {
        ...base,
        v4: "cover", // brand(좌상단 글)는 넣지 않는다: 원문에 없는 글 (시연 fixture 만 v4 키로 직접 지정)
        titleLines: splitTitleLines(p.title),
        subtitle: raw.label,
        slideIn: raw.slideIn ?? false,
      };

    case "explain_lines": {
      const ex = p as ExplainLinesProps;
      const n = ex.bullets.length;
      // 수치 항목 자동 감지: 합계 100% 비율 -> 도넛 그래프, 같은 단위 비교 -> 가로 막대 그래프, 서로 다른 단위 2~3개 -> 큰 숫자
      // 도넛 조건이어도 막대는 따로 계산해 둔다: 서버가 막대로 정해 둔 장면(도넛이 생기기 전에 만든 작업)은 그대로 막대
      let donutShape: V4Props | null = null;
      let barShape: V4Props | null = null;
      let bigShape: V4Props | null = null;
      if (n >= 2 && n <= 4 && !ex.preview) {
        const hits = ex.bullets.map(extractMetric);
        if (hits.every((h): h is MetricHit => h !== null)) {
          if (isDonutSum(hits)) {
            donutShape = { ...base, v4: "donut_chart", bullets: ex.bullets, donuts: hits.map((h) => ({ label: h.caption, value: h.value, unit: h.unit })) };
          }
          const sameUnit = hits.every((h) => h.unit === hits[0].unit);
          const distinctValues = new Set(hits.map((h) => h.value)).size >= 2;
          if (sameUnit && distinctValues) {
            const max = Math.max(...hits.map((h) => h.value));
            barShape = { ...base, v4: "bar_chart", bullets: ex.bullets, bars: hits.map((h) => ({ label: h.caption, value: h.value, max, unit: h.unit })) };
          } else if (n <= 3 && !sameUnit) {
            bigShape = { ...base, v4: "big_numbers", bullets: ex.bullets, numbers: hits.map((h) => ({ num: h.num, unit: h.unit, caption: h.caption })) };
          }
        }
      }
      // 시기별 수치 -> 꺾은선 그래프 (도넛 조건이 아닐 때만: 서버 candidates 와 같다). 꺾은선 전에 저장된 막대·카드는 그대로
      let lineShape: V4Props | null = null;
      if (!donutShape && n >= 3 && n <= 4 && !ex.preview) {
        const pts = extractPeriodSeries(ex.bullets);
        if (pts) lineShape = { ...base, v4: "line_chart", bullets: ex.bullets, points: toLinePoints(pts), lineSubject: lineSubjectFor(pts[0].caption, p.title, raw.label) };
      }
      // 서버가 정한 모양 (scenes.json v4_shape -> props.v4Shape): 이 장면에 그릴 수 있으면 그대로 쓴다
      if (want?.kind === "donut_chart" && donutShape) return donutShape;
      if (want?.kind === "line_chart" && lineShape) return lineShape;
      if (want?.kind === "bar_chart" && barShape) return barShape;
      if (want?.kind === "big_numbers" && bigShape) return bigShape;
      if (want && (want.kind === "columns" || want.kind === "bento" || want.kind === "list_red")) return { ...base, v4: want.kind, bullets: ex.bullets };
      // 서버 값이 없거나 그릴 수 없으면 예전 규칙 (server/media/v4_shape.py candidates 의 첫 후보와 같다)
      if (n === 1) return { ...base, v4: "columns", bullets: ex.bullets };
      if (donutShape) return donutShape;
      if (lineShape) return lineShape;
      if (barShape) return barShape;
      if (bigShape) return bigShape;
      // warn 항목은 모양을 바꾸지 않고 항목에 경고 표시를 붙인다 (예전: list_red 로 바꿈 → 강조색 바탕에서 빨강이 안 보였다)
      if (n === 2 || ex.preview) {
        return { ...base, v4: "list_red", bullets: ex.bullets };
      }
      if (n === 3) {
        // 섹션에 따라 가로 3칸 / 비대칭 벤토(1+2) / 전면 강조 목록을 분산해 반복을 줄인다.
        if (sec > 0 && sec % 3 === 2) {
          return { ...base, v4: "bento", transition: "fade", bullets: ex.bullets };
        }
        if (sec > 0 && sec % 3 === 0) {
          return { ...base, v4: "list_red", transition: "slide-left", bullets: ex.bullets };
        }
        return { ...base, v4: "columns", bullets: ex.bullets };
      }
      return { ...base, v4: "bento", bullets: ex.bullets };
    }

    case "explain_table": {
      const ex = p as ExplainTableProps;
      const values = extractTableValues(ex);
      const bars = extractTableBars(values);
      // 합계 100% 비율 -> 도넛 그래프. 서버가 표·막대로 정해 둔 장면(도넛이 생기기 전에 만든 작업)은 그대로
      const donut = Boolean(values && isDonutSum(values));
      if (values && donut && want?.kind !== "table" && !(want?.kind === "bar_chart" && bars)) {
        const donuts: V4DonutItem[] = values.map((v) => ({ label: v.label, note: v.note, value: v.value, unit: v.unit }));
        return { ...base, v4: "donut_chart", bullets: ex.bullets, donuts };
      }
      // 행 이름이 시기인 수치 표 -> 꺾은선 (도넛 조건이 아닐 때만). 서버가 표·막대로 정해 둔 장면(꺾은선이 생기기 전에 만든 작업)은 그대로.
      // 대상 글: 같은 설명 칸 + 값 칸의 남은 글, 둘 다 없으면 값 열 이름 (모두 원문)
      const line = donut ? null : extractTablePeriodSeries(ex);
      if (line && want?.kind !== "table" && !(want?.kind === "bar_chart" && bars)) {
        const subject = [line.note, line.pts[0].caption].filter(Boolean).join(" ") || (ex.columns?.[ex.columns.length - 1] ?? "");
        return { ...base, v4: "line_chart", bullets: ex.bullets, points: toLinePoints(line.pts), lineSubject: lineSubjectFor(subject, p.title, raw.label) };
      }
      if (bars && want?.kind !== "table") {
        return { ...base, v4: "bar_chart", bullets: ex.bullets, bars };
      }
      return {
        ...base,
        v4: "table",
        bullets: ex.bullets,
        table: { columns: ex.columns, rows: ex.bullets, texts: ex.texts, cells: ex.cells },
      };
    }

    case "explain_fanout": {
      const ex = p as ExplainFanoutProps;
      const icons = pickIconsForItems(ex.bullets);
      // 도입(라벨 없음)은 좌->우 허브형, 본문(짝수 섹션 또는 항목 3개 이상 본문)은 상단 허브형으로 변주해 1번·4번 겹침 해소
      const variant = want?.kind === "fanout" && (want.variant === "top" || want.variant === "left") ? want.variant : raw.label && (sec % 2 === 0 || ex.bullets.length >= 3) ? "top" : "left";
      return {
        ...base,
        v4: "fanout",
        transition: variant === "top" ? "slide-up" : "fade",
        bullets: ex.bullets,
        fanout: {
          hub: ex.hub,
          variant,
          branches: ex.bullets.map((text, i) => ({ text, icon: icons[i] })),
        },
      };
    }

    case "explain_flow": {
      const ex = p as ExplainFlowProps;
      const icons = pickIconsForItems(ex.bullets);
      // 짝수 섹션(02 · ...)의 단계 흐름은 세로 스텝 카드로 변주해 가로 타임라인 반복을 방지한다.
      const timelineVariant = want?.kind === "timeline" && (want.variant === "vertical" || want.variant === "horizontal") ? want.variant : sec > 0 && sec % 2 === 0 ? "vertical" : "horizontal";
      return {
        ...base,
        v4: "timeline",
        timelineVariant,
        transition: timelineVariant === "vertical" ? "slide-left" : "slide-up",
        bullets: ex.bullets,
        steps: ex.bullets.map((b, i) => ({
          step: `STEP ${String(i + 1).padStart(2, "0")}`,
          icon: icons[i],
          ...splitStep(b),
        })),
      };
    }

    case "explain_contrast": {
      const ex = p as ExplainContrastProps;
      // 라벨이 없으면 서버 기본 라벨(잘못된 예 / 올바른 예, server/media/templates.py CONTRAST_DEFAULT_LABELS)
      const leftLabel = ex.labels?.[0]?.trim() || "잘못된 예";
      const rightLabel = ex.labels?.[1]?.trim() || "올바른 예";
      // 전/후·나쁜 예/좋은 예 같은 짝일 때만 꼬리표와 오른쪽 강조. "PPT로 만들기 / 문서로 만들기" 같은 나란한 두 가지는 같은 모양으로
      const { mode, badges } = contrastMode(leftLabel, rightLabel);
      return {
        ...base,
        v4: "compare",
        bullets: ex.bullets,
        compare: {
          mode,
          left: { badge: badges[0], heading: leftLabel, items: [ex.bullets[0] ?? ""] },
          right: { badge: badges[1], heading: rightLabel, items: [ex.bullets[1] ?? ""] },
        },
      };
    }

    case "explain_callout": {
      const ex = p as ExplainCalloutProps;
      return {
        ...base,
        v4: "callout",
        chip: ex.badge || raw.label || undefined, // 둘 다 없으면 칩 없음 (원문에 없는 기본 글을 넣지 않는다)
        calloutLines: ex.bullets.length > 0 ? ex.bullets : [p.title],
        subtitle: ex.bullets.length > 0 ? p.title : undefined,
      };
    }

    case "explain_checklist": {
      const ex = p as ExplainChecklistProps;
      return {
        ...base,
        v4: "label_rows",
        bullets: ex.bullets,
        labels: ex.bullets.map((_, i) => `CHECK ${String(i + 1).padStart(2, "0")}`),
      };
    }

    default:
      return null;
  }
};
