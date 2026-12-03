import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Frame, V4Header, itemEnter, textOn, useCueState, type V4Props } from "./common";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";

// 라벨 + 한 줄 요약: 흰 카드 하나 안에 n줄, 줄 사이 연회색 선.
// 지금 읽는 줄은 진한 알약 + 진한 검정 글자, 나머지 줄은 부드럽게 톤을 낮춰 대비를 분명히 한다.
const PAD_X = 56;
const PILL_W = 300;
const PILL_H = 76;
export const LabelRows = ({ title, chip, labels = [], bullets = [], cues, durationInSeconds, v4Theme, enterStyle = "left", audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const rowH = Math.floor((CONTENT_H - 2 * 24) / Math.max(n, 1));
  const cardE = itemEnter(frame, 0, "up");
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} />
      <div
        style={{
          position: "absolute",
          left: V4.padX,
          top: V4.contentTop,
          width: V4.innerW,
          height: CONTENT_H,
          boxSizing: "border-box",
          padding: `24px ${PAD_X}px`,
          borderRadius: V4.radius,
          backgroundColor: V4.white,
          boxShadow: "0 2px 10px rgba(15, 23, 42, 0.03)",
          opacity: cardE.opacity,
        }}
      >
        {bullets.map((text, i) => {
          const e = itemEnter(frame, i + 1, enterStyle);
          const h = state.highlight[i] ?? 0;
          const dim = state.dim[i] ?? 0;
          const rowTextColor = interpolateColors(dim, [0, 1], [V4.text, V4.muted]);
          const pillOpacity = 1 - 0.35 * dim;
          return (
            <div key={i} style={{ position: "relative", height: rowH, display: "flex", alignItems: "center", gap: 56, ...e }}>
              {i > 0 ? <div style={{ position: "absolute", left: 0, right: 0, top: 0, height: 2, backgroundColor: V4.line }} /> : null}
              <div
                style={{
                  position: "relative",
                  width: PILL_W,
                  height: PILL_H,
                  flexShrink: 0,
                  borderRadius: PILL_H / 2,
                  backgroundColor: accent.tint,
                  opacity: pillOpacity,
                  overflow: "hidden",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                {h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundImage: cardGradient(accent), opacity: h }} /> : null}
                <span style={{ position: "relative", fontSize: 36, fontWeight: W.bold, color: textOn(h, accent.main), whiteSpace: "nowrap" }}>{labels[i] ?? ""}</span>
              </div>
              <div style={{ flex: 1, fontSize: 54, lineHeight: "68px", fontWeight: h > 0.5 ? W.bold : W.medium, color: rowTextColor, ...TEXT }}>{text}</div>
            </div>
          );
        })}
      </div>
    </V4Frame>
  );
};
