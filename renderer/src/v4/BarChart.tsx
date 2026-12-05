import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { COUNT } from "../explainer/countUp";
import { progress } from "../explainer/common";
import { TEXT, V4Frame, V4Body, V4Header, itemEnter, useCueState, useAppear, type V4Props } from "./common";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";

// 가로 막대 그래프 (새 템플릿 시안): 벤토 흰 카드 안에서 막대가 왼쪽에서 차오르며 수치를 비교한다.
// 지금 읽는 항목의 막대가 강조 그라데이션으로 빛나고, 나머지는 연한 회색으로 차분하게 유지된다.
export const BarChart = ({ title, chip, bars = [], cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bars.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const maxVal = Math.max(...bars.map((b) => b.max ?? b.value), 1);
  const cardE = itemEnter(frame, 0, "up");
  const rowH = Math.floor((CONTENT_H - 96) / Math.max(n, 1));

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div
        style={{
          position: "absolute",
          left: V4.padX,
          top: V4.contentTop,
          width: V4.innerW,
          height: CONTENT_H,
          boxSizing: "border-box",
          padding: "48px 64px",
          borderRadius: V4.radius,
          backgroundColor: V4.white,
          boxShadow: "0 2px 10px rgba(15, 23, 42, 0.03)",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          ...cardE,
        }}
      >
        {bars.map((bar, i) => {
          const h = state.highlight[i] ?? 0;
          const dim = state.dim[i] ?? 0;
          const start = starts[i]; // 막대가 자라고 숫자가 올라가는 시각 = 그 항목을 말할 때 (motion.ts)
          const barP = interpolate(frame, [start, start + 26], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.out(Easing.cubic),
          });
          const countP = progress(frame, start, COUNT.frames);
          const ratio = Math.max(0.08, Math.min(1, bar.value / maxVal));
          const widthPct = (ratio * barP * 100).toFixed(2);
          const labelColor = interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
          const valColor = interpolateColors(h, [0, 1], [interpolateColors(dim, [0, 1], [V4.text, V4.sub]), accent.main]);

          return (
            <div key={i} style={{ height: rowH, display: "flex", alignItems: "center", gap: 40 }}>
              <div style={{ width: 320, flexShrink: 0 }}>
                <div style={{ fontSize: 40, lineHeight: "52px", fontWeight: h > 0.5 ? W.bold : W.medium, color: labelColor, ...TEXT }}>{bar.label}</div>
                {bar.note ? <div style={{ marginTop: 4, fontSize: 28, lineHeight: "36px", fontWeight: W.medium, color: V4.muted, ...TEXT }}>{bar.note}</div> : null}
              </div>

              <div style={{ flex: 1, height: 52, borderRadius: 26, backgroundColor: V4.barTrack, overflow: "hidden", position: "relative" }}>
                <div
                  style={{
                    position: "absolute",
                    left: 0,
                    top: 0,
                    bottom: 0,
                    width: `${widthPct}%`,
                    borderRadius: 26,
                    backgroundColor: V4.track,
                  }}
                />
                <div
                  style={{
                    position: "absolute",
                    left: 0,
                    top: 0,
                    bottom: 0,
                    width: `${widthPct}%`,
                    borderRadius: 26,
                    backgroundImage: cardGradient(accent),
                    opacity: h,
                  }}
                />
              </div>

              <div style={{ width: 220, flexShrink: 0, textAlign: "right", whiteSpace: "nowrap" }}>
                <CountNumber
                  num={String(bar.value)}
                  p={countP}
                  style={{ fontSize: 64, lineHeight: "64px", fontWeight: h > 0.5 ? W.medium : W.light, letterSpacing: "-0.03em", color: valColor }}
                />
                <span style={{ marginLeft: 6, fontSize: 34, fontWeight: W.medium, color: valColor }}>{bar.unit}</span>
              </div>
            </div>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
