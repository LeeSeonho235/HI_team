import { AbsoluteFill, Audio, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { FPS } from "../theme/tokens";
import { useTheme } from "../theme/ThemeContext";
import { ArrowRight, NumberCircle, dimmedOpacity, highlightShadow } from "../shapes";
import { cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { blockStyle } from "./density";
import { Placed } from "../placement";

import type { StepsProps } from "../types";

export type { StepsProps };

// 가로 번호 카드 2~4개 + 화살표. 연한 색 띠가 카드 줄 뒤에 전폭으로 깔린다.
// 강조 중인 카드는 악센트 채움·그림자·확대, 큐가 한 번이라도 시작된 단계(지나간 단계)는 악센트 외곽선을 유지한다.
const CONTENT_W = 1920 - 160 * 2;
const GAP = 100; // 카드 사이 (화살표가 들어간다)
const CARD_H = 440;
const BAND_H = CARD_H + 100;
const CARD_BORDER = 6;
const STEP_HIGHLIGHT_SCALE = 1.05;

export const Steps = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: StepsProps) => {
  const theme = useTheme();
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const started = valid.filter((c) => c.t * FPS <= frame);
  const current = started.length > 0 ? started[started.length - 1].target : null;
  const cardW = Math.floor((CONTENT_W - (n - 1) * GAP) / n);
  const fontSize = n === 4 ? 44 : n === 3 ? 56 : 64;

  return (
    <AbsoluteFill style={{ backgroundColor: theme.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={blockStyle}>
        <Placed id="title" placement={placement}>
        <div style={{ width: 120, height: 10, backgroundColor: theme.primary, marginBottom: 40 }} />
        <h1 data-slot="title" style={{ fontSize: 96, fontWeight: 700, color: theme.primary, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
        </Placed>
        <div
          style={{
            margin: "60px -160px 0",
            padding: "0 160px",
            height: BAND_H,
            backgroundColor: theme.secondary,
            display: "flex",
            alignItems: "center",
          }}
        >
          {/* 글상자: 띠(배경)는 그대로 두고 띠 안의 카드·화살표 줄만 옮긴다 */}
          <Placed id="body" placement={placement} style={{ display: "flex", alignItems: "center" }}>
          {bullets.map((text, i) => {
            const enter = fadeUp(frame, 20 + i * 10);
            const h = state.highlight[i];
            const id = `e${i + 1}`;
            const passed = started.some((c) => c.target === id) && current !== id; // 큐가 시작된 뒤 다른 단계로 넘어감
            const ring = Math.max(h, passed ? 1 : 0);
            return (
              <div key={i} style={{ display: "flex", alignItems: "center" }}>
                {i > 0 ? (
                  <div style={{ width: GAP, display: "flex", justifyContent: "center", opacity: enter.opacity }}>
                    <ArrowRight />
                  </div>
                ) : null}
                <div
                  style={{
                    boxSizing: "border-box",
                    width: cardW,
                    height: CARD_H,
                    padding: 32,
                    borderRadius: 32,
                    border: `${CARD_BORDER}px solid ${interpolateColors(ring, [0, 1], [theme.border, theme.accent])}`,
                    backgroundColor: interpolateColors(h, [0, 1], [theme.bg, theme.secondary]),
                    boxShadow: highlightShadow(theme.shadowRgb, h),
                    opacity: dimmedOpacity(enter.opacity, state.dim[i]),
                    transform: `${enter.transform} scale(${1 + (STEP_HIGHLIGHT_SCALE - 1) * h})`,
                    display: "flex",
                    flexDirection: "column",
                    gap: 24,
                  }}
                >
                  <NumberCircle n={i + 1} />
                  <div data-slot={`bullets.${i}`}
                    style={{
                      fontSize,
                      lineHeight: 1.3,
                      color: interpolateColors(h, [0, 1], [theme.text, theme.accent]),
                      wordBreak: "keep-all",
                      overflowWrap: "anywhere",
                    }}
                  >
                    {text}
                  </div>
                </div>
              </div>
            );
          })}
          </Placed>
        </div>
      </div>
    </AbsoluteFill>
  );
};
