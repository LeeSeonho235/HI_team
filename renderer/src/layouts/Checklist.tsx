import { AbsoluteFill, Audio, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { FPS } from "../theme/tokens";
import { useTheme } from "../theme/ThemeContext";
import { CARD_DIM_OPACITY, CheckBox } from "../shapes";
import { CUE_TRANSITION_FRAMES, cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { blockStyle } from "./density";
import { Placed } from "../placement";

import type { ChecklistProps } from "../types";

export type { ChecklistProps };

// 체크박스 줄 2~4개. 큐가 시작되면 그 줄의 칸이 채워지고 체크가 그려지며, 체크는 그 뒤로 유지된다 (지나간 항목).
// 지금 강조 중인 줄은 글자가 악센트 색으로 커지고, 체크가 끝난 줄은 조금만(0.8), 아직 안 온 줄은 더(0.6) 흐려진다. 글자 크기는 글자 수 단계 함수다 (24자 이내 한 줄이 기준).
const CONTENT_W = 1920 - 160 * 2;
const BOX = 76;
const GAP = 48;
const ROW_H: Record<number, number> = { 2: 200, 3: 180, 4: 140 }; // 항목이 적을수록 줄을 높이고 글자를 키운다
const HIGHLIGHT_SCALE = 1.03;
const DONE_DIM_OPACITY = 0.8; // 체크가 끝난 줄이 흐려졌을 때의 불투명도 바닥 (읽을 수 있어야 한다)
const FONT_BY_COUNT: Record<number, number> = { 2: 76, 3: 70, 4: 64 }; // 12자 이하일 때. 13~18자는 4px 작게, 19자 이상은 56 (24자 한 줄 기준)
export const itemFontSize = (chars: number, count = 4) => {
  const base = FONT_BY_COUNT[count] ?? 64;
  return chars <= 12 ? base : chars <= 18 ? base - 4 : 56;
};
const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

export const Checklist = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: ChecklistProps) => {
  const theme = useTheme();
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  return (
    <AbsoluteFill style={{ backgroundColor: theme.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={blockStyle}>
        {/* 제목 위 막대는 감싸지 않고 제자리에 둔다: 항목 3~4개면 내용이 안전 영역보다 조금 커서 막대가 줄어 사라지는데,
            감싸면 막대가 줄지 않아 안 옮긴 장면도 모습이 달라진다. 그래서 화면 배치의 "제목"은 제목 글만 옮긴다 */}
        <div style={{ width: 120, height: 10, backgroundColor: theme.primary, marginBottom: 40 }} />
        <Placed id="title" placement={placement}>
        <h1 data-slot="title" style={{ fontSize: 96, fontWeight: 700, color: theme.primary, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
        </Placed>
        <Placed id="body" placement={placement}>
        <div style={{ marginTop: 60, width: CONTENT_W }}>
          {bullets.map((text, i) => {
            const enter = fadeUp(frame, 20 + i * 10);
            const h = state.highlight[i];
            const first = valid.find((c) => c.target === `e${i + 1}`); // 이 항목의 첫 큐 (시각순)
            const tick = first ? clamp01((frame - first.t * FPS) / CUE_TRANSITION_FRAMES) : 0;
            return (
              <div
                key={i}
                style={{
                  boxSizing: "border-box",
                  height: ROW_H[n] ?? 140,
                  display: "flex",
                  alignItems: "center",
                  gap: GAP,
                  borderBottom: i < n - 1 ? `3px solid ${theme.border}` : "none",
                  opacity: enter.opacity * (1 - (1 - (tick > 0 ? DONE_DIM_OPACITY : CARD_DIM_OPACITY)) * state.dim[i]),
                  transform: enter.transform,
                }}
              >
                <CheckBox progress={tick} size={BOX} />
                <div data-slot={`bullets.${i}`}
                  style={{
                    minWidth: 0,
                    fontSize: itemFontSize(text.length, n),
                    lineHeight: 1.3,
                    color: interpolateColors(h, [0, 1], [theme.text, theme.accent]),
                    wordBreak: "keep-all",
                    overflowWrap: "anywhere",
                    transform: `scale(${1 + (HIGHLIGHT_SCALE - 1) * h})`,
                    transformOrigin: "left center",
                  }}
                >
                  {text}
                </div>
              </div>
            );
          })}
        </div>
        </Placed>
      </div>
    </AbsoluteFill>
  );
};
