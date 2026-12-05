import { Easing, interpolate, useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { TEXT, V4Frame, useAppear, type V4Props, V4Body } from "./common";
import { MOTION, revealAt } from "./motion";
import { Icon } from "../icons/Icon";
import { V4Icon } from "./icons";
import { V4, W, resolveV4Accent } from "./tokens";
import { V4_CALLOUT, v4CalloutStep } from "../explainer/textBudget";

// 핵심 1문장 / 주의 배너: 밝은 바탕(V4.bg) 가운데 강조색 단색 카드 + 위쪽 얇은 강조선 (넓은 면 그라데이션·blur 광원 없음, x264 계단 무늬 방지).
// 카드 배치값(위치·크기·안쪽 여백)은 글 한도와 같이 textBudget.ts 의 V4_CALLOUT 에 있다.
export const Callout = ({ chip, bullets, calloutLines, subtitle, tone, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const lines = calloutLines ?? [];
  const fromBullets = (bullets?.length ?? 0) > 0 && bullets?.length === lines.length; // 카드 글이 항목 그대로일 때만 고치기 칸 (항목이 없으면 제목을 그린다)
  const fit = v4CalloutStep(lines, Boolean(subtitle)); // 넘치면 글자 한 단계씩 줄인다 (textBudget.ts)
  const barP = interpolate(frame, [10, 30], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const card = enterV3(frame, 0);
  const starts = useAppear(lines.length, cues, durationInSeconds); // 문장 i 를 말하는 시각 (문장 = e1..eN, motion.ts)
  const warn = tone === "warn"; // 서버 explain_callout tone: warn 이면 경고 빨강 카드 + ⚠ 칩

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      {/* 화면 배치: 카드 한 장(칩·문장·부제)이 한 덩어리 "body" 상자 (v4 강조 장면은 제목 상자가 따로 없다) */}
      <V4Body placement={placement} origin={[V4.padX, V4_CALLOUT.top]}>
      <div
        style={{
          position: "absolute",
          left: V4.padX,
          top: V4_CALLOUT.top,
          width: V4.innerW,
          height: V4_CALLOUT.height,
          boxSizing: "border-box",
          padding: `${V4_CALLOUT.padY}px ${V4_CALLOUT.padX}px`,
          borderRadius: V4.radius,
          backgroundColor: warn ? V4.warn : accent.main,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          textAlign: "center",
          boxShadow: `0 20px 44px rgba(${warn ? "200, 30, 30" : accent.shadowRgb}, 0.18)`,
          ...card,
        }}
      >
        {/* 위쪽 얇은 강조선 (밝은 강조색 단색) */}
        <div style={{ position: "absolute", left: 0, top: 0, width: "100%", height: V4_CALLOUT.line, backgroundColor: warn ? V4.warnLine : accent.end }} />

        {chip ? (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              height: V4_CALLOUT.chipH,
              padding: "0 26px",
              borderRadius: V4_CALLOUT.chipH / 2,
              backgroundColor: "rgba(255, 255, 255, 0.14)",
              border: "1.5px solid rgba(255, 255, 255, 0.28)",
              color: V4.white,
              fontSize: V4.chipText,
              fontWeight: W.medium,
              ...enterV3(frame, 2),
            }}
          >
            {warn ? <Icon name="triangle-alert" size={24} color={V4.white} strokePx={2.4} /> : <V4Icon name="sparkles" size={22} color={V4.white} />}
            {chip}
          </div>
        ) : null}

        <div style={{ marginTop: chip ? V4_CALLOUT.chipGap : 0 }}>
          {lines.map((line, i) => (
            <div
              key={i}
              data-slot={fromBullets ? `bullets.${i}` : undefined}
              style={{
                fontSize: fit.size,
                lineHeight: `${fit.lineH}px`,
                fontWeight: i === lines.length - 1 ? W.bold : W.light,
                letterSpacing: "-0.03em",
                color: V4.white,
                ...TEXT,
                ...enterV3(frame, 8 + i * 7),
                opacity: (MOTION.reveal.placeholder + (1 - MOTION.reveal.placeholder) * revealAt(frame, starts[i])) * enterV3(frame, 8 + i * 7).opacity, // 말하기 전에는 옅게
              }}
            >
              {line}
            </div>
          ))}
        </div>

        <div
          style={{
            marginTop: V4_CALLOUT.barGap,
            width: Math.round(140 * barP),
            height: V4_CALLOUT.barH,
            borderRadius: V4_CALLOUT.barH / 2,
            backgroundColor: "rgba(255, 255, 255, 0.6)",
          }}
        />

        {subtitle ? (
          <div
            style={{
              marginTop: V4_CALLOUT.barGap,
              maxWidth: 1120,
              fontSize: 38,
              lineHeight: `${V4_CALLOUT.subtitleH}px`,
              fontWeight: W.medium,
              color: "rgba(255, 255, 255, 0.82)",
              ...TEXT,
              ...enterV3(frame, 20),
            }}
          >
            {subtitle}
          </div>
        ) : null}
      </div>
      </V4Body>
    </V4Frame>
  );
};
