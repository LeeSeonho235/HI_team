import { useCurrentFrame } from "remotion";
import { TEXT, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4ListRedStep } from "../explainer/textBudget";

// 세로 목록 (강조 배경형): 바탕 전체 강조색 단색 + 왼쪽 강조선, 흰 글자, 항목 사이 흰색 28% 선, 번호 "01" 얇게.
// 지금 읽는 줄은 굵고 불투명하며 살짝 오른쪽으로 밀려 강조된다.
export const ListRed = ({ title, chip, bullets = [], tones, preview, cues, durationInSeconds, v4Theme, enterStyle = "left", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds, preview); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const fit = v4ListRedStep(bullets); // 넘치면 글자 한 단계씩 줄인다 (textBudget.ts)
  const rowH = Math.floor(CONTENT_H / Math.max(n, 1));
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: accent.main }}>
      {/* 넓은 면은 단색 + 왼쪽 얇은 강조선 (전면 그라데이션은 x264 에서 사선 띠가 보였다) */}
      <div style={{ position: "absolute", left: 0, top: 0, width: V4.edge, height: 1080, backgroundColor: accent.end }} />
      <V4Header chip={chip} title={title} onRed accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW }}>
        {bullets.map((text, i) => {
          const e = itemEnter(frame, i, enterStyle);
          const h = state.highlight[i];
          const op = 1 - 0.42 * state.dim[i];
          const nudge = h * 14;
          const transform = `${e.transform ? `${e.transform} ` : ""}translate3d(${nudge.toFixed(1)}px, 0, 0)`;
          return (
            <div key={i} style={{ position: "relative", height: rowH, display: "flex", alignItems: "center", gap: 48, opacity: e.opacity * op, transform }}>
              {i > 0 ? <div style={{ position: "absolute", left: 0, right: 0, top: 0, height: 2, backgroundColor: "rgba(255, 255, 255, 0.28)" }} /> : null}
              {isWarnAt(tones, i) ? (
                <div style={{ width: 110, flexShrink: 0 }}>
                  <WarnMark size={64} radius={20} icon={32} />
                </div>
              ) : (
                <div style={{ width: 110, flexShrink: 0, fontSize: 64, lineHeight: "64px", fontWeight: W.light, color: V4.white, letterSpacing: "-0.02em" }}>{nn(i)}</div>
              )}
              <div data-slot={`bullets.${i}`} style={{ flex: 1, fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: h > 0.5 ? W.bold : W.medium, color: V4.white, ...TEXT, opacity: revealAt(frame, starts[i]) }}>{text}</div>
            </div>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
