import { useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, useCardFill, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4ColumnsStep } from "../explainer/textBudget";

// 가로 칸: 흰 카드 n개. 위에 큰 번호(88px Regular, 강조색), 아래 본문. 지금 읽는 카드 1개만 강조색이 왼쪽부터 채워지고(채워진 곳만 흰 글자),
// 살짝 커진다 (common.tsx V4Card, motion.ts fillAt). 본문 굵기는 강조와 상관없이 Medium (채워진 곳·안 채워진 곳 글자가 같은 자리).
export const Columns = ({ title, chip, bullets = [], tones, preview, cues, durationInSeconds, v4Theme, enterStyle = "scale", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const fills = useCardFill(n, cues, durationInSeconds);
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
            <V4Card key={i} h={h} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: w, height: CONTENT_H, ...e }}>
              {(on) => (
                <div style={{ height: "100%", padding: "48px 38px 52px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ fontSize: 88, lineHeight: "88px", fontWeight: W.regular, letterSpacing: "-0.03em", color: on ? V4.white : accent.main }}>{nn(i)}</div>
                    {isWarnAt(tones, i) ? <WarnMark size={60} radius={18} icon={30} /> : null}
                  </div>
                  <div data-slot={on ? undefined : `bullets.${i}`} style={{ fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: W.medium, color: on ? V4.white : V4.text, ...TEXT }}>
                    {text}
                  </div>
                </div>
              )}
            </V4Card>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
