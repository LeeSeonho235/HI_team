import { useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, useCardFill, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4BentoStep } from "../explainer/textBudget";

// 벤토 격자: 왼쪽 큰 칸(첫 항목) + 오른쪽 작은 칸 세로. 번호는 강조색 Regular. 지금 읽는 카드 1개만 강조색이 왼쪽부터 채워지고(채워진 곳만 흰 글자),
// 살짝 커진다 (common.tsx V4Card, motion.ts fillAt). 본문 굵기는 강조와 상관없이 Medium (채워진 곳·안 채워진 곳 글자가 같은 자리).
const BIG_W = 720;
export const Bento = ({ title, chip, bullets = [], tones, preview, cues, durationInSeconds, v4Theme, enterStyle = "up", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const fills = useCardFill(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds, preview); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const fit = v4BentoStep(bullets); // 큰 칸·작은 칸 각각, 넘치면 글자 한 단계씩 줄인다 (textBudget.ts)
  const rest = bullets.slice(1);
  const smallW = V4.innerW - BIG_W - V4.gap;
  const smallH = Math.floor((CONTENT_H - (rest.length - 1) * V4.gap) / Math.max(rest.length, 1));
  const e0 = itemEnter(frame, 0, enterStyle);
  const h0 = state.highlight[0] ?? 0;
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, display: "flex", gap: V4.gap }}>
        <V4Card h={h0} accent={accent} fill={fills[0]} reveal={revealAt(frame, starts[0])} style={{ width: BIG_W, height: CONTENT_H, ...e0 }}>
          {(on) => (
            <div style={{ height: "100%", padding: "50px 48px 56px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <div style={{ fontSize: 88, lineHeight: "88px", fontWeight: W.regular, letterSpacing: "-0.03em", color: on ? V4.white : accent.main }}>{nn(0)}</div>
                {isWarnAt(tones, 0) ? <WarnMark size={60} radius={18} icon={30} /> : null}
              </div>
              <div data-slot={on ? undefined : "bullets.0"} style={{ fontSize: fit.big.size, lineHeight: `${fit.big.lineH}px`, fontWeight: W.medium, color: on ? V4.white : V4.text, ...TEXT }}>
                {bullets[0]}
              </div>
            </div>
          )}
        </V4Card>
        <div style={{ display: "flex", flexDirection: "column", gap: V4.gap }}>
          {rest.map((text, j) => {
            const i = j + 1;
            const e = itemEnter(frame, i, enterStyle);
            const h = state.highlight[i] ?? 0;
            return (
              <V4Card key={i} h={h} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: smallW, height: smallH, ...e }}>
                {(on) => (
                  <div style={{ height: "100%", padding: "0 48px", display: "flex", alignItems: "center", gap: 32 }}>
                    {isWarnAt(tones, i) ? (
                      <div style={{ width: 72, flexShrink: 0 }}>
                        <WarnMark size={56} radius={16} icon={28} />
                      </div>
                    ) : (
                      <div style={{ width: 72, flexShrink: 0, fontSize: 48, lineHeight: "48px", fontWeight: W.regular, color: on ? V4.white : accent.main }}>{nn(i)}</div>
                    )}
                    <div
                      data-slot={on ? undefined : `bullets.${i}`}
                      style={{ flex: 1, fontSize: fit.small.size, lineHeight: `${fit.small.lineH}px`, fontWeight: W.medium, color: on ? V4.white : V4.text, ...TEXT }}
                    >
                      {text}
                    </div>
                  </div>
                )}
              </V4Card>
            );
          })}
        </div>
      </div>
      </V4Body>
    </V4Frame>
  );
};
