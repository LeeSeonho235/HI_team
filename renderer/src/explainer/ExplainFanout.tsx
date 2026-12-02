import { AbsoluteFill, Audio, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon, isIconName } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { ExTitle, MarkedText, appearFrame, dimmed, progress, toneAt } from "./common";
import { Placed } from "../placement";
import { STEPS, TEXT_W, hubStep, itemStep } from "./textBudget";

import { CARD, COUNT, LIFT, liftShadow, V3Text, boxCardStyle, cardStyle, exRootBg, highlightColors, isLayoutV3, enterV3 } from "./v3";
import type { ExplainFanoutProps } from "../types";

export type { ExplainFanoutProps };

// 설명형: 왼쪽 중심 개념(hub, 마커 없음) 하나에서 오른쪽 항목 2~4개(e1..eN)로 화살표가 뻗는다.
// 항목 i 는 자기 큐 시각에 화살표가 그려지고(12프레임) 6프레임 뒤 항목이 나타난다. 지금 말하는 항목은 포인트 색 + 밑줄.
// tones 가 warn 인 항목은 화살표와 아이콘이 빨강. 글자 크기는 textBudget.ts 의 단계 함수:
// 중심 개념 56 -> 48 -> 42px(2줄 안, 단어 중간 끊김 없이), 항목 48 -> 44 -> 40px(장면의 모든 항목이 한 줄). 중심 상자 높이는 줄 수에 따라 늘어난다.
const CENTER_Y = Math.round((EX_BODY_TOP + EX.safeBottom) / 2); // 628: 본문 영역의 세로 중앙
const HUB_PAD_X = 28; // 안쪽 여백 최소 28 (좌우)
const HUB_PAD_Y = 40;
const HUB_W = TEXT_W.hub + 2 * (HUB_PAD_X + EX.lineStroke); // 520
const ITEM_RIGHT_GAP = 40; // 글 끝과 안전 영역 오른쪽 끝 사이
const ITEM_W = EX.iconBox + EX.iconGap + TEXT_W.item + ITEM_RIGHT_GAP; // 716
const ITEM_X = EX.padX + 1600 - ITEM_W; // 1044
const ROW_H = STEPS.item[0].lineH;
const ARROW_GAP = 24; // 화살표 끝과 상자·항목 사이
const ARROW_HEAD = 16;
const ROW_SPACING: Record<number, number> = { 2: 220, 3: 180, 4: 150 };
const ENTER_STAGGER = 15;
const ARROW_FRAMES = 12;
const ITEM_DELAY = 6;
// 버전 3 항목 카드: 항목 줄(아이콘 + 글) 바깥으로 왼쪽 20·위아래 10, 오른쪽은 항목 칸 끝(x 1760, 글 끝 뒤 여백 40 안). 4개면 아래 끝 898
const ITEM_CARD_X = 20;
const ITEM_CARD_Y = 10;

export const ExplainFanout = ({ title, label, hub, bullets, icons, tones, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainFanoutProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const spacing = ROW_SPACING[n] ?? 150;
  const rowY = (i: number) => CENTER_Y + (i - (n - 1) / 2) * spacing;
  const item = itemStep(bullets);
  const hubFont = hubStep(hub);
  const hubH = 2 * (HUB_PAD_Y + EX.lineStroke) + hubFont.lines * hubFont.lineH;
  const iconAt = (i: number) => (toneAt(tones, i) === "warn" ? "triangle-alert" : icons?.[i]);
  const iconColumn = bullets.some((_, i) => isIconName(iconAt(i)));
  const x0 = EX.padX + HUB_W + ARROW_GAP;
  const x1 = ITEM_X - ARROW_GAP - (v3 ? ITEM_CARD_X : 0); // 버전 3 은 항목 카드 왼쪽 끝 앞에서 멈춘다
  const hubEnter = enterAt(frame, 6);
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, Math.min(CENTER_Y - hubH / 2, rowY(0) - ROW_H / 2 - (v3 ? ITEM_CARD_Y : 0))]}>
      <div data-slot="hub"
        style={{
          position: "absolute",
          left: EX.padX,
          top: CENTER_Y - hubH / 2,
          boxSizing: "border-box",
          width: HUB_W,
          height: hubH,
          padding: `0 ${HUB_PAD_X}px`,
          border: `${EX.lineStroke}px solid ${theme.primary}`,
          borderRadius: 24,
          ...(v3 ? { ...boxCardStyle(theme.primary), padding: `0 ${HUB_PAD_X + EX.lineStroke - CARD.boxBorderW}px` } : {}),
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          textAlign: "center",
          fontSize: hubFont.size,
          lineHeight: `${hubFont.lineH}px`,
          fontWeight: 700,
          color: theme.primary,
          wordBreak: "keep-all",
          overflowWrap: "anywhere",
          ...hubEnter,
        }}
      >
        {hub}
      </div>
      <svg width={1920} height={1080} style={{ position: "absolute", left: 0, top: 0 }} fill="none">
        {bullets.map((_, i) => {
          const start = appearFrame(valid, i, 24 + i * ENTER_STAGGER);
          const p = progress(frame, start, ARROW_FRAMES);
          if (p <= 0) return null;
          const y = rowY(i);
          const color = toneAt(tones, i) === "warn" ? EX.warn : theme.primary;
          const bend = (x1 - x0) * 0.45;
          return (
            <g key={i} stroke={color} strokeWidth={EX.lineStroke} strokeLinecap="round" strokeLinejoin="round" opacity={dimmed(state.dim[i])}>
              <path d={`M${x0} ${CENTER_Y} C${x0 + bend} ${CENTER_Y} ${x1 - bend} ${y} ${x1} ${y}`} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - p} />
              <path
                d={`M${x1 - ARROW_HEAD} ${y - ARROW_HEAD * 0.75}L${x1} ${y}L${x1 - ARROW_HEAD} ${y + ARROW_HEAD * 0.75}`}
                opacity={interpolate(p, [0.75, 1], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })}
              />
            </g>
          );
        })}
      </svg>
      {bullets.map((text, i) => {
        const start = appearFrame(valid, i, 24 + i * ENTER_STAGGER);
        const enter = enterAt(frame, start + ITEM_DELAY);
        const h = state.highlight[i];
        const color = toneAt(tones, i) === "warn" ? EX.warn : theme.primary;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: ITEM_X,
              top: rowY(i) - ROW_H / 2,
              width: ITEM_W,
              height: ROW_H,
              display: "flex",
              alignItems: "center",
              gap: EX.iconGap,
              opacity: enter.opacity * dimmed(state.dim[i]),
              transform: enter.transform,
              ...(v3 ? { isolation: "isolate", transform: `${enter.transform} translateY(${(-LIFT * h).toFixed(3)}px)` } : {}),
            }}
          >
            {v3 ? <div style={{ ...cardStyle(), boxShadow: cardStyle().boxShadow + liftShadow(h), position: "absolute", zIndex: -1, left: -ITEM_CARD_X, top: -ITEM_CARD_Y, width: ITEM_W + ITEM_CARD_X, height: ROW_H + 2 * ITEM_CARD_Y }} /> : null}
            {iconColumn ? (
              <div style={{ width: EX.iconBox, flexShrink: 0 }}>
                <Icon name={iconAt(i)} size={EX.iconBox} color={color} strokePx={EX.iconStrokePx} />
              </div>
            ) : null}
            <div data-slot={`bullets.${i}`}
              style={{
                minWidth: 0,
                fontSize: item.size,
                lineHeight: `${ROW_H}px`,
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
              }}
            >
              {v3 ? (
                <V3Text
                  text={text}
                  mark={text}
                  markP={h}
                  color={color}
                  highlight={((hc) => ({ fill: hc.fill, text: interpolateColors(h, [0, 1], [EX.text, hc.text]) }))(highlightColors(color))}
                  numberColor={color}
                  countP={progress(frame, start + ITEM_DELAY, COUNT.frames)}
                />
              ) : (
                <MarkedText text={text} mark={text} p={h} color={interpolateColors(h, [0, 1], [EX.text, color])} />
              )}
            </div>
          </div>
        );
      })}
      </Placed>
    </AbsoluteFill>
  );
};
