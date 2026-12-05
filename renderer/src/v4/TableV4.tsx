import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, isWarnAt, itemEnter, textOn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { V4Icon } from "./icons";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4TableStep } from "../explainer/textBudget";

// v4 플로팅 행 카드 표 (일반 글 표·체크 표 전용, 수치 표는 bar_chart 로 자동 전환).
// 밋밋한 격자 대신 상단 열 이름 아래에 행마다 독립된 둥근 벤토 카드를 띄우고, 지금 읽는 행 카드 전체가 강조 색으로 떠오른다.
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

  const headerH = 54;
  const gapY = n >= 4 ? 16 : 22;
  const availH = CONTENT_H - headerH - 16;
  const rowH = Math.min(168, Math.floor((availH - (n - 1) * gapY) / Math.max(n, 1)));
  const totalBlockH = headerH + 16 + n * rowH + (n - 1) * gapY;
  const topOffset = Math.max(0, Math.round((CONTENT_H - totalBlockH) / 2));

  const rowLabelW = nCols >= 4 ? 320 : nCols === 3 ? 380 : 420;
  const cellFont = v4TableStep(rows, columns, texts).size; // 시작 36 (4행·4열 28), 넘치면 한 단계씩 줄인다 (textBudget.ts, 본문 최소 28, 행 이름은 +4)
  const headE = itemEnter(frame, 0, "up");

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop + topOffset, width: V4.innerW }}>
        {/* 열 머리 라벨 (배경 없이 깔끔하게) */}
        <div
          style={{
            height: headerH,
            padding: "0 48px",
            display: "flex",
            alignItems: "center",
            gap: 28,
            ...headE,
          }}
        >
          <div style={{ width: rowLabelW, flexShrink: 0 }} />
          {columns.map((col, j) => (
            <div
              key={j}
              data-slot={`columns.${j}`}
              style={{
                flex: 1,
                fontSize: 28,
                fontWeight: W.bold,
                color: accent.main,
                textAlign: cells ? "center" : "left",
                ...TEXT,
              }}
            >
              {col}
            </div>
          ))}
        </div>

        {/* 플로팅 행 카드 스택 */}
        <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: gapY }}>
          {rows.map((rowLabel, i) => {
            const h = state.highlight[i] ?? 0;
            const dim = state.dim[i] ?? 0;
            const e = itemEnter(frame, i + 1, "left");
            const labelColor = h > 0.01 ? textOn(h, accent.main) : interpolateColors(dim, [0, 1], [accent.main, V4.sub]);
            const valColor = h > 0.01 ? textOn(h, V4.text) : interpolateColors(dim, [0, 1], [V4.text, V4.muted]);

            return (
              <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: V4.innerW, height: rowH, borderRadius: 28, ...e }}>
                <div style={{ height: "100%", padding: "0 48px", display: "flex", alignItems: "center", gap: 28 }}>
                  <div style={{ width: rowLabelW, flexShrink: 0, display: "flex", alignItems: "center", gap: 18 }}>
                    <span
                      style={{
                        width: 10,
                        height: 36,
                        borderRadius: 5,
                        backgroundColor: h > 0.5 ? "rgba(255, 255, 255, 0.55)" : accent.main,
                        opacity: h > 0.5 ? 1 : 0.35,
                        flexShrink: 0,
                      }}
                    />
                    <div data-slot={`bullets.${i}`} style={{ fontSize: cellFont + 4, lineHeight: `${cellFont + 16}px`, fontWeight: W.bold, color: labelColor, ...TEXT }}>{rowLabel}</div>
                  </div>

                  {columns.map((_, j) => {
                    if (texts) {
                      const txt = texts[i]?.[j] ?? "";
                      return (
                        <div
                          key={j}
                          data-slot={`texts.${i}.${j}`}
                          style={{
                            flex: 1,
                            fontSize: cellFont,
                            lineHeight: `${cellFont + 12}px`,
                            fontWeight: h > 0.5 ? W.bold : W.medium,
                            color: valColor,
                            ...TEXT,
                          }}
                        >
                          {txt}
                        </div>
                      );
                    }
                    const c = cells?.[i]?.[j] ?? "none";
                    return (
                      <div key={j} style={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center" }}>
                        {c === "check" ? (
                          <div
                            style={{
                              width: 50,
                              height: 50,
                              borderRadius: 25,
                              backgroundColor: h > 0.5 ? "rgba(255, 255, 255, 0.22)" : accent.tint,
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }}
                          >
                            <V4Icon name="check" size={24} color={h > 0.5 ? V4.white : accent.main} strokeWidth={2.8} />
                          </div>
                        ) : c === "x" ? (
                          <div
                            style={{
                              width: 50,
                              height: 50,
                              borderRadius: 25,
                              backgroundColor: h > 0.5 ? "rgba(255, 255, 255, 0.14)" : isWarnAt(tones, i) ? V4.warnTint : V4.soft, // 서버 tones: warn 행의 엑스는 빨강
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }}
                          >
                            <V4Icon name="x" size={22} color={h > 0.5 ? "rgba(255, 255, 255, 0.7)" : isWarnAt(tones, i) ? V4.warn : V4.muted} strokeWidth={2.5} />
                          </div>
                        ) : (
                          <span style={{ fontSize: 28, color: h > 0.5 ? "rgba(255, 255, 255, 0.6)" : V4.muted }}>—</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </V4Card>
            );
          })}
        </div>
      </div>
      </V4Body>
    </V4Frame>
  );
};
