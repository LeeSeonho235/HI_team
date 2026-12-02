import { AbsoluteFill, Audio, interpolate, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { useTheme } from "../theme/ThemeContext";
import { fadeUp, resolveAudio } from "./TitleBullets";
import { Placed } from "../placement";

import type { SectionTitleProps } from "../types";

export type { SectionTitleProps };

// 어두운 배경에 큰 제목 + 악센트 선. label 이 있을 때만 위에 작게 표시한다. 강조 항목(마커)은 없고 cues 는 무시한다.
export const SectionTitle = ({ title, label, audioSrc, placement }: SectionTitleProps) => {
  const { dark } = useTheme();
  const frame = useCurrentFrame();
  const lineW = interpolate(frame, [18, 38], [0, 200], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ backgroundColor: dark.bg, fontFamily: FONT_FAMILY, padding: "0 160px", justifyContent: "center" }}>
      <Audio src={resolveAudio(audioSrc)} />
      {/* 제목: 라벨 + 큰 제목 + 선을 한 덩어리로 (글상자 없음) */}
      <Placed id="title" placement={placement}>
      {label ? (
        <div style={{ fontSize: 44, fontWeight: 400, letterSpacing: 4, color: dark.accent, marginBottom: 40, ...fadeUp(frame, 0) }}>
          {label}
        </div>
      ) : null}
      <h1 data-slot="title"
        style={{
          fontSize: 136,
          fontWeight: 700,
          lineHeight: 1.2,
          color: dark.text,
          margin: 0,
          wordBreak: "keep-all",
          ...fadeUp(frame, 8),
        }}
      >
        {title}
      </h1>
      <div style={{ width: lineW, height: 12, backgroundColor: dark.accent, marginTop: 56 }} />
      </Placed>
    </AbsoluteFill>
  );
};
