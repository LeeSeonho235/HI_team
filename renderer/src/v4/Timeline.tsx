import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { ENTER_BASE, TEXT, V4Card, V4Frame, V4Header, itemEnter, nn, textOn, useCueState, type V4Props } from "./common";
import { V4Icon, type V4IconName } from "./icons";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";

const DEFAULT_ICONS: V4IconName[] = ["upload", "edit", "play", "refresh"];

// 단계 흐름 타임라인:
// - timelineVariant="horizontal" (기본): 위쪽 진행선 + 가로 단계 카드
// - timelineVariant="vertical"   (변주): 왼쪽 세로 진행선 + 오른쪽 넓은 계단 카드 (한 영상에 흐름 장면이 2번 나올 때 반복 방지)
export const Timeline = ({ title, chip, steps = [], timelineVariant = "horizontal", cues, durationInSeconds, v4Theme, audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = steps.length;
  const state = useCueState(n, cues, durationInSeconds);

  const lineP = interpolate(frame, [ENTER_BASE + 12, ENTER_BASE + 36], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const trackOp = interpolate(frame, [ENTER_BASE + 10, ENTER_BASE + 20], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  if (timelineVariant === "vertical") {
    const gapY = n >= 4 ? 18 : 26;
    const rowH = Math.floor((CONTENT_H - (n - 1) * gapY) / Math.max(n, 1));
    const railW = 92;
    const cardW = V4.innerW - railW - 28;
    const halfRow = Math.floor(rowH / 2);
    const lineH = Math.max(0, CONTENT_H - rowH);

    return (
      <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
        <V4Header chip={chip} title={title} accent={accent} />
        <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H, display: "flex", gap: 28 }}>
          {/* 왼쪽 세로 진행선 + 단계 원 */}
          <div style={{ position: "relative", width: railW, height: CONTENT_H, flexShrink: 0, display: "flex", flexDirection: "column", gap: gapY }}>
            <div style={{ position: "absolute", zIndex: 0, left: railW / 2 - 2, top: halfRow, width: 4, height: lineH, borderRadius: 2, backgroundColor: V4.line, opacity: trackOp }} />
            <div
              style={{
                position: "absolute",
                zIndex: 1,
                left: railW / 2 - 2,
                top: halfRow,
                width: 4,
                height: lineH * lineP,
                borderRadius: 2,
                backgroundImage: cardGradient(accent),
                opacity: 0.5,
              }}
            />
            {steps.map((_, i) => {
              const h = state.highlight[i] ?? 0;
              const e = itemEnter(frame, i, "scale");
              return (
                <div key={i} style={{ height: rowH, display: "flex", alignItems: "center", justifyContent: "center", position: "relative", zIndex: 2, ...e }}>
                  <div
                    style={{
                      position: "relative",
                      width: 66,
                      height: 66,
                      borderRadius: 33,
                      backgroundColor: V4.white,
                      border: `2.5px solid ${h > 0.5 ? accent.main : V4.line}`,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      overflow: "hidden",
                    }}
                  >
                    {h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundImage: cardGradient(accent), opacity: h }} /> : null}
                    <span style={{ position: "relative", fontSize: 26, fontWeight: W.bold, color: textOn(h, accent.main) }}>{nn(i)}</span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* 오른쪽 가로 와이드 단계 카드 */}
          <div style={{ width: cardW, height: CONTENT_H, display: "flex", flexDirection: "column", gap: gapY }}>
            {steps.map((st, i) => {
              const h = state.highlight[i] ?? 0;
              const e = itemEnter(frame, i, "left");
              const nudgeX = h * 10;
              const combinedT = nudgeX > 0 ? `${e.transform ? `${e.transform} ` : ""}translate3d(${nudgeX.toFixed(1)}px, 0, 0)` : e.transform;
              const iconName = st.icon ?? DEFAULT_ICONS[i % DEFAULT_ICONS.length];
              const iconBg = interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"]);
              const iconColor = textOn(h, accent.main);
              return (
                <V4Card key={i} h={h} lift={false} accent={accent} style={{ width: cardW, height: rowH, opacity: e.opacity, transform: combinedT }}>
                  <div style={{ height: "100%", padding: "0 48px", boxSizing: "border-box", display: "flex", alignItems: "center", gap: 36 }}>
                    <div style={{ fontSize: 22, fontWeight: W.bold, letterSpacing: "0.05em", color: textOn(h, accent.main, "rgba(255, 255, 255, 0.85)"), width: 112, flexShrink: 0 }}>
                      {st.step}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: n >= 4 ? 36 : 42, lineHeight: n >= 4 ? "46px" : "54px", fontWeight: W.bold, color: textOn(h), ...TEXT }}>{st.title}</div>
                      {st.desc ? (
                        <div style={{ marginTop: 4, fontSize: 26, lineHeight: "36px", fontWeight: W.medium, color: textOn(h, V4.sub, "rgba(255, 255, 255, 0.88)"), ...TEXT }}>
                          {st.desc}
                        </div>
                      ) : null}
                    </div>
                    <div style={{ width: 58, height: 58, borderRadius: 18, backgroundColor: iconBg, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
                      <V4Icon name={iconName} size={28} color={iconColor} />
                    </div>
                  </div>
                </V4Card>
              );
            })}
          </div>
        </div>
      </V4Frame>
    );
  }

  // horizontal (기본)
  const cardW = Math.floor((V4.innerW - (n - 1) * V4.gap) / Math.max(n, 1));
  const trackH = 84;
  const cardH = CONTENT_H - trackH - 28;
  const halfCard = Math.floor(cardW / 2);
  const lineW = Math.max(0, V4.innerW - cardW);

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} />
      <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H }}>
        {/* 위쪽 연결선 + 단계 원 */}
        <div style={{ position: "relative", height: trackH, display: "flex", alignItems: "center", gap: V4.gap }}>
          <div style={{ position: "absolute", zIndex: 0, left: halfCard, top: trackH / 2 - 2, width: lineW, height: 4, borderRadius: 2, backgroundColor: V4.line, opacity: trackOp }} />
          <div
            style={{
              position: "absolute",
              zIndex: 1,
              left: halfCard,
              top: trackH / 2 - 2,
              width: lineW * lineP,
              height: 4,
              borderRadius: 2,
              backgroundImage: cardGradient(accent),
              opacity: 0.45,
            }}
          />
          {steps.map((_, i) => {
            const h = state.highlight[i] ?? 0;
            const e = itemEnter(frame, i, "scale");
            return (
              <div key={i} style={{ width: cardW, display: "flex", justifyContent: "center", position: "relative", zIndex: 2, ...e }}>
                <div
                  style={{
                    position: "relative",
                    width: 68,
                    height: 68,
                    borderRadius: 34,
                    backgroundColor: V4.white,
                    border: `2.5px solid ${h > 0.5 ? accent.main : V4.line}`,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    overflow: "hidden",
                  }}
                >
                  {h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundImage: cardGradient(accent), opacity: h }} /> : null}
                  <span style={{ position: "relative", fontSize: 28, fontWeight: W.bold, color: textOn(h, accent.main) }}>{nn(i)}</span>
                </div>
              </div>
            );
          })}
        </div>

        {/* 아래쪽 단계 카드 (아이콘 포함) */}
        <div style={{ marginTop: 28, display: "flex", gap: V4.gap }}>
          {steps.map((st, i) => {
            const h = state.highlight[i] ?? 0;
            const e = itemEnter(frame, i, "up");
            const iconName = st.icon ?? DEFAULT_ICONS[i % DEFAULT_ICONS.length];
            const iconBg = interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"]);
            const iconColor = textOn(h, accent.main);
            return (
              <V4Card key={i} h={h} accent={accent} style={{ width: cardW, height: cardH, ...e }}>
                <div style={{ height: "100%", padding: "32px 34px 36px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ fontSize: 22, fontWeight: W.bold, letterSpacing: "0.04em", color: textOn(h, accent.main, "rgba(255, 255, 255, 0.85)") }}>{st.step}</div>
                    <div style={{ width: 52, height: 52, borderRadius: 16, backgroundColor: iconBg, display: "flex", alignItems: "center", justifyContent: "center" }}>
                      <V4Icon name={iconName} size={26} color={iconColor} />
                    </div>
                  </div>
                  <div>
                    <div style={{ fontSize: st.desc ? 38 : 40, lineHeight: st.desc ? "50px" : "54px", fontWeight: W.bold, color: textOn(h), ...TEXT }}>{st.title}</div>
                    {st.desc ? <div style={{ marginTop: 14, fontSize: 28, lineHeight: "40px", fontWeight: W.medium, color: textOn(h, V4.sub, "rgba(255, 255, 255, 0.9)"), ...TEXT }}>{st.desc}</div> : null}
                  </div>
                </div>
              </V4Card>
            );
          })}
        </div>
      </div>
    </V4Frame>
  );
};
