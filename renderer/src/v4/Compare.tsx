import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Card, V4Frame, V4Header, itemEnter, textOn, useCueState, type V4Props } from "./common";
import { V4Icon } from "./icons";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";

// 좌우 비교형 (Before vs After / 지금 vs 도입 후): 2개 큰 벤토 카드 + 가운데 화살표 배지 + 항목 아이콘.
// 큐에 맞춰 왼쪽(현재)과 오른쪽(도입 후)이 차례로 강조된다.
export const Compare = ({ title, chip, compare, cues, durationInSeconds, v4Theme, audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const sides = compare ? [compare.left, compare.right] : [];
  const state = useCueState(sides.length, cues, durationInSeconds);
  const gap = 56;
  const cardW = Math.floor((V4.innerW - gap) / 2);

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} />
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H, display: "flex", gap, alignItems: "center" }}>
        {sides.map((side, i) => {
          const isRight = i === 1;
          const h = state.highlight[i] ?? 0;
          const dim = state.dim[i] ?? 0;
          const e = itemEnter(frame, i, i === 0 ? "left" : "scale");
          const badgeBg = isRight
            ? interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"])
            : interpolateColors(h, [0, 1], ["#F1F5F9", "rgba(255, 255, 255, 0.20)"]);
          const badgeColor = isRight ? textOn(h, accent.main) : textOn(h, V4.sub);
          const itemColor = h > 0.01 ? textOn(h, V4.text) : interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
          const iconBg = isRight
            ? interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.22)"])
            : interpolateColors(h, [0, 1], ["#F1F5F9", "rgba(255, 255, 255, 0.22)"]);
          const iconColor = isRight ? textOn(h, accent.main) : textOn(h, V4.sub);

          return (
            <V4Card key={i} h={h} accent={accent} style={{ width: cardW, height: CONTENT_H, ...e }}>
              <div style={{ height: "100%", padding: "44px 48px 48px", boxSizing: "border-box", display: "flex", flexDirection: "column" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <div
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      height: 46,
                      padding: "0 20px",
                      borderRadius: 23,
                      backgroundColor: badgeBg,
                      color: badgeColor,
                      fontSize: 24,
                      fontWeight: W.bold,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {side.badge}
                  </div>
                  <div style={{ fontSize: 36, fontWeight: W.bold, color: textOn(h), ...TEXT }}>{side.heading}</div>
                </div>

                <div style={{ marginTop: 32, height: 2, backgroundColor: h > 0.5 ? "rgba(255, 255, 255, 0.24)" : V4.line }} />

                <div style={{ marginTop: 30, flex: 1, display: "flex", flexDirection: "column", justifyContent: side.items.length === 1 ? "center" : "space-between" }}>
                  {side.items.map((text, j) => (
                    <div key={j} style={{ display: "flex", alignItems: "center", gap: 20 }}>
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
                      <div
                        style={{
                          flex: 1,
                          fontSize: side.items.length === 1 ? 42 : 36,
                          lineHeight: side.items.length === 1 ? "60px" : "48px",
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

        {/* 가운데 화살표 연결 배지 */}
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
          }}
        >
          <V4Icon name="arrow-right" size={30} color={accent.main} strokeWidth={2.5} />
        </div>
      </div>
    </V4Frame>
  );
};
