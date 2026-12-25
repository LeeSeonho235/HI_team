import { interpolate, useCurrentFrame } from "remotion";
import { ENTER_BASE, TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, useCardFill, useCueState, useAppear, type V4Props } from "./common";
import type { FillSpan } from "./motion";
import { iconInScale, lineReach, revealAt } from "./motion";
import { V4Icon, type V4IconName } from "./icons";
import { CONTENT_H, V4, W, iconBgOf, resolveV4Accent, type V4Accent } from "./tokens";
import { V4_STEPS, v4TimelineStep } from "../explainer/textBudget";

const DEFAULT_ICONS: V4IconName[] = ["upload", "edit", "play", "refresh"];

// 단계 원: 흰 원 + 연회색 테두리 + 강조색 번호. 그 단계 카드와 같은 구간(fill)만큼 원(테두리 포함)이 왼쪽부터 강조색으로 채워지고, 채워진 곳만 흰 번호.
const StepDot = ({ size, label, fill, accent }: { size: number; label: string; fill: FillSpan; accent: V4Accent }) => (
  <div
    style={{
      position: "relative",
      width: size,
      height: size,
      borderRadius: size / 2,
      backgroundColor: V4.white,
      border: `2.5px solid ${V4.line}`,
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
    }}
  >
    <span style={{ fontSize: 28, fontWeight: W.bold, color: accent.main }}>{label}</span>
    {fill.r - fill.l > 0.001 ? (
      <div
        aria-hidden
        style={{
          position: "absolute",
          inset: -2.5,
          borderRadius: "50%",
          backgroundColor: accent.main,
          clipPath: `inset(0 ${((1 - fill.r) * 100).toFixed(3)}% 0 ${(fill.l * 100).toFixed(3)}%)`,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <span style={{ fontSize: 28, fontWeight: W.bold, color: V4.white }}>{label}</span>
      </div>
    ) : null}
  </div>
);

// 단계 흐름 타임라인:
// - timelineVariant="horizontal" (기본): 위쪽 진행선 + 가로 단계 카드
// - timelineVariant="vertical"   (변주): 왼쪽 세로 진행선 + 오른쪽 넓은 계단 카드 (한 영상에 흐름 장면이 2번 나올 때 반복 방지)
export const Timeline = ({ title, chip, steps = [], timelineVariant = "horizontal", tones, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = steps.length;
  const state = useCueState(n, cues, durationInSeconds);
  const fills = useCardFill(n, cues, durationInSeconds); // 단계 카드·단계 원: 강조색이 왼쪽부터 채워지고 빠진다 (채워진 곳만 흰 글자, motion.ts fillAt)
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  // 제목 글자 크기: 넘치면 한 단계씩 줄인다 (textBudget.ts). 줄일 필요가 없으면 가로형은 지금처럼 단계마다 설명 유무로 38/40
  const fit = v4TimelineStep(steps.map((s) => s.title), steps.map((s) => s.desc), timelineVariant);
  const firstH = (steps.some((s) => s.desc.trim()) ? V4_STEPS.stepTitleDesc : V4_STEPS.stepTitle)[0].size;
  const hTitle = (desc: string) => (fit.size < firstH ? { size: fit.size, lineH: fit.lineH } : desc ? { size: 38, lineH: 50 } : { size: 40, lineH: 54 });

  const lineP = lineReach(frame, starts); // 진행선은 그 단계를 말할 때 그 단계까지 그려진다 (motion.ts)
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
        <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
        <V4Body placement={placement}>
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
                backgroundColor: accent.end, // 밝은 강조색 단색 (4px 막대라 그라데이션이 필요 없다)
              }}
            />
            {steps.map((_, i) => {
              const e = itemEnter(frame, i, "scale");
              return (
                <div key={i} style={{ height: rowH, display: "flex", alignItems: "center", justifyContent: "center", position: "relative", zIndex: 2, ...e }}>
                  <StepDot size={66} label={nn(i)} fill={fills[i]} accent={accent} />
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
              const iconBg = (on: boolean) => (on ? "rgba(255, 255, 255, 0.20)" : iconBgOf(accent));
              const iconT = `scale(${iconInScale(frame, starts[i]).toFixed(4)})`; // 아이콘은 그 단계가 나타날 때 0.9 -> 1배 (motion.ts)
              const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
              return (
                <V4Card key={i} h={h} lift={false} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: cardW, height: rowH, opacity: e.opacity, transform: combinedT }}>
                  {(on) => (
                    <div style={{ height: "100%", padding: "0 48px", boxSizing: "border-box", display: "flex", alignItems: "center", gap: 36 }}>
                      <div style={{ fontSize: V4.labelText, fontWeight: W.bold, letterSpacing: "0.05em", color: on ? V4.onAccentSub : accent.main, width: 124, flexShrink: 0 }}>{st.step}</div>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: W.bold, color: on ? V4.white : V4.text, ...TEXT }}>{st.title}</div>
                        {st.desc ? (
                          <div style={{ marginTop: 4, fontSize: 28, lineHeight: "38px", fontWeight: W.medium, color: on ? V4.onAccentSub : V4.sub, ...TEXT }}>{st.desc}</div>
                        ) : null}
                      </div>
                      {warn ? (
                        <WarnMark size={58} radius={18} icon={28} />
                      ) : (
                        <div style={{ width: 58, height: 58, borderRadius: 18, backgroundColor: iconBg(on), display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, transform: iconT }}>
                          <V4Icon name={iconName} size={28} color={on ? V4.white : accent.main} />
                        </div>
                      )}
                    </div>
                  )}
                </V4Card>
              );
            })}
          </div>
        </div>
        </V4Body>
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
      <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
      <V4Body placement={placement}>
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
              backgroundColor: accent.end, // 밝은 강조색 단색
            }}
          />
          {steps.map((_, i) => {
            const e = itemEnter(frame, i, "scale");
            return (
              <div key={i} style={{ width: cardW, display: "flex", justifyContent: "center", position: "relative", zIndex: 2, ...e }}>
                <StepDot size={68} label={nn(i)} fill={fills[i]} accent={accent} />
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
            const iconBg = (on: boolean) => (on ? "rgba(255, 255, 255, 0.20)" : iconBgOf(accent));
            const iconT = `scale(${iconInScale(frame, starts[i]).toFixed(4)})`; // 아이콘은 그 단계가 나타날 때 0.9 -> 1배 (motion.ts)
            const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
            return (
              <V4Card key={i} h={h} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: cardW, height: cardH, ...e }}>
                {(on) => (
                  <div style={{ height: "100%", padding: "32px 34px 36px", boxSizing: "border-box", display: "flex", flexDirection: "column", gap: 28 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <div style={{ fontSize: V4.labelText, fontWeight: W.bold, letterSpacing: "0.04em", color: on ? V4.onAccentSub : accent.main }}>{st.step}</div>
                      {warn ? (
                        <WarnMark size={52} radius={16} icon={26} />
                      ) : (
                        <div style={{ width: 52, height: 52, borderRadius: 16, backgroundColor: iconBg(on), display: "flex", alignItems: "center", justifyContent: "center", transform: iconT }}>
                          <V4Icon name={iconName} size={26} color={on ? V4.white : accent.main} />
                        </div>
                      )}
                    </div>
                    <div>
                      <div style={{ fontSize: hTitle(st.desc).size, lineHeight: `${hTitle(st.desc).lineH}px`, fontWeight: W.bold, color: on ? V4.white : V4.text, ...TEXT }}>{st.title}</div>
                      {st.desc ? <div style={{ marginTop: 14, fontSize: 28, lineHeight: "40px", fontWeight: W.medium, color: on ? V4.onAccentSub : V4.sub, ...TEXT }}>{st.desc}</div> : null}
                    </div>
                  </div>
                )}
              </V4Card>
            );
          })}
        </div>
      </div>
      </V4Body>
    </V4Frame>
  );
};
