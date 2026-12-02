import { AbsoluteFill, Audio, interpolate, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { BodyV2, ExTitle, MarkedText, appearFrame, dimmed, isLayoutV2, progress } from "./common";
import { Placed } from "../placement";
import { TEXT_W, calloutBadgeStep, calloutStep, validMark } from "./textBudget";

import { CARD, COUNT, V3Text, boxCardStyle, exRootBg, highlightColors, isLayoutV3, enterV3 } from "./v3";
import type { ExplainCalloutProps } from "../types";

export type { ExplainCalloutProps };

// 설명형: 강조. 테두리 상자 안 첫 줄에 아이콘과 큰 강조 라벨(badge, 마커 없음), 그 아래 문장 1~2개(e1..eN)가 자기 큐 시각에 나타나고
// 8프레임 뒤 핵심어(marks)에 밑줄이 그려진다. tone 은 장면 단위: "warn" 이면 테두리·아이콘(triangle-alert)·라벨·밑줄이 빨강, "info"(기본)면 포인트 색과 info 아이콘.
// 글자 크기는 textBudget.ts: 라벨 80 -> 72 -> 64px 한 줄(calloutBadgeStep), 문장 56 -> 48px 문장당 2줄·합계 4줄(calloutStep, 넘으면 40px).
const PAD = 40; // 안쪽 여백 (테두리 안쪽과 내용 사이)
const ICON = 80;
const ICON_GAP = 28;
const BADGE_GAP = 36; // 라벨 줄과 첫 문장 사이
const ROW_GAP = 28; // 문장 사이
const ENTER_STAGGER = 15;
const UNDERLINE_DELAY = 8;
const UNDERLINE_FRAMES = 12;

export const ExplainCallout = ({ title, label: sectionLabel, badge, bullets, marks, tone, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainCalloutProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const warn = tone === "warn";
  const color = warn ? EX.warn : theme.primary;
  const label = typeof badge === "string" ? badge : "";
  const badgeStep = calloutBadgeStep(label);
  const body = calloutStep(bullets, marks);
  const rowH = Math.max(ICON, badgeStep.lines * badgeStep.lineH); // 넘는 라벨(계약 위반)은 줄 수만큼 높인다
  const boxEnter = enterAt(frame, 6);
  const iconScale = interpolate(frame, [6, 18], [0.6, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  // 테두리 상자 (버전 1: EX_BODY_TOP 에 붙임, 버전 2: BodyV2 가 세로 자리를 정함). 속성 순서는 예전 인라인 스타일과 같다
  const boxStyle = { boxSizing: "border-box", width: 1600, padding: PAD, border: `${EX.lineStroke}px solid ${color}`, borderRadius: 24, ...boxEnter } as const;
  // 버전 3: 같은 크기의 카드 (테두리 4 -> 2px, 줄어든 만큼 안쪽 여백에 더해 글 자리가 같다) + 왼쪽 색 띠 8px (absolute)
  const boxStyleV3 = { ...boxStyle, ...boxCardStyle(color), padding: PAD + EX.lineStroke - CARD.boxBorderW, position: "relative", overflow: "hidden" } as const;
  const accent = v3 ? <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: 8, backgroundColor: color }} /> : null;
  const inner = (
    <>
      {accent}
      <div style={{ display: "flex", alignItems: "center", gap: ICON_GAP, height: rowH }}>
        <div style={{ width: ICON, height: ICON, flexShrink: 0, transform: `scale(${iconScale.toFixed(4)})` }}>
          <Icon name={warn ? "triangle-alert" : "info"} size={ICON} color={color} strokePx={EX.iconStrokePx} />
        </div>
        <div data-slot="badge"
          style={{
            width: TEXT_W.badge,
            fontSize: badgeStep.size,
            lineHeight: `${badgeStep.lineH}px`,
            fontWeight: 700,
            color,
            wordBreak: "keep-all",
            overflowWrap: "anywhere",
          }}
        >
          {label}
        </div>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: ROW_GAP, marginTop: BADGE_GAP, paddingLeft: ICON + ICON_GAP }}>
        {bullets.map((text, i) => {
          const start = appearFrame(valid, i, 24 + i * ENTER_STAGGER);
          const enter = enterAt(frame, start);
          return (
            <div data-slot={`bullets.${i}`}
              key={i}
              style={{
                width: TEXT_W.callout,
                fontSize: body.size,
                lineHeight: `${body.lineH}px`,
                color: EX.text,
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
                opacity: enter.opacity * dimmed(state.dim[i]),
                transform: enter.transform,
              }}
            >
              {v3 ? (
                <V3Text text={text} mark={validMark(text, marks?.[i])} markP={progress(frame, start + UNDERLINE_DELAY, UNDERLINE_FRAMES)} color={color} highlight={highlightColors(color)} numberColor={color} countP={progress(frame, start, COUNT.frames)} />
              ) : (
                <MarkedText text={text} mark={validMark(text, marks?.[i])} p={progress(frame, start + UNDERLINE_DELAY, UNDERLINE_FRAMES)} color={color} />
              )}
            </div>
          );
        })}
      </div>
    </>
  );
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={sectionLabel} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, EX_BODY_TOP]}>
      {isLayoutV2(layoutVersion) ? (
        <BodyV2 style={v3 ? boxStyleV3 : boxStyle}>{inner}</BodyV2>
      ) : (
        <div style={{ position: "absolute", left: EX.padX, top: EX_BODY_TOP, ...boxStyle }}>{inner}</div>
      )}
      </Placed>
    </AbsoluteFill>
  );
};
