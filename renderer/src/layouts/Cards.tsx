import { AbsoluteFill, Audio, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { useTheme } from "../theme/ThemeContext";
import { IconSlot, dimmedOpacity, highlightShadow } from "../shapes";
import { cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { blockStyle } from "./density";
import { Placed } from "../placement";

import type { CardsProps } from "../types";

export type { CardsProps };

// 카드 2~4개: 2개는 2장(한 줄), 3개는 한 줄 3장, 4개는 2x2. 강조 카드는 악센트 테두리와 그림자, 나머지는 불투명도 바닥 0.6.
// 카드 왼쪽 위에 아이콘 자리(지금은 기하 도형).
const CONTENT_W = 1920 - 160 * 2;
const GRID_H = 480; // 카드 2~4개 모두 같은 높이: 제목과 합쳐 안전 영역 안에 그림자까지 들어간다
const GAP = 40;
const BORDER = 6;
const CARD_HIGHLIGHT_SCALE = 1.03;

const FONT_SIZE: Record<number, number> = { 2: 72, 3: 60, 4: 52 };

export const Cards = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: CardsProps) => {
  const theme = useTheme();
  const frame = useCurrentFrame();
  const n = bullets.length;
  const state = cueState(frame, n, validCues(cues, n, durationInSeconds));
  const cols = n === 3 ? 3 : 2;
  const rows = n === 4 ? 2 : 1;
  const wide = n === 4; // 2x2 는 카드가 낮아서 아이콘 옆에 글자를 놓는다

  return (
    <AbsoluteFill style={{ backgroundColor: theme.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={blockStyle}>
        <Placed id="title" placement={placement}>
        <div style={{ width: 120, height: 10, backgroundColor: theme.primary, marginBottom: 40 }} />
        <h1 data-slot="title" style={{ fontSize: 96, fontWeight: 700, color: theme.primary, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
        </Placed>
        <Placed id="body" placement={placement}>
        <div
          style={{
            marginTop: 40,
            width: CONTENT_W,
            height: GRID_H,
            display: "grid",
            gridTemplateColumns: `repeat(${cols}, 1fr)`,
            gridTemplateRows: `repeat(${rows}, 1fr)`,
            gap: GAP,
          }}
        >
          {bullets.map((text, i) => {
            const enter = fadeUp(frame, 20 + i * 10);
            const h = state.highlight[i];
            return (
              <div
                key={i}
                style={{
                  boxSizing: "border-box",
                  minWidth: 0,
                  padding: wide ? "0 40px" : 40,
                  borderRadius: 32,
                  border: `${BORDER}px solid ${interpolateColors(h, [0, 1], ["rgba(0,0,0,0)", theme.accent])}`,
                  backgroundColor: theme.secondary,
                  boxShadow: highlightShadow(theme.shadowRgb, h),
                  opacity: dimmedOpacity(enter.opacity, state.dim[i]),
                  transform: `${enter.transform} scale(${1 + (CARD_HIGHLIGHT_SCALE - 1) * h})`,
                  display: "flex",
                  flexDirection: wide ? "row" : "column",
                  alignItems: wide ? "center" : "flex-start",
                  gap: wide ? 32 : 32,
                }}
              >
                <IconSlot index={i} />
                <div data-slot={`bullets.${i}`}
                  style={{
                    fontSize: FONT_SIZE[n] ?? 44,
                    lineHeight: 1.3,
                    minWidth: 0,
                    color: interpolateColors(h, [0, 1], [theme.text, theme.accent]),
                    wordBreak: "keep-all",
                    overflowWrap: "anywhere",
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
