import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { ENTER_BASE, TEXT, V4Card, V4Frame, V4Header, itemEnter, nn, textOn, useCueState, type V4Props } from "./common";
import { V4Icon, type V4IconName } from "./icons";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";

const DEFAULT_ICONS: V4IconName[] = ["upload", "edit", "play", "refresh"];

// 단계 흐름 타임라인 (새 템플릿 시안): 위쪽 진행선과 단계 번호 + 아래쪽 아이콘 포함 벤토 카드.
// 원이 완전히 나타난 뒤 연결선이 그려져 등장 순간 선 비침이 없다.
export const Timeline = ({ title, chip, steps = [], cues, durationInSeconds, v4Theme, audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = steps.length;
  const state = useCueState(n, cues, durationInSeconds);
  const cardW = Math.floor((V4.innerW - (n - 1) * V4.gap) / Math.max(n, 1));
  const trackH = 84;
  const cardH = CONTENT_H - trackH - 28;

  // 연결선: 첫 원이 불투명하게 자리 잡은 뒤(ENTER_BASE + 12) 왼쪽에서 오른쪽으로 이어진다.
  const lineP = interpolate(frame, [ENTER_BASE + 12, ENTER_BASE + 36], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const trackOp = interpolate(frame, [ENTER_BASE + 10, ENTER_BASE + 20], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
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
