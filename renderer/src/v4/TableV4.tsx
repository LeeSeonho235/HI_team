import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Band, V4Body, V4Cell, V4Frame, V4Header, V4Panel, isWarnAt, itemEnter, useAppear, useBand, useCueState, type V4Props } from "./common";
import { checkDrawAt, revealAt } from "./motion";
import { V4Icon } from "./icons";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4TableStep } from "../explainer/textBudget";

// v4 표 (일반 글 표·체크 표 전용, 수치 표는 bar_chart 로 자동 전환): 흰 판 하나 안에 열 이름 줄 + 행 줄.
// 지금 읽는 행만 판 안쪽 8px 여백 안에서 accent.main 단색 + 흰 글자. 체크·엑스는 바탕 원 없이 크게.
// 강조 띠는 앞 행에서 다음 행으로 미끄러지고 (motion.ts bandAt), 띠가 덮은 곳만 흰 글자로 보인다 (common.tsx V4Band).
// 글자 굵기는 강조와 상관없이 같다 (행 이름 Bold, 칸 글 Medium): 띠 안·밖 글자가 같은 자리에 놓여야 이동 중에도 이어져 읽힌다.
// 체크 표: 그 행이 나타날 때 체크·엑스가 왼쪽 칸부터 차례로 그려진다 (motion.ts checkDrawAt, 한 행 20프레임 이내).
// 행 이름 칸 폭(4열 320 / 3열 380 / 2열 420), 글 시작 위치(판 가장자리에서 48), 행 높이 계산식은 예전 떠 있는 행 카드와 같아서
// 글 한도(v4TableStep)는 그대로다. 판은 본문 시작(380)에 붙고, 높이 = 열 이름 위 여백 + 열 이름 줄 36 + 간격 10 + 행들 + 아래 여백 8 (500 이하).
// 열 이름 위 여백: 3행 이하 24, 4행 이상 20. 행 높이는 v4TableStep 식 그대로 두고, 화면의 행 사이 간격만 줄인다(3행 이하 18, 4행 이상 12)
// -> 3행 24 + 36 + 10 + 128 x 3 + 18 x 2 + 8 = 498, 4행 20 + 36 + 10 + 95 x 4 + 12 x 3 + 8 = 490.
const HEAD_LINE = 36;
const HEAD_GAP = 10;
const INSET = V4.panelInset;
const PAD_X = 48 - INSET; // 행 칸 안쪽 여백 (판 가장자리에서 글까지 48)
export const TableV4 = ({ title, chip, table, tones, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const columns = table?.columns ?? [];
  const rows = table?.rows ?? [];
  const texts = table?.texts;
  const cells = table?.cells;
  const n = rows.length;
  const nCols = columns.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)

  const rowH = Math.min(168, Math.floor((CONTENT_H - 54 - 16 - (n - 1) * (n >= 4 ? 16 : 22)) / Math.max(n, 1))); // textBudget.ts v4TableStep 과 같은 식 (430 = 500 - 54 - 16)
  const headTop = n >= 4 ? 20 : 24;
  const gapY = n >= 4 ? 12 : 18;
  const panelH = headTop + HEAD_LINE + HEAD_GAP + n * rowH + (n - 1) * gapY + INSET;
  const rowLabelW = nCols >= 4 ? 320 : nCols === 3 ? 380 : 420;
  const cellFont = v4TableStep(rows, columns, texts).size; // 시작 36 (4행·4열 28), 넘치면 한 단계씩 줄인다 (textBudget.ts, 본문 최소 28, 행 이름은 +4)
  const panelE = itemEnter(frame, 0, "up");

  const rowsTop = headTop + HEAD_LINE + HEAD_GAP;
  const band = useBand(n, cues, durationInSeconds, (i) => ({ x: INSET, y: rowsTop + i * (rowH + gapY), w: V4.innerW - 2 * INSET, h: rowH }));
  const box = { width: V4.innerW, height: Math.min(CONTENT_H, panelH) };

  // 판 안 글 전체. on = 띠 안의 흰 글자 사본 (같은 배치, 자리표시 테두리·data-slot 없이. 열 이름 줄은 자리만 남긴다)
  const content = (on: boolean) => (
    <>
      {/* 열 이름 줄 */}
      <div style={{ marginTop: headTop, height: HEAD_LINE, padding: "0 48px", boxSizing: "border-box", display: "flex", alignItems: "center", gap: 28, visibility: on ? "hidden" : undefined }}>
        <div style={{ width: rowLabelW, flexShrink: 0 }} />
        {columns.map((col, j) => (
          <div
            key={j}
            data-slot={on ? undefined : `columns.${j}`}
            style={{ flex: 1, fontSize: 28, lineHeight: `${HEAD_LINE}px`, fontWeight: W.bold, color: accent.main, textAlign: cells ? "center" : "left", ...TEXT }}
          >
            {col}
          </div>
        ))}
      </div>

      {/* 행 줄 */}
      <div style={{ marginTop: HEAD_GAP, padding: `0 ${INSET}px`, display: "flex", flexDirection: "column", gap: gapY }}>
        {rows.map((rowLabel, i) => {
          const dim = state.dim[i] ?? 0;
          const e = { opacity: itemEnter(frame, i + 1, "left").opacity }; // 자리표시 줄은 옆으로 움직이지 않고 제자리에서 나타난다 (판 밖으로 나가지 않게)
          const labelColor = on ? V4.white : interpolateColors(dim, [0, 1], [accent.main, V4.sub]);
          const valColor = on ? V4.white : interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
          const warn = isWarnAt(tones, i);
          const reveal = revealAt(frame, starts[i]);
          const inner = (
            <div style={{ height: "100%", padding: `0 ${PAD_X}px`, boxSizing: "border-box", display: "flex", alignItems: "center", gap: 28 }}>
              <div
                data-slot={on ? undefined : `bullets.${i}`}
                style={{ width: rowLabelW, flexShrink: 0, fontSize: cellFont + 4, lineHeight: `${cellFont + 16}px`, fontWeight: W.bold, color: labelColor, ...TEXT }}
              >
                {rowLabel}
              </div>

              {columns.map((_, j) => {
                if (texts) {
                  const txt = texts[i]?.[j] ?? "";
                  return (
                    <div
                      key={j}
                      data-slot={on ? undefined : `texts.${i}.${j}`}
                      style={{ flex: 1, fontSize: cellFont, lineHeight: `${cellFont + 12}px`, fontWeight: W.medium, color: valColor, ...TEXT }}
                    >
                      {txt}
                    </div>
                  );
                }
                const c = cells?.[i]?.[j] ?? "none";
                const draw = checkDrawAt(frame, starts[i], j, nCols);
                return (
                  <div key={j} style={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center" }}>
                    {c === "check" ? (
                      <V4Icon name="check" size={44} color={on ? V4.white : accent.main} strokeWidth={3} draw={draw} />
                    ) : c === "x" ? (
                      // 서버 tones: warn 행의 엑스는 빨강
                      <V4Icon name="x" size={40} color={on ? V4.onAccentMark : warn ? V4.warn : V4.muted} strokeWidth={2.8} draw={draw} />
                    ) : (
                      <span style={{ fontSize: 32, fontWeight: W.bold, color: on ? V4.onAccentMark : V4.muted }}>—</span>
                    )}
                  </div>
                );
              })}
            </div>
          );
          return on ? (
            <div key={i} style={{ position: "relative", height: rowH, boxSizing: "border-box", ...e }}>
              <div style={{ position: "relative", height: "100%", boxSizing: "border-box", ...(reveal < 1 ? { opacity: reveal } : {}) }}>{inner}</div>
            </div>
          ) : (
            <V4Cell key={i} h={0} accent={accent} reveal={reveal} style={{ height: rowH, ...e }}>
              {inner}
            </V4Cell>
          );
        })}
      </div>
    </>
  );

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
      <V4Panel style={{ height: Math.min(CONTENT_H, panelH), opacity: panelE.opacity }}>
        {content(false)}
        <V4Band rect={band} accent={accent} radius={V4.radius - V4.panelInset} box={box}>
          {content(true)}
        </V4Band>
      </V4Panel>
      </V4Body>
    </V4Frame>
  );
};
