import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Frame, V4Body, V4Header, itemEnter, textOn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";
import { v4LabelRowsStep } from "../explainer/textBudget";

// 라벨 + 한 줄 요약: 흰 카드 하나 안에 n줄, 줄 사이 연회색 선.
// 지금 읽는 줄은 진한 알약 + 진한 검정 글자, 나머지 줄은 부드럽게 톤을 낮춰 대비를 분명히 한다.
const PAD_X = 56;
export const LabelRows = ({ title, chip, labels = [], bullets = [], cues, durationInSeconds, v4Theme, enterStyle = "left", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const padY = n >= 5 ? 16 : 24;
  const pillW = n >= 4 ? 260 : 300;
  const pillH = n >= 5 ? 54 : n === 4 ? 64 : 76;
  const pillFont = n >= 5 ? 28 : n === 4 ? 32 : 36;
  const fit = v4LabelRowsStep(bullets); // 시작 크기 5개 36 / 4개 44 / 3개 54, 넘치면 한 단계씩 줄인다 (textBudget.ts)
  const textFont = fit.size;
  const textLine = `${fit.lineH}px`;
  const rowH = Math.floor((CONTENT_H - 2 * padY) / Math.max(n, 1));
  const cardE = itemEnter(frame, 0, "up");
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
          padding: `${padY}px ${PAD_X}px`,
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
            <div key={i} style={{ position: "relative", height: rowH, display: "flex", alignItems: "center", gap: n >= 4 ? 40 : 56, ...e }}>
              {i > 0 ? <div style={{ position: "absolute", left: 0, right: 0, top: 0, height: 2, backgroundColor: V4.line }} /> : null}
              <div
                style={{
                  position: "relative",
                  width: pillW,
                  height: pillH,
                  flexShrink: 0,
                  borderRadius: pillH / 2,
                  backgroundColor: accent.tint,
                  opacity: pillOpacity,
                  overflow: "hidden",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                {h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundImage: cardGradient(accent), opacity: h }} /> : null}
                <span style={{ position: "relative", fontSize: pillFont, fontWeight: W.bold, color: textOn(h, accent.main), whiteSpace: "nowrap" }}>{labels[i] ?? ""}</span>
              </div>
              <div data-slot={`bullets.${i}`} style={{ flex: 1, fontSize: textFont, lineHeight: textLine, fontWeight: h > 0.5 ? W.bold : W.medium, color: rowTextColor, ...TEXT, opacity: revealAt(frame, starts[i]) }}>{text}</div>
            </div>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
