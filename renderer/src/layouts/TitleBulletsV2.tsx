import { AbsoluteFill, Audio, interpolateColors, useCurrentFrame } from "remotion";
import { useTheme } from "../theme/ThemeContext";
import { FONT_FAMILY } from "../theme/fonts";
import { DIM_OPACITY, HIGHLIGHT_SCALE, cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { blockStyle } from "./density";
import { Placed } from "../placement";

import type { TitleBulletsProps } from "../types";

// Scene 의 title_bullets 용 새 레이아웃. TitleBullets(컴포지션 ID 용 레거시)와 같은 제목·cue·강조 동작이고,
// 블록을 안전 영역 안에서 수직 중앙에 두며 글자와 간격이 항목 수가 적을수록 커진다 (15자 이내 한 줄 기준).
// 항목 수 -> 글자 크기, 항목 사이 간격. 글자가 18자를 넘는 계약 위반 입력은 한 줄에 들어가게 56px 로 줄인다.
const FONT_BY_COUNT: Record<number, number> = { 1: 88, 2: 80, 3: 72, 4: 64 };
const GAP_BY_COUNT: Record<number, number> = { 1: 0, 2: 72, 3: 56, 4: 44 };
const LONG_FONT = 56;
const LIST_MARGIN_TOP = 64;
export const bulletFontSize = (count: number, longest: number) => (longest > 18 ? LONG_FONT : (FONT_BY_COUNT[count] ?? 64));

export const TitleBulletsV2 = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: TitleBulletsProps) => {
  const theme = useTheme();
  const frame = useCurrentFrame();
  const n = bullets.length;
  const state = cueState(frame, n, validCues(cues, n, durationInSeconds));
  const fontSize = bulletFontSize(n, Math.max(...bullets.map((b) => b.length), 0));
  return (
    <AbsoluteFill style={{ backgroundColor: theme.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={blockStyle}>
        <Placed id="title" placement={placement}>
        <div style={{ width: 120, height: 10, backgroundColor: theme.accent, marginBottom: 40 }} />
        <h1 data-slot="title" style={{ fontSize: 96, fontWeight: 700, color: theme.accent, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
        </Placed>
        <Placed id="body" placement={placement}>
        <ul style={{ listStyle: "none", padding: 0, margin: `${LIST_MARGIN_TOP}px 0 0`, display: "flex", flexDirection: "column", gap: GAP_BY_COUNT[n] ?? 44 }}>
          {bullets.map((text, i) => {
            const enter = fadeUp(frame, 20 + i * 15);
            const h = state.highlight[i];
            const opacity = enter.opacity * (1 - (1 - DIM_OPACITY) * state.dim[i]);
            const scale = 1 + (HIGHLIGHT_SCALE - 1) * h;
            return (
              <li
                key={i}
                style={{
                  fontSize,
                  lineHeight: 1.3,
                  fontWeight: 400,
                  color: interpolateColors(h, [0, 1], [theme.text, theme.accent]),
                  opacity,
                  transform: `${enter.transform} scale(${scale})`,
                  transformOrigin: "left center",
                }}
              >
                <span style={{ color: theme.accent, marginRight: 24 }}>●</span>
                <span data-slot={`bullets.${i}`}>{text}</span>
              </li>
            );
          })}
        </ul>
        </Placed>
      </div>
    </AbsoluteFill>
  );
};
