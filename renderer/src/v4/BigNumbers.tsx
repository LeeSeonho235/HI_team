import { useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { COUNT } from "../explainer/countUp";
import { progress } from "../explainer/common";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, itemEnter, textOn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";

// 큰 숫자: 왼쪽 큰 칸(숫자 약 260px) + 오른쪽 흰 칸(숫자 약 200px).
// 지금 읽는 카드 1개만 강조 그라데이션 + 흰 글자로 바뀌며, 숫자는 countUp 으로 올라간다.
const BIG_W = 700;
export const BigNumbers = ({ title, chip, numbers = [], cues, durationInSeconds, v4Theme, enterStyle = "scale", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = numbers.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const bigW = n === 2 ? Math.floor((V4.innerW - V4.gap) / 2) : BIG_W;
  const smallW = n === 2 ? bigW : Math.floor((V4.innerW - BIG_W - (n - 1) * V4.gap) / Math.max(n - 1, 1));
  const countP = (i: number) => progress(frame, starts[i], COUNT.frames); // 숫자는 그 카드를 말할 때 올라간다
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, display: "flex", gap: V4.gap }}>
        {numbers.map((it, i) => {
          const big = i === 0;
          const h = state.highlight[i] ?? 0;
          const e = itemEnter(frame, i, enterStyle);
          const size = big ? 260 : 200;
          return (
            <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: big ? bigW : smallW, height: CONTENT_H, ...e }}>
              <div style={{ height: "100%", padding: big ? "56px 56px 48px" : "56px 48px 48px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                <div style={{ fontSize: 42, lineHeight: "56px", fontWeight: W.medium, color: textOn(h, V4.sub, "rgba(255, 255, 255, 0.88)"), ...TEXT }}>{it.caption}</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 16, whiteSpace: "nowrap" }}>
                  <CountNumber num={it.num} p={countP(i)} style={{ fontSize: size, lineHeight: `${Math.round(size * 0.92)}px`, fontWeight: W.light, letterSpacing: "-0.04em", color: textOn(h, big ? accent.main : V4.text) }} />
                  <span style={{ fontSize: big ? 64 : 56, fontWeight: W.medium, color: textOn(h) }}>{it.unit}</span>
                </div>
              </div>
            </V4Card>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
