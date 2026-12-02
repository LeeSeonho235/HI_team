import { AbsoluteFill, Audio, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon, isIconName } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { ExTitle, appearFrame, dimmed, progress, toneAt } from "./common";
import { Placed } from "../placement";
import { flowStep } from "./textBudget";

import { CARD, LIFT, liftShadow, boxCardStyle, exRootBg, isLayoutV3, enterV3 } from "./v3";
import type { ExplainFlowProps } from "../types";

export type { ExplainFlowProps };

// 설명형: 흐름. 단계 2~4개(e1..eN)가 왼쪽에서 오른쪽으로 화살표로 이어진다. 첫 단계는 자기 큐 시각에 나타나고,
// 다음 단계부터는 큐 시각에 앞 단계에서 오는 화살표가 그려지고(12프레임) 6프레임 뒤 단계가 나타난다. 단계마다 선 아이콘(선택).
// tones 가 warn 인 단계는 테두리, 들어오는 화살표, 아이콘(triangle-alert)이 빨강. 지금 말하는 단계는 글자가 포인트 색, 상자 아래 막대가 그려진다.
// 글자 크기는 textBudget.ts 의 flowStep: 48 -> 44 -> 40px, 2줄 안(단어 중간 끊김 없이), 장면 전체에 한 크기. 상자 높이는 가장 줄이 많은 단계에 맞춘다.
const CENTER_Y = Math.round((EX_BODY_TOP + EX.safeBottom) / 2); // 628
const BOX_W: Record<number, number> = { 2: 520, 3: 440, 4: 320 };
const GAP = 96; // 상자 사이 (화살표 64 + 양쪽 16)
const PAD_X = 28;
const PAD_Y = 32;
const ICON_GAP = 16;
const ARROW_GAP = 16;
const ARROW_HEAD = 16;
const BAR_H = 6;
const BAR_GAP = 16; // 상자 아래와 막대 사이
const ENTER_STAGGER = 15;
const ARROW_FRAMES = 12;
const STEP_DELAY = 6;

export const ExplainFlow = ({ title, label, bullets, icons, tones, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainFlowProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const step = flowStep(bullets);
  const boxW = BOX_W[n] ?? Math.floor((1600 - GAP * Math.max(n - 1, 0)) / Math.max(n, 1));
  const total = n * boxW + (n - 1) * GAP;
  const left = (i: number) => EX.padX + Math.round((1600 - total) / 2) + i * (boxW + GAP);
  const iconAt = (i: number) => (toneAt(tones, i) === "warn" ? "triangle-alert" : icons?.[i]);
  const iconRow = bullets.some((_, i) => isIconName(iconAt(i)));
  const boxH = 2 * (PAD_Y + EX.lineStroke) + (iconRow ? EX.iconBox + ICON_GAP : 0) + step.lines * step.lineH;
  const top = CENTER_Y - boxH / 2;
  const colorAt = (i: number) => (toneAt(tones, i) === "warn" ? EX.warn : theme.primary);
  const startAt = (i: number) => appearFrame(valid, i, 24 + i * ENTER_STAGGER);
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, top]}>
      <svg width={1920} height={1080} style={{ position: "absolute", left: 0, top: 0 }} fill="none">
        {bullets.map((_, i) => {
          if (i === 0) return null;
          const p = progress(frame, startAt(i), ARROW_FRAMES);
          if (p <= 0) return null;
          const x0 = left(i - 1) + boxW + ARROW_GAP;
          const x1 = left(i) - ARROW_GAP;
          return (
            <g key={i} stroke={colorAt(i)} strokeWidth={EX.lineStroke} strokeLinecap="round" strokeLinejoin="round" opacity={dimmed(state.dim[i])}>
              <path d={`M${x0} ${CENTER_Y}L${x1} ${CENTER_Y}`} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - p} />
              <path
                d={`M${x1 - ARROW_HEAD * 0.75} ${CENTER_Y - ARROW_HEAD}L${x1} ${CENTER_Y}L${x1 - ARROW_HEAD * 0.75} ${CENTER_Y + ARROW_HEAD}`}
                opacity={interpolate(p, [0.75, 1], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })}
              />
            </g>
          );
        })}
      </svg>
      {bullets.map((text, i) => {
        const enter = enterAt(frame, startAt(i) + (i === 0 ? 0 : STEP_DELAY));
        const h = state.highlight[i];
        const color = colorAt(i);
        return (
          <div
            key={i}
            style={{ position: "absolute", left: left(i), top, width: boxW, opacity: enter.opacity * dimmed(state.dim[i]), transform: v3 ? `${enter.transform} translateY(${(-LIFT * h).toFixed(3)}px)` : enter.transform }}
          >
            <div
              style={{
                boxSizing: "border-box",
                width: boxW,
                height: boxH,
                padding: `${PAD_Y}px ${PAD_X}px`,
                border: `${EX.lineStroke}px solid ${color}`,
                borderRadius: 24,
                // 버전 3: 같은 크기의 카드 (테두리 4 -> 2px, 줄어든 만큼 안쪽 여백에 더함)
                ...(v3 ? { ...boxCardStyle(color), boxShadow: boxCardStyle(color).boxShadow + liftShadow(h), padding: `${PAD_Y + EX.lineStroke - CARD.boxBorderW}px ${PAD_X + EX.lineStroke - CARD.boxBorderW}px` } : {}),
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: ICON_GAP,
              }}
            >
              {iconRow ? (
                <div style={{ width: EX.iconBox, height: EX.iconBox, flexShrink: 0 }}>
                  <Icon name={iconAt(i)} size={EX.iconBox} color={color} strokePx={EX.iconStrokePx} />
                </div>
              ) : null}
              <div data-slot={`bullets.${i}`}
                style={{
                  flex: 1,
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  textAlign: "center",
                  fontSize: step.size,
                  lineHeight: `${step.lineH}px`,
                  fontWeight: 700,
                  color: interpolateColors(h, [0, 1], [EX.text, color]),
                  wordBreak: "keep-all",
                  overflowWrap: "anywhere",
                }}
              >
                {text}
              </div>
            </div>
            <div
              style={{
                margin: `${BAR_GAP}px auto 0`,
                width: `${(h * 100).toFixed(3)}%`,
                height: BAR_H,
                borderRadius: BAR_H / 2,
                backgroundColor: color,
              }}
            />
          </div>
        );
      })}
      </Placed>
    </AbsoluteFill>
  );
};
