import { AbsoluteFill, Audio, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { ExTitle, appearFrame, dimmed, isLayoutV2, toneAt } from "./common";
import { NUMBER_SCALE, TEXT_W, cellAt, numberEmphasis, numberLead, tableStep, tableTextStep, textAt } from "./textBudget";

import { COUNT, CountNumber, cardStyle, exRootBg, isLayoutV3, enterV3 } from "./v3";
import type { ExplainTableProps } from "../types";

export type { ExplainTableProps };

// 설명형: 체크 표. 행 2~4개(e1..eN)는 자기 큐 시각에 나타나고, 그 행의 칸 표시가 왼쪽부터 차례로 커지며 나타난다. 열 이름 2~4개는 제목과 함께 처음부터 보인다.
// 칸은 check(포인트 색 circle-check), x(회색 circle-x, tones 가 warn 인 행은 빨강), none(빈칸). 지금 말하는 행의 이름은 포인트 색.
// 글자 크기는 textBudget.ts 의 tableStep: 행 이름 48 -> 44 -> 40px 한 줄, 열 이름 40 -> 36 -> 32px 한 줄 (장면 전체에 한 크기).
// 글 칸 표(texts 가 있을 때): 행 이름 칸과 열 칸을 같은 폭 floor(1600 / (열 수 + 1))으로 나누고, 열 이름과 칸 글은 왼쪽 정렬.
// 칸 글은 본문 색으로 표시처럼 왼쪽부터 차례로 나타난다. 크기는 tableTextStep (칸 글 40 -> 36 -> 32px, 두 줄 이내).
// 칸 글이 숫자로 시작하면 숫자만 포인트 색·굵게·1.25배 (numberEmphasis: 숫자 칸이 모두 한 줄에 들어갈 때만, 아니면 평소처럼).
const LABEL_W = 28 + TEXT_W.tableRow + 32; // 620: 안쪽 여백 28 + 글 폭 + 32
const LABEL_PAD = 28;
const COL_W: Record<number, number> = { 2: 320, 3: 280, 4: 240 };
const HEAD_H = 80;
const ROW_H: Record<number, number> = { 2: 160, 3: 140, 4: 120 }; // 4행이면 아래 끝 y 876 (안전 영역까지 64)
const MARK = 56;
const HEAD_RULE = 4;
const ROW_RULE = 2;
const ENTER_STAGGER = 15;
const CELL_DELAY = 6; // 행이 나타난 뒤 첫 칸까지
const CELL_STAGGER = 4;
const CELL_FRAMES = 8;
const TEXT_TABLE_W = 1600; // 글 칸 표 전체 폭 (안전 영역 x 160 ~ 1760)
const clampOpts = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
// 버전 3 표 카드: 표 바깥으로 좌우 24·위아래 16 (표 폭 1600 이면 x 136 ~ 1784, 4행이면 아래 끝 892). 표 안 배치·글 폭은 그대로
const TABLE_CARD_X = 24;
const TABLE_CARD_Y = 16;

export const ExplainTable = ({ title, label, columns, bullets, cells, texts, tones, audioSrc, durationInSeconds, cues, layoutVersion }: ExplainTableProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const k = columns.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const textMode = Array.isArray(texts);
  const textStep = textMode ? tableTextStep(bullets, columns, texts) : null;
  const step = textStep ?? tableStep(bullets, columns, cells);
  const emphasis = textStep ? numberEmphasis(texts, k, textStep.cell.size) : false;
  // 체크 표(cells) 열 폭: 버전 1 은 COL_W 표(2열이면 표 폭 1260), 버전 2 는 행 이름 칸 뒤 남는 폭 전부를 열에 나눠 표 폭 1600 (안전 영역 끝까지).
  // 글 길이 한도는 TABLE_COL_TEXT_W(열 이름 글 폭) 기준이라 그대로다 (열 칸만 넓어지고 글이 들어갈 폭은 줄지 않는다).
  const cellColW = isLayoutV2(layoutVersion) ? Math.floor((1600 - LABEL_W) / Math.max(k, 1)) : COL_W[k] ?? Math.floor((1600 - LABEL_W) / Math.max(k, 1));
  const colW = textMode ? Math.floor(TEXT_TABLE_W / (k + 1)) : cellColW;
  const labelW = textMode ? colW : LABEL_W;
  const rowH = ROW_H[n] ?? 120;
  const tableW = labelW + k * colW;
  const rowTop = (r: number) => EX_BODY_TOP + HEAD_H + r * rowH;
  const headEnter = enterAt(frame, 6);
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} />
      {v3 ? (
        <div
          style={{
            ...cardStyle(),
            position: "absolute",
            left: EX.padX - TABLE_CARD_X,
            top: EX_BODY_TOP - TABLE_CARD_Y,
            width: tableW + 2 * TABLE_CARD_X,
            height: HEAD_H + n * rowH + 2 * TABLE_CARD_Y,
            opacity: headEnter.opacity,
          }}
        />
      ) : null}
      <div style={{ position: "absolute", left: EX.padX, top: EX_BODY_TOP, width: tableW, height: HEAD_H, display: "flex", ...headEnter }}>
        <div style={{ width: labelW, flexShrink: 0 }} />
        {columns.map((name, c) => (
          <div
            key={c}
            style={{
              width: colW,
              flexShrink: 0,
              boxSizing: "border-box",
              padding: `0 ${LABEL_PAD}px`,
              display: "flex",
              alignItems: "center",
              justifyContent: textMode ? "flex-start" : "center",
              textAlign: textMode ? "left" : "center",
              fontSize: step.col.size,
              lineHeight: `${step.col.lineH}px`,
              fontWeight: 700,
              color: EX.text,
              wordBreak: "keep-all",
              overflowWrap: "anywhere",
            }}
          >
            {name}
          </div>
        ))}
      </div>
      {/* 머리 줄 아래 선: 표 왼쪽 끝이 안전 영역 끝(x 160)과 같아서, 움직이는 층 밖에서 불투명도만 바꾼다 (이동 중 안티앨리어싱이 x 159 로 번지지 않게) */}
      <div style={{ position: "absolute", left: EX.padX, top: EX_BODY_TOP + HEAD_H - HEAD_RULE, width: tableW, height: HEAD_RULE, backgroundColor: theme.primary, opacity: headEnter.opacity }} />
      {bullets.map((text, r) => {
        const start = appearFrame(valid, r, 24 + r * ENTER_STAGGER);
        const enter = enterAt(frame, start);
        const h = state.highlight[r];
        const warn = toneAt(tones, r) === "warn";
        const color = warn ? EX.warn : theme.primary;
        return (
          <div key={r} style={{ position: "absolute", left: EX.padX, top: rowTop(r), width: tableW, height: rowH, display: "flex", opacity: dimmed(state.dim[r]) }}>
            <div
              style={{
                width: labelW,
                flexShrink: 0,
                boxSizing: "border-box",
                padding: `0 ${textMode ? LABEL_PAD : 32}px 0 ${LABEL_PAD}px`,
                display: "flex",
                alignItems: "center",
                fontSize: step.row.size,
                lineHeight: `${step.row.lineH}px`,
                fontWeight: 700,
                color: interpolateColors(h, [0, 1], [EX.text, color]),
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
                ...enter,
              }}
            >
              {text}
            </div>
            {columns.map((_, c) => {
              if (textStep) {
                const t = textAt(texts, r, c);
                const lead = emphasis ? numberLead(t.trim()) : null;
                const s0 = start + CELL_DELAY + c * CELL_STAGGER;
                const p = interpolate(frame, [s0, s0 + CELL_FRAMES], [0, 1], clampOpts);
                return (
                  <div
                    key={c}
                    style={{
                      width: colW,
                      flexShrink: 0,
                      boxSizing: "border-box",
                      padding: `0 ${LABEL_PAD}px`,
                      display: "flex",
                      alignItems: "center",
                      fontSize: textStep.cell.size,
                      lineHeight: `${textStep.cell.lineH}px`,
                      fontWeight: 500,
                      color: EX.text,
                      wordBreak: "keep-all",
                      overflowWrap: "anywhere",
                      opacity: p,
                    }}
                  >
                    {lead ? (
                      <span style={{ whiteSpace: "nowrap" }}>
                        {v3 ? (
                          <CountNumber num={lead.num} p={interpolate(frame, [s0, s0 + COUNT.frames], [0, 1], clampOpts)} style={{ color: theme.primary, fontWeight: 700, fontSize: textStep.cell.size * NUMBER_SCALE }} />
                        ) : (
                          <span style={{ color: theme.primary, fontWeight: 700, fontSize: textStep.cell.size * NUMBER_SCALE }}>{lead.num}</span>
                        )}
                        {lead.rest}
                      </span>
                    ) : (
                      t
                    )}
                  </div>
                );
              }
              const v = cellAt(cells, r, c);
              if (v === "none") return <div key={c} style={{ width: colW, flexShrink: 0 }} />;
              const s0 = start + CELL_DELAY + c * CELL_STAGGER;
              const p = interpolate(frame, [s0, s0 + CELL_FRAMES], [0, 1], clampOpts);
              return (
                <div key={c} style={{ width: colW, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
                  <div style={{ opacity: p, transform: `scale(${interpolate(p, [0, 1], [0.6, 1]).toFixed(4)})` }}>
                    <Icon
                      name={v === "check" ? "circle-check" : "circle-x"}
                      size={MARK}
                      color={v === "check" ? theme.primary : warn ? EX.warn : EX.subText}
                      strokePx={EX.iconStrokePx}
                    />
                  </div>
                </div>
              );
            })}
            <div style={{ position: "absolute", left: 0, bottom: 0, width: tableW, height: ROW_RULE, backgroundColor: EX.rule, opacity: enter.opacity }} />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
