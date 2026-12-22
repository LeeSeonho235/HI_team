import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { validCues } from "../layouts/TitleBullets";
import { TEXT, V4Band, V4Body, V4Frame, V4Header, itemEnter, useAppear, useBand, useCueState, type V4Props } from "./common";
import { DONUT_COUNT_FRAMES, donutCenter, progress01, revealAt } from "./motion";
import { boldEm, fitNumber } from "./fit";
import { CONTENT_H, V4, W, resolveV4Accent, resolveV4Donut } from "./tokens";
import { estimateLines, longestWordEm } from "../explainer/textBudget";

// 도넛(원형) 그래프 (합계 100% 비율용, 순수 SVG — 외부 라이브러리 없음): 왼쪽 항목 목록 + 오른쪽 큰 도넛 (흰 판 없이 회색 바탕 위).
// 강조된 조각만 바깥쪽으로 조금 두꺼워진다 (안쪽 가장자리는 그대로). 가운데: 첫 큐 전에는 합계, 그 뒤에는 강조 항목의 이름과 값
// (값은 그 조각에 맞춰 0부터, motion.ts donutCenter). 이름이 구멍 안에 두 줄로 들어가지 않으면 값만 (이름은 왼쪽 목록에서 강조된다).
// 목록은 예전 동작 그대로: 나타나기 전 50% 불투명, 값은 처음부터 최종값. 회색 바탕 위 보조 글은 V4.subOnBg.
// 강조 줄: accent.main 단색 띠가 앞 줄에서 다음 줄로 미끄러지고 (motion.ts bandAt), 띠가 덮은 곳만 흰 글자 (common.tsx V4Band).
// 띠 자리를 정하려고 줄 높이를 모두 같게 한다 (가장 높은 줄 기준: 이름 줄 수는 estimateLines 로 넉넉하게, 값 칸 폭은 fit.ts boldEm).
// 색 (tokens.ts V4_DONUT): 조각(고리·범례 점)은 slices, 글자(가운데 숫자·강조된 값)는 texts (회색 바탕·tint 모두 4.5:1 이상).
const SIZE = 480;
const C = SIZE / 2;
const R = 178;
const STROKE = 72;
const GROW = 14; // 강조 조각이 바깥쪽으로 두꺼워지는 폭
const HOLE_TEXT_W = 236; // 구멍(지름 2 x (R - STROKE / 2) = 284) 안 글 폭
const CENTER_LABEL = [
  { size: 30, lineH: 38 },
  { size: 28, lineH: 36 },
] as const;
const CIRC = 2 * Math.PI * R;
const LIST_GAP = 72;

const formatNum = (v: number): string => (Number.isInteger(v) ? String(v) : v.toFixed(1).replace(/\.0$/, ""));
// 가운데 이름 글자 크기: 두 줄 안에, 단어 중간에서 끊기지 않게. 없으면 null (값만 보인다)
const centerLabelStep = (label: string) =>
  CENTER_LABEL.find((s) => longestWordEm(label) <= HOLE_TEXT_W / s.size && estimateLines(label, HOLE_TEXT_W / s.size) <= 2) ?? null;

export const DonutChart = ({ title, chip, donuts = [], cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = donuts.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds);
  const cardE = itemEnter(frame, 0, "up");
  const colors = resolveV4Donut(v4Theme);

  const total = donuts.reduce((acc, d) => acc + (Number.isFinite(d.value) && d.value > 0 ? d.value : 0), 0);
  const safeTotal = total > 0 ? total : 100;

  const segments = donuts.reduce<{ frac: number; offsetFrac: number; color: string; text: string }[]>((acc, d, i) => {
    const prev = i > 0 ? acc[i - 1].offsetFrac + acc[i - 1].frac : 0;
    const val = Number.isFinite(d.value) && d.value > 0 ? d.value : 0;
    acc.push({ frac: val / safeTotal, offsetFrac: prev, color: colors.slices[i % 4], text: colors.texts[i % 4] });
    return acc;
  }, []);

  // 가운데: 첫 큐 전에는 합계, 큐가 시작되면 그 항목의 이름과 값 (값은 조각 그리기와 같은 16프레임·같은 곡선으로 0부터)
  const center = donutCenter(frame, validCues(cues, n, durationInSeconds), starts);
  const activeIdx = center.idx;
  const centerValue = activeIdx >= 0 ? donuts[activeIdx].value : Math.round(safeTotal);
  const centerUnit = activeIdx >= 0 ? donuts[activeIdx].unit : donuts[0]?.unit ?? "%";
  const centerColor = activeIdx >= 0 ? segments[activeIdx].text : V4.text;
  const centerCountP = activeIdx >= 0 ? progress01(frame, center.from, DONUT_COUNT_FRAMES) : 1;
  const centerLabel = activeIdx >= 0 ? donuts[activeIdx].label : "";
  const labelStep = centerLabel ? centerLabelStep(centerLabel) : null;
  const centerNum = fitNumber(formatNum(centerValue), centerUnit, HOLE_TEXT_W, { max: labelStep ? 88 : 104, min: 56, unitOf: (s) => Math.max(32, Math.round(s * 0.42)), gap: 4 });

  const donutLeft = V4.innerW - SIZE; // 본문 칸 안 x
  const donutTop = Math.round((CONTENT_H - SIZE) / 2);
  const listW = donutLeft - LIST_GAP;
  const dense = n >= 4;
  const padY = dense ? 16 : 22;
  const L = dense ? { size: 38, lineH: 48, val: 60, valLH: 60, unit: 32 } : { size: 44, lineH: 56, val: 72, valLH: 72, unit: 36 };
  // 값 칸 폭: 모든 줄이 같은 폭 (오른쪽 정렬). 이름 칸 = 목록 폭 - 좌우 여백 24 x 2 - 점 24 - 간격 24 x 2 - 값 칸
  const valW = Math.ceil(Math.max(0, ...donuts.map((d) => boldEm(formatNum(d.value)) * L.val + 4 + boldEm(d.unit ?? "") * L.unit)));
  const labelW = Math.max(120, listW - 48 - 24 - 48 - valW);
  const contentH = (d: { label: string; note?: string }) =>
    Math.max(L.valLH, estimateLines(d.label, labelW / L.size) * L.lineH + (d.note ? 2 + estimateLines(d.note, labelW / 28) * 36 : 0));
  const rowH = Math.min(Math.floor(CONTENT_H / Math.max(n, 1)), Math.max(0, ...donuts.map(contentH)) + 2 * padY);
  const listTop = Math.round((CONTENT_H - n * rowH) / 2);
  const band = useBand(n, cues, durationInSeconds, (i) => ({ x: 0, y: listTop + i * rowH + 3, w: listW, h: rowH - 6 }));

  // 목록 줄들. on = 띠 안의 흰 사본 (같은 배치, 선 없이)
  const rows = (on: boolean) =>
    donuts.map((item, i) => {
      const dim = state.dim[i] ?? 0;
      const rev = revealAt(frame, starts[i]);
      const near = Math.max(state.highlight[i] ?? 0, state.highlight[i - 1] ?? 0); // 강조 띠에 닿는 선은 숨긴다
      const color = on ? V4.white : interpolateColors(dim, [0, 1], [V4.text, V4.subOnBg]);
      // 아직 켜지지 않은 항목도 50% 이상 불투명도 유지 (예전 동작 그대로)
      const rowOp = 0.5 + 0.5 * rev;
      return (
        <div key={i} style={{ position: "absolute", left: 0, top: listTop + i * rowH, width: listW, height: rowH, boxSizing: "border-box", padding: "0 24px", display: "flex", alignItems: "center", gap: 24, opacity: Number(rowOp.toFixed(3)) }}>
          {i > 0 && !on ? <div style={{ position: "absolute", left: 24, right: 0, top: 0, height: 2, backgroundColor: V4.line, opacity: 1 - near }} /> : null}
          {/* 범례 점: 띠 위에서는 흰 테두리 (첫 조각색이 띠 색과 같아도 보이게) */}
          <div style={{ position: "relative", width: 24, height: 24, borderRadius: 12, backgroundColor: segments[i].color, flexShrink: 0, boxShadow: on ? "0 0 0 3px rgba(255, 255, 255, 0.95)" : undefined }} />
          <div style={{ position: "relative", width: labelW, flexShrink: 0 }}>
            <div style={{ fontSize: L.size, lineHeight: `${L.lineH}px`, fontWeight: W.bold, color, ...TEXT }}>{item.label}</div>
            {item.note ? (
              <div style={{ marginTop: 2, fontSize: 28, lineHeight: "36px", fontWeight: W.medium, color: on ? V4.onAccentSub : V4.subOnBg, ...TEXT }}>{item.note}</div>
            ) : null}
          </div>
          <div style={{ position: "relative", width: valW, flexShrink: 0, textAlign: "right", whiteSpace: "nowrap" }}>
            {/* 처음부터 최종값 (세는 곳은 가운데 한 곳) */}
            <span style={{ fontSize: L.val, lineHeight: `${L.valLH}px`, fontWeight: W.bold, letterSpacing: "-0.03em", color }}>{formatNum(item.value)}</span>
            <span style={{ marginLeft: 4, fontSize: L.unit, fontWeight: W.bold, color }}>{item.unit}</span>
          </div>
        </div>
      );
    });

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
        <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H, ...cardE }}>
          {/* 왼쪽: 항목 목록 (줄 사이 연회색 선) */}
          <div style={{ position: "absolute", left: 0, top: 0, width: listW, height: CONTENT_H }}>
            {rows(false)}
            <V4Band rect={band} accent={accent} radius={22} box={{ width: listW, height: CONTENT_H }}>
              {rows(true)}
            </V4Band>
          </div>

          {/* 오른쪽: 큰 도넛 (순수 SVG) */}
          <div style={{ position: "absolute", left: donutLeft, top: donutTop, width: SIZE, height: SIZE, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} style={{ position: "absolute", left: 0, top: 0, overflow: "visible" }}>
              <circle cx={C} cy={C} r={R} fill="none" stroke={V4.barTrack} strokeWidth={STROKE} />
              {segments.map((seg, i) => {
                const start = starts[i];
                const drawP = interpolate(frame, [start, start + DONUT_COUNT_FRAMES], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                  easing: Easing.out(Easing.cubic),
                });
                const h = state.highlight[i] ?? 0;
                const dim = state.dim[i] ?? 0;
                // 강조 조각: 안쪽 가장자리는 그대로, 바깥쪽으로 GROW 만큼 두껍게 (반지름 + GROW/2, 굵기 + GROW)
                const r = R + (GROW / 2) * h;
                const circ = 2 * Math.PI * r;
                const gap = seg.frac * CIRC > 14 ? 5 : 0;
                const visLen = Math.max(0, (seg.frac * circ - gap) * drawP);
                const rot = -90 + seg.offsetFrac * 360;
                // 비활성 조각도 55% 이상 불투명도 유지 (프로젝터 가독성)
                const op = activeIdx >= 0 ? 1 - 0.42 * dim : 1;
                return (
                  <circle
                    key={i}
                    cx={C}
                    cy={C}
                    r={Number(r.toFixed(2))}
                    fill="none"
                    stroke={seg.color}
                    strokeWidth={STROKE + GROW * h}
                    strokeDasharray={`${visLen.toFixed(2)} ${circ.toFixed(2)}`}
                    transform={`rotate(${rot.toFixed(2)} ${C} ${C})`}
                    opacity={Number(op.toFixed(3))}
                  />
                );
              })}
            </svg>
            <div style={{ position: "relative", width: HOLE_TEXT_W, display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center" }}>
              {labelStep ? (
                <div style={{ fontSize: labelStep.size, lineHeight: `${labelStep.lineH}px`, fontWeight: W.bold, color: centerColor, marginBottom: 4, ...TEXT }}>{centerLabel}</div>
              ) : null}
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "center", whiteSpace: "nowrap" }}>
                <CountNumber
                  num={formatNum(centerValue)}
                  p={centerCountP}
                  style={{ fontSize: centerNum.size, lineHeight: `${centerNum.size}px`, fontWeight: W.bold, letterSpacing: "-0.04em", color: centerColor }}
                />
                <span style={{ marginLeft: 4, fontSize: centerNum.unit, fontWeight: W.bold, color: centerColor }}>{centerUnit}</span>
              </div>
            </div>
          </div>
        </div>
      </V4Body>
    </V4Frame>
  );
};
