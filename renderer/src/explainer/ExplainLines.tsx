import { AbsoluteFill, Audio, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon, isIconName } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { BodyV2, ExTitle, MarkedText, appearFrame, dimmed, isLayoutV2, progress, toneAt } from "./common";
import { Placed } from "../placement";
import { TEXT_W, linesStep, validMark } from "./textBudget";
import { EX_CONTENT_BOTTOM } from "./common";

import { COUNT, ListCard, ListRowBack, V3Text, exRootBg, highlightColors, isLayoutV3, listCardGeometry, enterV3 } from "./v3";
import type { ExplainLinesProps } from "../types";

export type { ExplainLinesProps };

// 설명형: 짧은 문장 1~4개가 말하는 순서대로(자기 큐 e{i+1} 시각에) 하나씩 나타나고, 문장 옆에 선 아이콘(선택).
// 큐가 시작되면 그 문장의 핵심어(marks)에 밑줄이 그려지고 남는다. tones 가 warn 인 문장은 경고 아이콘과 밑줄이 빨강.
// preview(목차 미리 보기 도입)면 문장은 큐와 상관없이 처음부터 차례로 나타나고(숫자 카운트업도 함께), 밑줄·강조는 그대로 큐를 따른다.
// 글자 크기는 textBudget.ts 의 linesStep (지금은 48px 한 단계, 계약: 문장당 2줄, 합계 6줄).
// 넘는 입력(계약 위반)은 40px 로 줄여 덜 넘치게만 한다.
const ROW_GAP = 48;
const ENTER_STAGGER = 15; // 큐가 없을 때 예비 등장 간격
const UNDERLINE_DELAY = 8;
const UNDERLINE_FRAMES = 12;

export const ExplainLines = ({ title, label, bullets, icons, marks, tones, preview, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainLinesProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const { size: fontSize, lineH, lines: lineCounts } = linesStep(bullets, marks);
  // 버전 3 목록 카드: 위아래 안쪽 여백·문장 간격 (지금 간격 ROW_GAP 이 최소)
  const card = v3 ? listCardGeometry(lineCounts, lineH, ROW_GAP, EX_CONTENT_BOTTOM - EX_BODY_TOP) : null;
  const iconAt = (i: number) => (toneAt(tones, i) === "warn" ? "triangle-alert" : icons?.[i]);
  const iconColumn = bullets.some((_, i) => isIconName(iconAt(i))); // 하나라도 있으면 열을 두어 글 시작 위치를 맞춘다
  const rows = (
    <>
      {bullets.map((text, i) => {
        const start = appearFrame(valid, i, 20 + i * ENTER_STAGGER); // 내레이션 시각 (밑줄·강조)
        const shown = preview ? 20 + i * ENTER_STAGGER : start; // 나타나는 시각
        const enter = enterAt(frame, shown);
        const color = toneAt(tones, i) === "warn" ? EX.warn : theme.primary;
        return (
          <div
            key={i}
            style={{ display: "flex", alignItems: "flex-start", gap: EX.iconGap, opacity: enter.opacity * dimmed(state.dim[i]), transform: enter.transform, ...(card ? { position: "relative", isolation: "isolate" } : {}) }}
          >
            {card ? <ListRowBack i={i} n={n} pad={card.pad} gap={card.gap} h={state.highlight[i]} color={color} /> : null}
            {iconColumn ? (
              <div style={{ width: EX.iconBox, height: lineH, display: "flex", alignItems: "center", flexShrink: 0 }}>
                <Icon name={iconAt(i)} size={EX.iconBox} color={color} strokePx={EX.iconStrokePx} />
              </div>
            ) : null}
            <div data-slot={`bullets.${i}`}
              style={{
                width: TEXT_W.lines,
                fontSize,
                lineHeight: `${lineH}px`,
                color: EX.text,
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
              }}
            >
              {v3 ? (
                <V3Text text={text} mark={validMark(text, marks?.[i])} markP={progress(frame, start + UNDERLINE_DELAY, UNDERLINE_FRAMES)} color={color} highlight={highlightColors(color)} numberColor={color} countP={progress(frame, shown, COUNT.frames)} />
              ) : (
                <MarkedText text={text} mark={validMark(text, marks?.[i])} p={progress(frame, start + UNDERLINE_DELAY, UNDERLINE_FRAMES)} color={color} />
              )}
            </div>
          </div>
        );
      })}
    </>
  );
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, EX_BODY_TOP]}>
      {card ? (
        <ListCard pad={card.pad} gap={card.gap}>{rows}</ListCard>
      ) : isLayoutV2(layoutVersion) ? (
        <BodyV2 style={{ display: "flex", flexDirection: "column", gap: ROW_GAP }}>{rows}</BodyV2>
      ) : (
        <div style={{ position: "absolute", top: EX_BODY_TOP, left: EX.padX, display: "flex", flexDirection: "column", gap: ROW_GAP }}>{rows}</div>
      )}
      </Placed>
    </AbsoluteFill>
  );
};
