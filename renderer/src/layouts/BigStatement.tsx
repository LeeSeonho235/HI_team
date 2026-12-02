import { AbsoluteFill, Audio, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { useTheme } from "../theme/ThemeContext";
import { cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { Placed } from "../placement";

import type { BigStatementProps } from "../types";

export type { BigStatementProps };

// 주색 전면 배경에 핵심 문장 하나를 크게. 제목은 위쪽 작은 라벨. 흐리게 할 다른 항목이 없으므로 e1 큐는
// 글자색 전환 + 약간의 확대 + 밑줄 선이 늘어나는 것으로 보인다. 글자 크기는 글자 수 단계 함수다 (측정 없음).
const FONT_BY_LENGTH: [number, number][] = [
  [12, 128], // 12자 이하
  [24, 96],
  [32, 84],
  [40, 76],
];
const MIN_FONT = 64; // 40자를 넘는 입력(계약 위반)도 넘치지 않게 줄이되 더 줄이지는 않는다
export const statementFontSize = (chars: number) => FONT_BY_LENGTH.find(([max]) => chars <= max)?.[1] ?? MIN_FONT;

const BAR_W = 14;
const LINE_IDLE = 160;
const LINE_ACTIVE = 560;
const HIGHLIGHT_SCALE = 1.03;

export const BigStatement = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: BigStatementProps) => {
  const { strong } = useTheme();
  const frame = useCurrentFrame();
  const state = cueState(frame, 1, validCues(cues, 1, durationInSeconds));
  const h = state.highlight[0];
  const text = bullets[0];
  const enter = fadeUp(frame, 14);
  const lineGrow = interpolate(frame, [30, 50], [0, LINE_IDLE], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ backgroundColor: strong.bg, fontFamily: FONT_FAMILY, padding: "120px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <Placed id="title" placement={placement}>
      <div data-slot="title" style={{ fontSize: 48, fontWeight: 400, letterSpacing: 2, color: strong.accent, wordBreak: "keep-all", ...fadeUp(frame, 0) }}>
        {title}
      </div>
      </Placed>
      <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center", minHeight: 0 }}>
        {/* 글상자: 막대 + 핵심 문장 + 밑줄을 한 덩어리로 */}
        <Placed id="body" placement={placement}>
        <div style={{ display: "flex", gap: 56, alignItems: "stretch", ...enter }}>
          <div style={{ width: BAR_W, borderRadius: BAR_W / 2, backgroundColor: strong.accent, flexShrink: 0 }} />
          <div data-slot="bullets.0"
            style={{
              minWidth: 0,
              fontSize: statementFontSize(text.length),
              fontWeight: 700,
              lineHeight: 1.35,
              color: interpolateColors(h, [0, 1], [strong.text, strong.accent]),
              wordBreak: "keep-all",
              overflowWrap: "anywhere",
              transform: `scale(${1 + (HIGHLIGHT_SCALE - 1) * h})`,
              transformOrigin: "left center",
            }}
          >
            {text}
          </div>
        </div>
        <div
          style={{
            marginTop: 56,
            marginLeft: BAR_W + 56,
            height: 12,
            width: lineGrow + (LINE_ACTIVE - LINE_IDLE) * h,
            borderRadius: 6,
            backgroundColor: strong.accent,
          }}
        />
        </Placed>
      </div>
    </AbsoluteFill>
  );
};
