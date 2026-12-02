import { AbsoluteFill, Audio, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { useTheme } from "../theme/ThemeContext";
import { dimmedOpacity } from "../shapes";
import { cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { Placed } from "../placement";

import type { DefinitionProps } from "../types";

export type { DefinitionProps };

// 화면을 세로로 가른다: 왼쪽 연한 패널에 용어(e1), 오른쪽에 제목(작게)과 정의 문장(e2). 글자 크기는 글자 수 단계 함수다.
// e1 큐: 왼쪽 패널이 주색으로 차오르고 용어가 흰색으로 커진다. e2 큐: 정의 문장 왼쪽 선과 글자가 악센트가 된다. 다른 쪽은 흐려진다.
const LEFT_W = 700;
const RIGHT_PAD = 120;
const step = (steps: [number, number][], min: number) => (chars: number) => steps.find(([max]) => chars <= max)?.[1] ?? min;
export const termFontSize = step([[5, 112], [8, 96], [11, 80]], 68); // 15자 이내가 기준
export const definitionFontSize = step([[20, 68], [32, 60]], 52); // 45자 이내가 기준
export const titleFontSize = step([[12, 72], [24, 60]], 48);
const TERM_SCALE = 1.06;
const DEF_SCALE = 1.03;

export const Definition = ({ title, bullets, audioSrc, durationInSeconds, cues, placement }: DefinitionProps) => {
  const theme = useTheme();
  const frame = useCurrentFrame();
  const state = cueState(frame, 2, validCues(cues, 2, durationInSeconds));
  const [term, definition] = bullets;
  const enterTerm = fadeUp(frame, 6);
  const enterDef = fadeUp(frame, 26);
  const hT = state.highlight[0];
  const hD = state.highlight[1];
  return (
    <AbsoluteFill style={{ backgroundColor: theme.bg, fontFamily: FONT_FAMILY, flexDirection: "row" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div
        style={{
          boxSizing: "border-box",
          width: LEFT_W,
          backgroundColor: interpolateColors(hT, [0, 1], [theme.secondary, theme.primary]),
          padding: "0 80px",
          display: "flex",
          alignItems: "center",
          flexShrink: 0,
        }}
      >
        <div data-slot="bullets.0"
          style={{
            minWidth: 0,
            fontSize: termFontSize(term.length),
            fontWeight: 700,
            lineHeight: 1.25,
            color: interpolateColors(hT, [0, 1], [theme.primary, theme.bg]),
            wordBreak: "keep-all",
            overflowWrap: "anywhere",
            opacity: dimmedOpacity(enterTerm.opacity, state.dim[0]),
            transform: `${enterTerm.transform} scale(${1 + (TERM_SCALE - 1) * hT})`,
            transformOrigin: "left center",
          }}
        >
          {term}
        </div>
      </div>
      <div style={{ width: 14, backgroundColor: theme.primary, flexShrink: 0 }} />
      <div
        style={{
          boxSizing: "border-box",
          flex: 1,
          minWidth: 0,
          padding: `120px ${RIGHT_PAD}px 120px ${RIGHT_PAD - 14}px`,
          display: "flex",
          flexDirection: "column",
        }}
      >
        <Placed id="title" placement={placement}>
        <div style={{ width: 120, height: 10, backgroundColor: theme.primary, marginBottom: 32 }} />
        <h1 data-slot="title"
          style={{
            fontSize: titleFontSize(title.length),
            fontWeight: 700,
            lineHeight: 1.2,
            color: theme.primary,
            margin: 0,
            wordBreak: "keep-all",
            ...fadeUp(frame, 0),
          }}
        >
          {title}
        </h1>
        </Placed>
        <div style={{ flex: 1, display: "flex", alignItems: "center", minHeight: 0 }}>
          {/* 글상자: 오른쪽 정의 글 묶음만 (왼쪽 용어 칸은 화면 높이 전체 배경이라 고정) */}
          <Placed id="body" placement={placement}>
          <div
            style={{
              display: "flex",
              gap: 40,
              alignItems: "stretch",
              opacity: dimmedOpacity(enterDef.opacity, state.dim[1]),
              transform: `${enterDef.transform} scale(${1 + (DEF_SCALE - 1) * hD})`,
              transformOrigin: "left center",
            }}
          >
            <div
              style={{
                width: 10,
                borderRadius: 5,
                flexShrink: 0,
                backgroundColor: interpolateColors(hD, [0, 1], [theme.border, theme.accent]),
              }}
            />
            <div data-slot="bullets.1"
              style={{
                minWidth: 0,
                fontSize: definitionFontSize(definition.length),
                lineHeight: 1.4,
                color: interpolateColors(hD, [0, 1], [theme.text, theme.accent]),
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
              }}
            >
              {definition}
            </div>
          </div>
          </Placed>
        </div>
      </div>
    </AbsoluteFill>
  );
};
