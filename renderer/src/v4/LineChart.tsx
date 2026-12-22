import { interpolateColors, useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { TEXT, V4Band, V4Body, V4Frame, V4Header, V4Panel, itemEnter, useAppear, useBand, useCueState, type V4Props } from "./common";
import { boldEm } from "./fit";
import { LINE, labelRect, lineLayout, lineNum } from "./lineLayout";
import { lineCountAt, lineDotAt, lineDrawAt, lineTimes } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent, resolveV4Line } from "./tokens";

// 꺾은선 그래프 (시기별 수치, 순수 SVG): 공통 머리글 + 흰 판 하나. 배치(점·숫자·알약 자리)는 lineLayout.ts, 움직임은 motion.ts.
// - 세로축은 0부터, 숫자 축 없이 옅은 가로줄만. 시기 이름은 처음부터 모두 보인다.
// - 항목을 말할 때 앞 점에서 그 점까지 선이 이어지고(아래 면도 선 끝까지), 선이 닿는 프레임에 점과 숫자가 함께 나타나 0부터 센다 (20프레임 안).
// - 말하는 항목(cueState 강조): 큰 점 + 둘레 원 + 아래로 점선, 큰 숫자(강조색), 시기 이름은 강조색 알약 (앞 시기에서 미끄러진다, bandAt).
//   지나간 항목: 작은 점(흰 바탕 + 선 색 테두리), 작은 숫자. 아직 말하지 않은 점·선·숫자는 보이지 않는다.
// - 공통 대상 글(lineSubject, 원문)은 판 왼쪽 위에 작게, 그만큼 그래프 높이를 줄인다.
// - 막대·도넛처럼 항목에는 data-slot 이 없고(숫자·시기는 항목 문장의 일부), warn 표시도 하지 않는다.
export const LineChart = ({ title, chip, points = [], lineSubject, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const lineColor = resolveV4Line(v4Theme);
  const n = points.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목을 말하는 시각 (motion.ts appearStarts)
  const times = lineTimes(starts, durationInSeconds);
  const cardE = itemEnter(frame, 0, "up");
  const L = lineLayout(points, { subject: Boolean(lineSubject), em: boldEm });
  const pill = useBand(n, cues, durationInSeconds, (i) => L.pills[i]);

  // 그려진 선: 첫 점부터, 그려지는 중인 구간은 끝을 앞 점과 그 점 사이에
  const drawn: [number, number][] = [];
  points.forEach((_, i) => {
    if (frame < times[i].from) return;
    if (i === 0) {
      drawn.push([L.xs[0], L.ys[0]]);
      return;
    }
    const q = lineDrawAt(frame, times[i]);
    drawn.push([L.xs[i - 1] + (L.xs[i] - L.xs[i - 1]) * q, L.ys[i - 1] + (L.ys[i] - L.ys[i - 1]) * q]);
  });
  const pts = drawn.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = drawn.length >= 2 ? `${drawn[0][0].toFixed(2)},${LINE.baseY} ${pts} ${drawn[drawn.length - 1][0].toFixed(2)},${LINE.baseY}` : "";

  // 시기 이름 (처음부터 모두). on = 알약 안의 흰 사본 (같은 배치)
  const periods = (on: boolean) =>
    points.map((pt, i) => (
      <div
        key={i}
        style={{
          position: "absolute",
          left: L.pills[i].x,
          top: L.pills[i].y,
          width: L.pills[i].w,
          height: L.pills[i].h,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: LINE.pill.font,
          fontWeight: W.bold,
          letterSpacing: "-0.01em",
          color: on ? V4.white : V4.sub,
          whiteSpace: "nowrap",
        }}
      >
        {pt.label}
      </div>
    ));

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
        <V4Panel style={{ height: CONTENT_H, ...cardE }}>
          {L.subject ? (
            <div style={{ position: "absolute", left: L.subject.x, top: L.subject.y, maxWidth: LINE.w - 2 * LINE.padX, fontSize: L.subject.size, lineHeight: `${L.subject.lineH}px`, fontWeight: W.bold, color: V4.sub, whiteSpace: "nowrap", ...TEXT }}>
              {lineSubject}
            </div>
          ) : null}
          <svg width={LINE.w} height={LINE.h} viewBox={`0 0 ${LINE.w} ${LINE.h}`} style={{ position: "absolute", left: 0, top: 0, overflow: "visible" }}>
            {L.gridYs.map((y, k) => (
              <line key={k} x1={LINE.padX} x2={LINE.w - LINE.padX} y1={y} y2={y} stroke={V4.line} strokeWidth={2} />
            ))}
            <line x1={LINE.padX} x2={LINE.w - LINE.padX} y1={LINE.baseY} y2={LINE.baseY} stroke={V4.track} strokeWidth={2} />
            {area ? <polygon points={area} fill={accent.tint} /> : null}
            {drawn.length >= 2 ? <polyline points={pts} fill="none" stroke={lineColor} strokeWidth={LINE.lineW} strokeLinejoin="round" strokeLinecap="round" /> : null}
            {points.map((_, i) => {
              const d = lineDotAt(frame, times[i]);
              if (d <= 0) return null;
              const h = state.highlight[i] ?? 0;
              const x = L.xs[i];
              const y = L.ys[i];
              const r = (LINE.dot.r + (LINE.dot.rBig - LINE.dot.r) * h) * (0.6 + 0.4 * d);
              return (
                <g key={i} opacity={Number(d.toFixed(3))}>
                  {h > 0.01 ? (
                    <>
                      <line x1={x} x2={x} y1={y + LINE.dot.halo} y2={LINE.baseY} stroke={accent.main} strokeWidth={3} strokeDasharray="5 7" opacity={Number(h.toFixed(3))} />
                      <circle cx={x} cy={y} r={LINE.dot.halo * (0.6 + 0.4 * d)} fill={accent.tint} opacity={Number(h.toFixed(3))} />
                    </>
                  ) : null}
                  <circle
                    cx={x}
                    cy={y}
                    r={Number(r.toFixed(2))}
                    fill={interpolateColors(h, [0, 1], [V4.white, accent.main])}
                    stroke={interpolateColors(h, [0, 1], [lineColor, accent.main])}
                    strokeWidth={LINE.dot.stroke}
                  />
                </g>
              );
            })}
          </svg>

          {/* 숫자: 선이 점에 닿을 때 점과 함께 나타나 0부터 센다. 말하는 항목은 큰 크기·강조색 (자리는 lineLayout 이 크기마다 정한다) */}
          {points.map((pt, i) => {
            const d = lineDotAt(frame, times[i]);
            if (d <= 0) return null;
            const h = state.highlight[i] ?? 0;
            const { big, small } = L.labels[i];
            const size = Math.round((small.size + (big.size - small.size) * h) * 100) / 100;
            const unit = Math.round((small.unit + (big.unit - small.unit) * h) * 100) / 100;
            const bottom = small.bottom + (big.bottom - small.bottom) * h;
            const w = Math.max(labelRect(big).w, labelRect(small).w);
            const color = interpolateColors(h, [0, 1], [V4.text, accent.main]);
            return (
              <div
                key={i}
                style={{
                  position: "absolute",
                  left: L.xs[i] - w / 2,
                  top: bottom - size,
                  width: w,
                  height: size,
                  display: "flex",
                  alignItems: "baseline",
                  justifyContent: "center",
                  whiteSpace: "nowrap",
                  opacity: Number(d.toFixed(3)),
                }}
              >
                <CountNumber num={lineNum(pt.num)} p={lineCountAt(frame, times[i])} style={{ fontSize: size, lineHeight: `${size}px`, fontWeight: W.bold, letterSpacing: "-0.03em", color }} />
                <span style={{ marginLeft: LINE.num.gap, fontSize: unit, fontWeight: W.bold, color }}>{pt.unit}</span>
              </div>
            );
          })}

          {periods(false)}
          <V4Band rect={pill} accent={accent} radius={LINE.pill.h / 2} box={{ width: LINE.w, height: LINE.h }}>
            {periods(true)}
          </V4Band>
        </V4Panel>
      </V4Body>
    </V4Frame>
  );
};
