// 꺾은선 그래프(LineChart.tsx) 배치: 점 자리, 숫자 크기·자리, 시기 알약 자리, 대상 글 자리.
// remotion·tsx·다른 모듈을 불러오지 않는 순수 함수라 scripts/check-v4-adapter.mjs 가 node 로 바로 시험한다
// (글자 폭 함수 em 은 부르는 쪽이 넘긴다: fit.ts boldEm, Pretendard Bold 실측 이상으로 추정).
// 좌표는 흰 판(화면 x 120, y 380, 1680 x 500) 왼쪽 위 기준.
//
// 규칙:
// - 세로축은 0부터 (바닥선 = 0, 가장 큰 값 = topY). 눈금은 처음부터 고정이라 점이 움직이지 않는다. 숫자 축은 없고 옅은 가로줄만.
// - 판 폭을 항목 수로 나눈 칸 가운데에 점과 시기 이름 (4개 420, 3개 560).
// - 숫자는 모든 항목이 같은 크기 (말하는 항목은 큰 크기, 지나간 항목은 작은 크기). 칸 폭 - colGap 안에 들어가는 가장 큰 크기라
//   이웃 숫자와 가로로 겹치지 않는다. 자리는 점 위: 점(말하는 항목은 둘레 원) 위 clear 만큼, 앞뒤 선이 숫자 칸 양 끝을 지나면 그 선보다 위로.
//   위쪽 한도(대상 글 아래 또는 판 위 edge)를 넘으면 한 단계 작게.
// - 대상 글(공통 대상, 예: "1분기 문의 12건"의 "문의")이 보이면 판 왼쪽 위에 두고, 그만큼 그래프 높이를 줄인다 (topY 를 내린다).

export const LINE = {
  w: 1680,
  h: 500,
  padX: 64, // 가로줄 좌우 여백
  baseY: 394, // 바닥선 = 값 0 (화면 y 774)
  topY: 150, // 가장 큰 값 (대상 글이 없을 때, 화면 y 530)
  edge: 16, // 숫자와 판 위쪽 가장자리 사이 최소
  subject: { top: 24, size: 32, lineH: 40, gap: 16 }, // 대상 글 (판 왼쪽 위, x = padX). 숫자는 그 아래 gap 부터
  pill: { top: 420, h: 60, font: 36, padX: 40, minW: 160 }, // 시기 이름 (말하는 항목은 강조색 알약)
  num: { big: { max: 96, min: 56 }, small: { max: 48, min: 32 }, step: 4, gap: 4, colGap: 24, clear: 10 },
  dot: { r: 9, rBig: 14, halo: 24, stroke: 4 }, // 지나간 점 반지름·테두리, 말하는 점 반지름·둘레 원
  lineW: 6,
} as const;

export const bigUnitOf = (size: number) => Math.max(32, Math.round(size * 0.42));
export const smallUnitOf = (size: number) => Math.max(28, Math.round(size * 0.6));

// 이 템플릿만: 정수 부분이 4자리 이상이면 천 단위 쉼표 (원문에 쉼표가 있으면 그대로). 소수 자리는 원문 그대로. 값은 바꾸지 않는다.
export const lineNum = (num: string): string => {
  if (num.includes(",")) return num;
  const [int, frac] = num.split(".");
  if (int.length < 4) return num;
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (frac !== undefined ? `.${frac}` : "");
};

export type LineRect = { x: number; y: number; w: number; h: number };
export type LineLabel = { cx: number; bottom: number; w: number; size: number; unit: number };
export type LinePointIn = { value: number; num: string; unit: string; label: string };
export type LineLayout = {
  n: number;
  colW: number;
  xs: number[];
  ys: number[];
  topY: number;
  topLimit: number; // 숫자 칸 위쪽 한도
  gridYs: number[]; // 옅은 가로줄 (바닥선 제외)
  pills: LineRect[];
  labels: { big: LineLabel; small: LineLabel }[];
  subject: { x: number; y: number; size: number; lineH: number } | null;
  ok: boolean; // 가장 작은 크기에서도 칸·위쪽 한도에 들어가지 않으면 false (그 크기로 그린다)
};

type Em = (s: string) => number;

export const lineLayout = (points: readonly LinePointIn[], opt: { subject: boolean; em: Em }): LineLayout => {
  const { em } = opt;
  const n = Math.max(points.length, 1);
  const colW = LINE.w / n;
  const xs = points.map((_, i) => colW * (i + 0.5));
  const topLimit = opt.subject ? LINE.subject.top + LINE.subject.lineH + LINE.subject.gap : LINE.edge;
  const topY = Math.max(LINE.topY, topLimit + LINE.num.big.max + LINE.dot.halo + LINE.num.clear);
  const values = points.map((p) => (Number.isFinite(p.value) && p.value > 0 ? p.value : 0));
  const vmax = Math.max(...values, 0) || 1;
  const ys = values.map((v) => LINE.baseY - (v / vmax) * (LINE.baseY - topY));
  const gridYs = [0, 1, 2].map((k) => topY + (k * (LINE.baseY - topY)) / 3);
  const maxW = colW - LINE.num.colGap;

  const widthOf = (p: LinePointIn, size: number, unit: number) => em(lineNum(p.num)) * size + (p.unit ? LINE.num.gap + em(p.unit) * unit : 0);
  // 숫자 칸 아래 끝: 점 위 clearR + clear, 앞뒤 선이 칸 양 끝을 지나는 높이보다 선 굵기 절반 + clear 위
  const bottomOf = (i: number, w: number, clearR: number) => {
    let b = ys[i] - clearR - LINE.num.clear;
    for (const j of [i - 1, i + 1]) {
      if (j < 0 || j >= points.length) continue;
      const frac = Math.min(1, w / 2 / colW);
      b = Math.min(b, ys[i] + (ys[j] - ys[i]) * frac - LINE.lineW / 2 - LINE.num.clear);
    }
    return b;
  };
  const place = (lim: { max: number; min: number }, unitOf: (s: number) => number, clearR: number) => {
    const at = (size: number) => {
      const unit = unitOf(size);
      const boxes = points.map((p, i) => {
        const w = widthOf(p, size, unit);
        return { cx: xs[i], bottom: bottomOf(i, w, clearR), w, size, unit };
      });
      return { boxes, ok: boxes.every((b) => b.w <= maxW && b.bottom - b.size >= topLimit) };
    };
    for (let size = lim.max; size >= lim.min; size -= LINE.num.step) {
      const r = at(size);
      if (r.ok) return r;
    }
    return at(lim.min);
  };
  const big = place(LINE.num.big, bigUnitOf, LINE.dot.halo);
  const small = place(LINE.num.small, smallUnitOf, LINE.dot.r + LINE.dot.stroke);
  const pills = points.map((p, i) => {
    const w = Math.max(LINE.pill.minW, em(p.label) * LINE.pill.font + 2 * LINE.pill.padX);
    return { x: xs[i] - w / 2, y: LINE.pill.top, w, h: LINE.pill.h };
  });
  return {
    n: points.length,
    colW,
    xs,
    ys,
    topY,
    topLimit,
    gridYs,
    pills,
    labels: points.map((_, i) => ({ big: big.boxes[i], small: small.boxes[i] })),
    subject: opt.subject ? { x: LINE.padX, y: LINE.subject.top, size: LINE.subject.size, lineH: LINE.subject.lineH } : null,
    ok: big.ok && small.ok,
  };
};

// ---- 겹침 검사 (check-v4-adapter 가 여러 모양의 값으로 부른다) ----
// 같이 보일 수 있는 상태마다 (모두 작은 숫자 / 항목 k 만 큰 숫자): 숫자 칸끼리, 숫자 칸과 선(굵기 포함)·점(둘레 원 포함),
// 숫자 칸이 판 안(좌우 0~w, 위쪽 한도~바닥선)인지, 시기 알약이 판 안이고 서로 겹치지 않는지. 문제 목록을 돌려준다 (없으면 []).
export const labelRect = (b: LineLabel): LineRect => ({ x: b.cx - b.w / 2, y: b.bottom - b.size, w: b.w, h: b.size });
const overlap = (a: LineRect, b: LineRect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const inRect = (r: LineRect, x: number, y: number, pad: number) => x > r.x - pad && x < r.x + r.w + pad && y > r.y - pad && y < r.y + r.h + pad;
const circleHits = (r: LineRect, cx: number, cy: number, rad: number) => {
  const dx = cx - Math.max(r.x, Math.min(cx, r.x + r.w));
  const dy = cy - Math.max(r.y, Math.min(cy, r.y + r.h));
  return dx * dx + dy * dy < rad * rad;
};
export const lineLayoutProblems = (L: LineLayout): string[] => {
  const out: string[] = [];
  const states = [-1, ...L.xs.map((_, k) => k)];
  for (const k of states) {
    const rects = L.labels.map((l, i) => labelRect(i === k ? l.big : l.small));
    rects.forEach((r, i) => {
      const tag = `${k < 0 ? "모두 작게" : `${k + 1}번 크게`} ${i + 1}번 숫자`;
      if (r.x < 0 || r.x + r.w > L.colW * L.n || r.y < L.topLimit || r.y + r.h > LINE.baseY) out.push(`${tag}: 판 밖 ${JSON.stringify(r)}`);
      rects.forEach((o, j) => {
        if (j > i && overlap(r, o)) out.push(`${tag}: ${j + 1}번 숫자와 겹침`);
      });
      for (let s = 1; s < L.n; s += 1) {
        for (let t = 0; t <= 60; t += 1) {
          const x = L.xs[s - 1] + ((L.xs[s] - L.xs[s - 1]) * t) / 60;
          const y = L.ys[s - 1] + ((L.ys[s] - L.ys[s - 1]) * t) / 60;
          if (inRect(r, x, y, LINE.lineW / 2)) {
            out.push(`${tag}: ${s}~${s + 1}번 선과 겹침`);
            break;
          }
        }
      }
      L.xs.forEach((x, j) => {
        const rad = j === k ? LINE.dot.halo : LINE.dot.r + LINE.dot.stroke;
        if (circleHits(r, x, L.ys[j], rad)) out.push(`${tag}: ${j + 1}번 점과 겹침`);
      });
    });
  }
  L.pills.forEach((p, i) => {
    if (p.x < 0 || p.x + p.w > L.colW * L.n || p.y + p.h > LINE.h) out.push(`${i + 1}번 알약: 판 밖`);
    if (i > 0 && overlap(p, L.pills[i - 1])) out.push(`${i + 1}번 알약: 앞 알약과 겹침`);
  });
  if (!L.ok) out.push("가장 작은 숫자 크기에서도 칸·위쪽 한도에 들어가지 않음");
  return out;
};
