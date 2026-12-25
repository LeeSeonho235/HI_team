import type { CSSProperties, ReactNode } from "react";
import { useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { COUNT } from "../explainer/countUp";
import { progress } from "../explainer/common";
import { TEXT, V4Band, V4Body, V4Cell, V4Frame, V4Header, V4Panel, itemEnter, useAppear, useBands, type V4Props } from "./common";
import { revealAt, type BandRect } from "./motion";
import { fitNumber } from "./fit";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { estimateLines, longestWordEm } from "../explainer/textBudget";

// 큰 숫자: 흰 판 하나 안에 첫 숫자는 왼쪽 큰 칸(숫자 최대 320px Bold), 나머지는 오른쪽에 세로로 (설명 왼쪽 + 숫자 오른쪽, 최대 150px).
// 2개면 좌우 반씩 같은 모양. 지금 읽는 칸만 accent.main 단색 + 흰 글자 (판 안쪽 8px 여백), 숫자는 그 칸을 말할 때 countUp.
// 강조 띠: 오른쪽 줄끼리는 앞 줄에서 다음 줄로 미끄러지고, 왼쪽 큰 칸 <-> 오른쪽 칸(2개면 두 큰 칸 사이)은 가로질러 날아가지 않는다:
// 앞 띠는 제자리에서 오른쪽으로 접히며 사라지고, 새 칸의 띠는 제자리에서 왼쪽부터 펼쳐진다 (motion.ts bandsAt). 띠가 덮은 곳만 흰 글자 (common.tsx V4Band).
// 강조되지 않은 숫자는 강조색(accent.main), 설명·단위는 V4.sub. 숫자 크기는 칸 폭(fit.ts, 1,250,000 같은 큰 수)과 설명 줄 수에 맞춰 줄인다. 단위는 32px 이상.
// 오른쪽 줄의 설명은 44px 부터 넘치면 40 -> 36 -> 32 (굵기는 강조와 상관없이 Medium: 띠 안·밖 글자가 같은 자리에 놓인다).
const INSET = V4.panelInset;
const INNER_W = V4.innerW - 2 * INSET; // 1664
const INNER_H = CONTENT_H - 2 * INSET; // 484
const BIG_W = 760; // 3개일 때 왼쪽 칸
const BIG_PAD = 48;
const ROW_PAD = 40;
const CAPTION_MIN_W = 360; // 오른쪽 줄의 설명 최소 폭 (숫자 칸 폭의 상한을 정한다. 22자 설명은 32~44px 로 여러 줄)
const bigUnit = (size: number) => Math.max(36, Math.min(64, Math.round(size * 0.27)));
const BIG_CAPTION = { size: 40, lineH: 56 };
const ROW_CAPTION = [
  { size: 44, lineH: 56 },
  { size: 40, lineH: 52 },
  { size: 36, lineH: 48 },
  { size: 32, lineH: 44 },
] as const;
const ROW_PAD_Y = 20;
// 설명 글자 단계: 폭 안에서 단어 중간에서 끊기지 않고, 줄 수 x 줄 높이가 높이 안에 들어가는 가장 큰 단계 (없으면 가장 작은 단계)
const captionStep = (text: string, width: number, height: number) =>
  ROW_CAPTION.find((s) => longestWordEm(text) <= width / s.size && estimateLines(text, width / s.size) * s.lineH <= height) ?? ROW_CAPTION[ROW_CAPTION.length - 1];
// 큰 칸 숫자 최대 크기: 칸 높이 - 위아래 여백 - 설명 줄 - 간격 안에 숫자 줄(0.96배)이 들어가게, 4px 단위
const bigMax = (caption: string, w: number) => {
  const lines = estimateLines(caption, (w - 2 * BIG_PAD) / BIG_CAPTION.size);
  const room = INNER_H - 84 - lines * BIG_CAPTION.lineH - 16;
  return Math.max(96, Math.min(320, Math.floor(room / 0.96 / 4) * 4));
};
const rowUnit = (size: number) => Math.max(32, Math.min(48, Math.round(size * 0.3)));

export const BigNumbers = ({ title, chip, numbers = [], cues, durationInSeconds, v4Theme, enterStyle = "scale", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = numbers.length;
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const countP = (i: number) => progress(frame, starts[i], COUNT.frames); // 숫자는 그 칸을 말할 때 올라간다
  const panelE = itemEnter(frame, 0, "up");
  // 칸 배치: 3개 이상이면 왼쪽 큰 칸 + 오른쪽 줄들, 2개면 반씩 (둘 다 큰 칸 모양), 1개면 전체
  const stacked = n >= 3;
  const leftW = stacked ? BIG_W : n === 2 ? Math.floor((INNER_W - INSET) / 2) : INNER_W;
  const rightW = INNER_W - leftW - INSET;
  const rows = stacked ? n - 1 : 0;
  const rowH = rows > 0 ? Math.floor((INNER_H - (rows - 1) * INSET) / rows) : 0;

  // 칸 자리 (판 안): 0 = 왼쪽 큰 칸, 2개면 오른쪽 큰 칸, 3개 이상이면 오른쪽 줄들
  const rectOf = (i: number): BandRect =>
    i === 0
      ? { x: INSET, y: INSET, w: leftW, h: INNER_H }
      : n === 2
        ? { x: INSET + leftW + INSET, y: INSET, w: leftW, h: INNER_H }
        : { x: INSET + leftW + INSET, y: INSET + (i - 1) * (rowH + INSET), w: rightW, h: rowH };
  const groupOf = (i: number) => (n === 2 ? i : i === 0 ? 0 : 1); // 칸 묶음: 왼쪽 큰 칸 / 오른쪽 (2개면 칸마다)
  const bands = useBands(n, cues, durationInSeconds, rectOf, groupOf);

  const caption = (on: boolean, size: number, lineH: number, text: string) => (
    <div style={{ fontSize: size, lineHeight: `${lineH}px`, fontWeight: W.medium, color: on ? V4.onAccentSub : V4.sub, ...TEXT }}>{text}</div>
  );
  const number = (i: number, on: boolean, fit: { size: number; unit: number }, gap: number) => (
    <div style={{ display: "flex", alignItems: "baseline", gap, whiteSpace: "nowrap" }}>
      <CountNumber
        num={numbers[i].num}
        p={countP(i)}
        style={{ fontSize: fit.size, lineHeight: `${Math.round(fit.size * 0.96)}px`, fontWeight: W.bold, letterSpacing: "-0.04em", color: on ? V4.white : accent.main }}
      />
      {numbers[i].unit ? (
        <span style={{ fontSize: fit.unit, lineHeight: `${fit.unit}px`, fontWeight: W.bold, color: on ? V4.onAccentSub : V4.sub }}>{numbers[i].unit}</span>
      ) : null}
    </div>
  );
  // 칸 하나. on = 띠 안의 흰 사본 (같은 자리, 자리표시 테두리 없이)
  const cellBox = (i: number, on: boolean, style: CSSProperties, children: ReactNode) => {
    const reveal = revealAt(frame, starts[i]);
    const st = { position: "absolute" as const, ...style, ...itemEnter(frame, i, enterStyle) };
    return on ? (
      <div key={i} style={{ ...st, boxSizing: "border-box" }}>
        <div style={{ position: "relative", height: "100%", boxSizing: "border-box", ...(reveal < 1 ? { opacity: reveal } : {}) }}>{children}</div>
      </div>
    ) : (
      <V4Cell key={i} h={0} accent={accent} reveal={reveal} style={st}>
        {children}
      </V4Cell>
    );
  };

  // 큰 칸 (왼쪽, 또는 2개일 때 두 칸): 설명 위, 숫자 아래
  const bigCell = (i: number, w: number, x: number, on: boolean) => {
    const fit = fitNumber(numbers[i].num, numbers[i].unit, w - 2 * BIG_PAD, { max: bigMax(numbers[i].caption, w), min: 96, unitOf: bigUnit, gap: 16 });
    return cellBox(
      i,
      on,
      { left: x, top: INSET, width: w, height: INNER_H },
      <div style={{ height: "100%", padding: `44px ${BIG_PAD}px 40px`, boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
        {caption(on, BIG_CAPTION.size, BIG_CAPTION.lineH, numbers[i].caption)}
        {number(i, on, fit, 16)}
      </div>,
    );
  };

  const cellsOf = (on: boolean) => (
    <>
      {n > 0 ? bigCell(0, leftW, INSET, on) : null}
      {n === 2 ? bigCell(1, leftW, INSET + leftW + INSET, on) : null}
      {numbers.slice(1).map((it, j) => {
        if (!stacked) return null;
        const i = j + 1;
        const numW = rightW - 2 * ROW_PAD - CAPTION_MIN_W - 32;
        const fit = fitNumber(it.num, it.unit, numW, { max: 150, min: 64, unitOf: rowUnit, gap: 10 });
        const cap = captionStep(it.caption, rightW - 2 * ROW_PAD - 32 - fit.width, rowH - 2 * ROW_PAD_Y);
        return cellBox(
          i,
          on,
          { left: INSET + leftW + INSET, top: INSET + j * (rowH + INSET), width: rightW, height: rowH },
          <div style={{ height: "100%", padding: `${ROW_PAD_Y}px ${ROW_PAD}px`, boxSizing: "border-box", display: "flex", alignItems: "center", gap: 32 }}>
            <div style={{ flex: 1, minWidth: CAPTION_MIN_W }}>{caption(on, cap.size, cap.lineH, it.caption)}</div>
            <div style={{ flexShrink: 0 }}>{number(i, on, fit, 10)}</div>
          </div>,
        );
      })}
    </>
  );

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
      <V4Panel style={{ height: CONTENT_H, opacity: panelE.opacity }}>
        {cellsOf(false)}
        {bands.map((rect, k) => (
          <V4Band key={k} rect={rect} accent={accent} radius={V4.radius - V4.panelInset} box={{ width: V4.innerW, height: CONTENT_H }}>
            {cellsOf(true)}
          </V4Band>
        ))}
      </V4Panel>
      </V4Body>
    </V4Frame>
  );
};
