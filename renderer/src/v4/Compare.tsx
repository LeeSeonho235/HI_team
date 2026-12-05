import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Body, V4Header, itemEnter, textOn, useCueState, useAppear, type V4Props } from "./common";
import { revealAt } from "./motion";
import { V4Icon } from "./icons";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { v4CompareStep } from "../explainer/textBudget";

// 좌우 비교형: 2개 큰 벤토 카드. 큐에 맞춰 왼쪽과 오른쪽이 차례로 강조된다.
// mode (adapter 가 칸 라벨로 정한다): change = Before vs After (꼬리표 + 가운데 화살표 + 오른쪽 강조·항목 아이콘 −/✓),
// right_wrong = 나쁜 예 vs 좋은 예 (꼬리표 + 오른쪽 강조, 순서가 아니라 화살표 없음),
// parallel = 나란한 두 가지 (꼬리표·화살표·아이콘 없이 두 칸이 같은 모양)
export const Compare = ({ title, chip, compare, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const sides = compare ? [compare.left, compare.right] : [];
  const mode = compare?.mode ?? "change";
  const ranked = mode !== "parallel"; // 오른쪽이 나은 쪽 (오른쪽 강조색·−/✓ 아이콘)
  const state = useCueState(sides.length, cues, durationInSeconds);
  const starts = useAppear(sides.length, cues, durationInSeconds); // 왼쪽 -> 오른쪽, 말하는 시각 (motion.ts)
  const fit = v4CompareStep(sides.map((s) => s.items[0] ?? "")); // 칸마다 항목 1개일 때 글자 크기, 넘치면 한 단계씩 줄인다 (textBudget.ts)
  const gap = 56;
  const cardW = Math.floor((V4.innerW - gap) / 2);

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H, display: "flex", gap, alignItems: "center" }}>
        {sides.map((side, i) => {
          const isRight = ranked && i === 1;
          const h = state.highlight[i] ?? 0;
          const dim = state.dim[i] ?? 0;
          const e = itemEnter(frame, i, i === 0 && ranked ? "left" : "scale");
          const badgeBg = isRight
            ? interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"])
            : interpolateColors(h, [0, 1], [V4.soft, "rgba(255, 255, 255, 0.20)"]);
          const badgeColor = isRight ? textOn(h, accent.main) : textOn(h, V4.sub);
          const itemColor = h > 0.01 ? textOn(h, V4.text) : interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
          const iconBg = isRight
            ? interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.22)"])
            : interpolateColors(h, [0, 1], [V4.soft, "rgba(255, 255, 255, 0.22)"]);
          const iconColor = isRight ? textOn(h, accent.main) : textOn(h, V4.sub);

          return (
            <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: cardW, height: CONTENT_H, ...e }}>
              <div style={{ height: "100%", padding: "44px 48px 48px", boxSizing: "border-box", display: "flex", flexDirection: "column" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  {side.badge && (
                  <div
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      height: 46,
                      padding: "0 20px",
                      borderRadius: 23,
                      backgroundColor: badgeBg,
                      color: badgeColor,
                      fontSize: V4.labelText,
                      fontWeight: W.bold,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {side.badge}
                  </div>
                  )}
                  <div data-slot={`labels.${i}`} style={{ fontSize: 36, fontWeight: W.bold, color: textOn(h), ...TEXT }}>{side.heading}</div>
                </div>

                <div style={{ marginTop: 32, height: 2, backgroundColor: h > 0.5 ? "rgba(255, 255, 255, 0.24)" : V4.line }} />

                <div style={{ marginTop: 30, flex: 1, display: "flex", flexDirection: "column", justifyContent: side.items.length === 1 ? "center" : "space-between" }}>
                  {side.items.map((text, j) => (
                    <div key={j} style={{ display: "flex", alignItems: "center", gap: 20 }}>
                      {ranked && (
                      <div
                        style={{
                          width: 44,
                          height: 44,
                          borderRadius: 22,
                          backgroundColor: iconBg,
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          flexShrink: 0,
                        }}
                      >
                        <V4Icon name={isRight ? "check" : "minus"} size={22} color={iconColor} strokeWidth={2.5} />
                      </div>
                      )}
                      <div
                        data-slot={side.items.length === 1 ? `bullets.${i}` : undefined}
                        style={{
                          flex: 1,
                          fontSize: side.items.length === 1 ? fit.size : 36,
                          lineHeight: side.items.length === 1 ? `${fit.lineH}px` : "48px",
                          fontWeight: h > 0.5 ? W.bold : W.medium,
                          color: itemColor,
                          ...TEXT,
                        }}
                      >
                        {text}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </V4Card>
          );
        })}

        {/* 가운데 화살표 연결 배지 (전 -> 후 일 때만) */}
        {mode === "change" && (
        <div
          style={{
            position: "absolute",
            left: "50%",
            top: "50%",
            width: 72,
            height: 72,
            marginLeft: -36,
            marginTop: -36,
            borderRadius: 36,
            backgroundColor: V4.white,
            border: `2px solid ${V4.line}`,
            boxShadow: "0 10px 24px rgba(15, 23, 42, 0.08)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 3,
            ...itemEnter(frame, 1, "scale"),
            opacity: revealAt(frame, starts[1] ?? 0), // 가운데 화살표는 오른쪽 칸을 말할 때
          }}
        >
          <V4Icon name="arrow-right" size={30} color={accent.main} strokeWidth={2.5} />
        </div>
        )}
      </div>
      </V4Body>
    </V4Frame>
  );
};
