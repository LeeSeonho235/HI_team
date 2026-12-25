// v4 장면 안 움직임의 크기·속도를 한 파일에 모은다 (docs/Architecture.md 7장 "배치 버전 4" 움직임).
// 모두 프레임 번호와 큐(cue)로만 정한다 (무작위·현재 시각 없음). remotion·tsx 를 불러오지 않는 순수 함수라
// scripts/check-v4-adapter.mjs 가 node 로 바로 시험한다.
//
// 규칙 (Leadde 참고 영상과 우리 영상 비교, tmp/review/v4-plan.md):
// - 카드·행·단계 칸은 처음부터 옅은 자리표시로 보이고(skeletonStart), 글은 그 항목을 말하는 시각(자기 큐 e{i+1} 의 첫 시각)에 나타난다.
// - 큐가 없거나 틀리면 예전처럼 처음에 차례로 (fallback). 목차 미리 보기(preview)도 처음에 차례로.
// - 큐가 촘촘하면 앞 항목보다 cueMinGap 프레임 이상 늦게. 장면 끝 직전 큐는 끝나기 전에 다 보이게 당긴다.
// - 진행선·갈래선은 그 항목이 나타날 때 그 항목까지 그려진다 (lineReach).

export const V4_FPS = 30; // theme/tokens.ts FPS 와 같다
export const MOTION = {
  fallback: { base: 10, stagger: 6 }, // 큐가 없을 때 항목 i 의 등장 프레임 = base + i x stagger (예전 값 그대로)
  cueMinGap: 8, // 이웃 항목 등장 사이 최소 프레임
  exitFrames: 10, // 장면 끝 밀려 나가기 (transitions.tsx EXIT_FRAMES)
  appearFrames: 20, // 등장 곡선 길이 (v3 ENTER.frames)
  reveal: { frames: 12, placeholder: 0.4 }, // 자리표시 -> 글 나타나기 프레임, 자리표시 카드 불투명도
  lineDraw: 18, // 선 한 구간이 그려지는 프레임
  // 줄 형태 강조 띠 (LabelRows·TableV4·BarChart·DonutChart 목록·BigNumbers, bandAt): 첫 강조는 제자리에서 왼쪽부터 펼쳐지고,
  // 그 뒤에는 앞 줄에서 다음 줄로 미끄러진다 (끝에서 천천히 멈춤, easeOutCubic). 이동 프레임은 거리에 따라 slideMin~slideMax.
  // 칸 묶음이 다른 곳(BigNumbers 왼쪽 큰 칸 <-> 오른쪽 줄)으로 갈 때는 가로질러 날아가지 않고, 앞 띠는 제자리에서 오른쪽으로 접히며 사라지고
  // 새 띠는 제자리에서 왼쪽부터 펼쳐진다 (cross 프레임, 동시에).
  band: { wipe: 9, slideMin: 10, slideMax: 14, farPx: 360, cross: 11 },
  // 카드 형태 강조 (V4Card): 떠오르기(lift px) + 살짝 커지기(scale, 한쪽으로 커지는 폭은 maxGrowPx 이하라 옆 카드와 겹치지 않는다)
  // 강조색은 카드 안에서 왼쪽부터 채워지고(fill 프레임), 다른 카드로 넘어가면 왼쪽부터 빠진다 (fillAt). 색을 섞어 흐리게 하지 않는다.
  card: { lift: 6, scale: 0.02, maxGrowPx: 10, fill: 11 },
  // 체크 표: 그 줄이 나타날 때 체크·엑스를 왼쪽 칸부터 차례로 그린다 (한 칸 frames, 칸 사이 stagger, 한 줄 전체 rowMax 이내)
  checkDraw: { frames: 8, stagger: 4, rowMax: 20 },
  // 아이콘: 항목 글이 나타날 때 from 배에서 1배로 (easeOutCubic)
  iconIn: { frames: 12, from: 0.9 },
  // 표지 궤도 위 작은 원: 시계 반대 방향으로 degPerSec (장면 내내). linearDeg 까지는 일정하게, 그 뒤로는 천천히 maxDeg 에 다가간다
  // (긴 표지에서도 제목·자막 쪽으로 가지 않게, Cover.tsx)
  orbit: { degPerSec: 2.5, linearDeg: 50, maxDeg: 70 },
  // 꺾은선 (LineChart, lineTimes): 항목을 말할 때(appearStarts) 앞 점에서 그 점까지 선이 draw 프레임 동안 이어지고,
  // 선이 점에 닿는 프레임에 점과 숫자가 함께 나타나며(dot 프레임) 숫자는 그때부터 count 프레임 동안 0부터 센다.
  // 선·점·숫자 세기가 모두 항목 시작부터 draw + count = 20프레임 안에 끝난다 (튕김 없음, easeOutCubic).
  line: { draw: 8, dot: 6, count: 12 },
} as const;

type CueLike = { t: number; target: string };

export const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
export const progress01 = (frame: number, start: number, frames: number) => clamp01((frame - start) / Math.max(frames, 1));
export const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);

// 자리표시(카드 틀)가 나타나는 프레임 = 예전 등장 프레임
export const skeletonStart = (i: number) => MOTION.fallback.base + i * MOTION.fallback.stagger;

// 항목 i 의 글이 나타나는 프레임. cues 는 validCues 로 거른 것 (e1..eN, 장면 길이 안).
export const appearStarts = (n: number, cues: readonly CueLike[], durationInSeconds: number, preview = false): number[] => {
  const latest = Math.max(0, Math.floor(durationInSeconds * V4_FPS) - MOTION.exitFrames - MOTION.appearFrames);
  const out: number[] = [];
  for (let i = 0; i < n; i += 1) {
    const fb = skeletonStart(i);
    const first = preview ? undefined : cues.find((c) => c.target === `e${i + 1}`);
    let s = first ? Math.max(Math.round(first.t * V4_FPS), fb) : fb; // 자리표시보다 먼저 나오지 않는다
    // 큐로 정한 항목만 앞 항목과 cueMinGap 이상 띄운다 (큐가 없으면 예전 간격 그대로). 순서는 항상 앞 -> 뒤
    if (i > 0) s = Math.max(s, out[i - 1] + (first ? MOTION.cueMinGap : 0));
    out.push(Math.min(s, Math.max(latest, fb)));
  }
  return out;
};

// 글이 나타나는 정도 0~1 (자리표시 -> 글)
export const revealAt = (frame: number, start: number) => easeOutCubic(progress01(frame, start, MOTION.reveal.frames));

// 진행선이 그려진 정도 0~1: 항목 i 가 나타날 때 i / (n - 1) 까지 그려진다 (첫 항목은 0, 마지막 항목이 나타나면 1)
export const lineReach = (frame: number, starts: readonly number[]) => {
  const n = starts.length;
  if (n <= 1) return 1;
  let reach = 0;
  starts.forEach((s, i) => {
    reach = Math.max(reach, (i / (n - 1)) * easeOutCubic(progress01(frame, s, MOTION.lineDraw)));
  });
  return reach;
};

// 도넛 가운데 숫자 (DonutChart): 주인 = 가장 최근에 시작된 큐의 항목 (cueState 의 지금 강조 항목과 같고, 강조가 차오르기 시작하는 프레임에 바뀐다).
// 세기 시작 = max(그 큐 프레임, 그 조각이 그려지기 시작하는 프레임): 처음 강조되면 조각이 그려지는 만큼, 다시 강조되면 그 큐에서 0부터 다시 센다.
// cues 는 validCues 로 거른 것 (시각 순서). 첫 큐 전이면 idx -1 (가운데는 합계).
export const DONUT_COUNT_FRAMES = 16; // 조각 그리기와 같은 길이·곡선(easeOutCubic)
export const donutCenter = (frame: number, cues: readonly CueLike[], starts: readonly number[]): { idx: number; from: number } => {
  let idx = -1;
  let from = 0;
  for (const c of cues) {
    const at = c.t * V4_FPS;
    if (at > frame) break;
    const i = Number(c.target.slice(1)) - 1;
    if (!(i >= 0 && i < starts.length)) continue;
    idx = i;
    from = Math.max(at, starts[i]);
  }
  return { idx, from };
};

// ---- 꺾은선 (LineChart) ----
// 항목 i 의 선 시작(from)·점에 닿는 프레임(at). starts = appearStarts (말하는 시각, 큐가 있으면 이웃 사이 cueMinGap(8) = draw 이상).
// 첫 점은 선 없이 시작 시각에 바로. 앞 선이 다 그려진 뒤에 다음 선이 시작한다 (큐가 없어 간격이 6프레임일 때 선이 끊기지 않게).
// 장면 끝(밀려 나가기 exitFrames 전)까지 숫자 세기가 끝나도록, 늦게 시작하는 항목은 선 그리기를 줄인다 (0이면 시작 시각에 바로 닿음).
export type LineTime = { from: number; at: number };
export const lineTimes = (starts: readonly number[], durationInSeconds: number): LineTime[] => {
  const { draw, count } = MOTION.line;
  const end = Math.max(0, Math.floor(durationInSeconds * V4_FPS) - MOTION.exitFrames);
  const out: LineTime[] = [];
  starts.forEach((s, i) => {
    if (i === 0) {
      out.push({ from: s, at: s });
      return;
    }
    const from = Math.max(s, out[i - 1].at);
    out.push({ from, at: from + Math.max(0, Math.min(draw, end - count - from)) });
  });
  return out;
};
// 선 구간 (앞 점 -> 점 i) 이 그려진 정도 0~1
export const lineDrawAt = (frame: number, t: LineTime) => (t.at <= t.from ? (frame >= t.from ? 1 : 0) : easeOutCubic(progress01(frame, t.from, t.at - t.from)));
// 점·숫자가 나타난 정도 0~1 (선이 닿는 프레임부터 dot 프레임)
export const lineDotAt = (frame: number, t: LineTime) => (frame < t.at ? 0 : easeOutCubic(progress01(frame, t.at, MOTION.line.dot)));
// 숫자 세기 진행도 0~1 (CountNumber p: 선형, 곡선은 countText 가 easeOutCubic 으로)
export const lineCountAt = (frame: number, t: LineTime) => progress01(frame, t.at, MOTION.line.count);

// ---- 줄 형태 강조 띠 ----
export type BandRect = { x: number; y: number; w: number; h: number };
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
// 첫 강조는 제자리에서 왼쪽부터 펼쳐진다 (투명도로 겹치지 않아 글자가 늘 흰 바탕 위 본문색이거나 강조색 위 흰색)
// 이동 프레임: 가까우면 slideMin, farPx 이상 떨어지면 slideMax (가운데 점 거리 + 크기 차이)
export const bandSlideFrames = (from: BandRect, to: BandRect) => {
  const { slideMin, slideMax, farPx } = MOTION.band;
  const d = Math.hypot(from.x + from.w / 2 - (to.x + to.w / 2), from.y + from.h / 2 - (to.y + to.h / 2)) + Math.abs(from.w - to.w) / 2 + Math.abs(from.h - to.h) / 2;
  return Math.round(slideMin + (slideMax - slideMin) * clamp01(d / farPx));
};
// 프레임의 띠 조각들. cues 는 validCues 로 거른 것 (시각 순서), rectOf(i) = 항목 i 칸의 자리, groupOf(i) = 칸 묶음 (없으면 모두 한 묶음).
// 띠가 움직이기 시작하는 프레임 = 그 큐의 프레임 (cueState 의 강조 시작과 같다). 첫 큐 전이면 빈 배열 (띠 없음).
// 같은 묶음 안: 지금 자리에서 새 자리로 미끄러진다 (이동 중에 다음 큐가 오면 그 자리에서 이어서, 건너뛰기·뒤로 가기 같은 식, 같은 항목이면 머문다).
// 다른 묶음으로: 지금 띠는 제자리에서 오른쪽으로 접히며 사라지고(left 가 오른쪽 끝으로), 새 칸의 띠는 제자리에서 왼쪽부터 펼쳐진다.
// 마지막 원소가 지금 강조된 칸의 띠, 그 앞은 접히는 중인 띠.
type BandPiece = { kind: "in" | "out" | "slide"; from: BandRect | null; to: BandRect; start: number; frames: number };
const pieceAt = (pc: BandPiece, frame: number): BandRect => {
  const p = easeOutCubic(progress01(frame, pc.start, pc.frames));
  const { to, from } = pc;
  if (pc.kind === "out") return { x: to.x + to.w * p, y: to.y, w: to.w * (1 - p), h: to.h }; // 오른쪽으로 접히며 사라짐
  if (pc.kind === "in" || !from) return { x: to.x, y: to.y, w: to.w * p, h: to.h }; // 왼쪽부터 펼쳐짐
  return { x: lerp(from.x, to.x, p), y: lerp(from.y, to.y, p), w: lerp(from.w, to.w, p), h: lerp(from.h, to.h, p) };
};
export const bandsAt = (
  frame: number,
  cues: readonly CueLike[],
  n: number,
  rectOf: (i: number) => BandRect,
  groupOf: (i: number) => number = () => 0,
): BandRect[] => {
  let main: BandPiece | null = null;
  let group = 0;
  let outs: BandPiece[] = [];
  for (const c of cues) {
    const at = c.t * V4_FPS;
    if (at > frame) break;
    const i = Number(c.target.slice(1)) - 1;
    if (!(i >= 0 && i < n)) continue;
    const to = rectOf(i);
    const g = groupOf(i);
    if (!main) {
      main = { kind: "in", from: null, to, start: at, frames: MOTION.band.wipe };
    } else if (g === group) {
      const from = pieceAt(main, at);
      main = { kind: "slide", from, to, start: at, frames: bandSlideFrames(from, to) };
    } else {
      outs = outs.filter((o) => at < o.start + o.frames);
      outs.push({ kind: "out", from: null, to: pieceAt(main, at), start: at, frames: MOTION.band.cross });
      main = { kind: "in", from: null, to, start: at, frames: MOTION.band.cross };
    }
    group = g;
  }
  if (!main) return [];
  return [...outs.filter((o) => frame < o.start + o.frames).map((o) => pieceAt(o, frame)), pieceAt(main, frame)];
};
// 칸 묶음이 하나일 때의 띠 (지금 강조된 칸의 띠 하나). 첫 큐 전이면 null.
export const bandAt = (frame: number, cues: readonly CueLike[], n: number, rectOf: (i: number) => BandRect): BandRect | null => {
  const all = bandsAt(frame, cues, n, rectOf);
  return all.length ? all[all.length - 1] : null;
};

// ---- 카드 강조 채우기 ----
// 카드 i 에서 강조색이 덮은 가로 구간 [l, r] (0~1, 카드 폭 비율). 그 카드의 큐 프레임에 왼쪽부터 채워지기 시작하고(0~1 -> r),
// 다른 카드의 큐가 오면 같은 프레임에 왼쪽부터 빠진다(l -> r). 채우는 중·빠지는 중에 다시 오면 지금 구간에서 이어서. 첫 큐 전·큐 없음 = 모두 빈 칸.
export type FillSpan = { l: number; r: number };
type FillEv = { from: FillSpan; to: FillSpan; start: number };
const EMPTY: FillSpan = { l: 0, r: 0 };
const fillEvAt = (ev: FillEv | null, frame: number): FillSpan => {
  if (!ev) return EMPTY;
  const p = easeOutCubic(progress01(frame, ev.start, MOTION.card.fill));
  const l = lerp(ev.from.l, ev.to.l, p);
  const r = lerp(ev.from.r, ev.to.r, p);
  return r - l <= 1e-4 ? EMPTY : { l, r };
};
export const fillAt = (frame: number, cues: readonly CueLike[], n: number): FillSpan[] => {
  const ev: (FillEv | null)[] = Array.from({ length: n }, () => null);
  let cur = -1;
  for (const c of cues) {
    const at = c.t * V4_FPS;
    if (at > frame) break;
    const i = Number(c.target.slice(1)) - 1;
    if (!(i >= 0 && i < n) || i === cur) continue;
    if (cur >= 0) {
      const s = fillEvAt(ev[cur], at);
      ev[cur] = { from: s, to: { l: s.r, r: s.r }, start: at };
    }
    ev[i] = { from: fillEvAt(ev[i], at), to: { l: 0, r: 1 }, start: at };
    cur = i;
  }
  return ev.map((e) => fillEvAt(e, frame));
};

// ---- 카드 강조 크기 ----
// 강조도 h(0~1) 일 때 카드 배율. 한쪽으로 커지는 폭 (w x (s - 1) / 2)은 maxGrowPx 이하 (넓은 카드는 덜 커진다).
export const cardScale = (h: number, w: number, hgt = 0) => {
  const { scale, maxGrowPx } = MOTION.card;
  const side = Math.max(w, hgt, 1);
  return 1 + h * Math.min(scale, (2 * maxGrowPx) / side);
};

// ---- 체크 표 그리기 ----
// 줄이 나타나는 프레임 rowStart 에서 j 번째 칸(왼쪽부터)이 그려진 정도 0~1. 칸이 많으면 간격을 줄여 한 줄 전체가 rowMax 안에 끝난다.
export const checkDrawAt = (frame: number, rowStart: number, j: number, cols: number) => {
  const { frames, stagger, rowMax } = MOTION.checkDraw;
  const gap = cols > 1 ? Math.min(stagger, Math.floor((rowMax - frames) / (cols - 1))) : 0;
  return easeOutCubic(progress01(frame, rowStart + j * gap, frames));
};

// ---- 아이콘 나타나기 ----
export const iconInScale = (frame: number, start: number) => {
  const { frames, from } = MOTION.iconIn;
  return from + (1 - from) * easeOutCubic(progress01(frame, start, frames));
};

// ---- 표지 궤도 위 작은 원 ----
// 프레임에서 돌아간 각도(도, 0 이상). 처음 linearDeg 까지는 degPerSec, 그 뒤로는 같은 속도에서 시작해 maxDeg 에 천천히 다가간다 (넘지 않는다).
export const orbitSweep = (frame: number) => {
  const { degPerSec, linearDeg, maxDeg } = MOTION.orbit;
  const t = Math.max(0, frame) / V4_FPS;
  const t0 = linearDeg / degPerSec;
  if (t <= t0) return degPerSec * t;
  const room = maxDeg - linearDeg;
  return linearDeg + room * (1 - Math.exp((-degPerSec * (t - t0)) / room));
};
