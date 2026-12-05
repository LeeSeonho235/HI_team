import { useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, textOn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4ColumnsStep } from "../explainer/textBudget";

// 가로 칸: 흰 카드 n개. 위에 큰 얇은 번호(88px), 아래 본문. 지금 읽는 카드 1개만 강조 그라데이션 + 흰 글자.
export const Columns = ({ title, chip, bullets = [], tones, preview, cues, durationInSeconds, v4Theme, enterStyle = "scale", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds, preview); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const fit = v4ColumnsStep(bullets); // 넘치면 글자 한 단계씩 줄인다 (textBudget.ts, 본문 최소 28)
  const w = Math.floor((V4.innerW - (n - 1) * V4.gap) / Math.max(n, 1));
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, display: "flex", gap: V4.gap }}>
        {bullets.map((text, i) => {
          const e = itemEnter(frame, i, enterStyle);
          const h = state.highlight[i];
          return (
            <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: w, height: CONTENT_H, ...e }}>
              <div style={{ height: "100%", padding: "48px 38px 52px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <div style={{ fontSize: 88, lineHeight: "88px", fontWeight: W.light, letterSpacing: "-0.03em", color: textOn(h, accent.main) }}>{nn(i)}</div>
                  {isWarnAt(tones, i) ? <WarnMark size={60} radius={18} icon={30} /> : null}
                </div>
                <div data-slot={`bullets.${i}`} style={{ fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: h > 0.5 ? W.bold : W.medium, color: textOn(h), ...TEXT }}>{text}</div>
              </div>
            </V4Card>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
