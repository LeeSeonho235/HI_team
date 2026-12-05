import { Easing, interpolate, useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { TEXT, V4Frame, type V4Props } from "./common";
import { V4Icon } from "./icons";
import { V4, W, cardGradient, resolveV4Accent } from "./tokens";
import { v4CalloutStep } from "../explainer/textBudget";

// 핵심 1문장 / 주의 배너 (다크 배경 환기형): 밝은 벤토 장면 사이에 시각적 리듬(강약)을 주는 중앙 정렬 화면.
export const Callout = ({ chip, calloutLines, subtitle, v4Theme, audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const lines = calloutLines ?? [];
  const fit = v4CalloutStep(lines, Boolean(subtitle)); // 넘치면 글자 한 단계씩 줄인다 (textBudget.ts)
  const barP = interpolate(frame, [10, 30], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  return (
    <V4Frame
      audioSrc={audioSrc}
      style={{
        backgroundImage: "linear-gradient(135deg, #0B1224 0%, #162038 100%)",
      }}
    >
      {/* 은은한 배경 포인트 광원 */}
      <div
        style={{
          position: "absolute",
          left: "50%",
          top: 260,
          width: 820,
          height: 440,
          marginLeft: -410,
          borderRadius: "50%",
          backgroundImage: cardGradient(accent),
          filter: "blur(140px)",
          opacity: 0.24,
        }}
      />

      <div
        style={{
          position: "absolute",
          left: V4.padX,
          top: 210,
          width: V4.innerW,
          height: 620,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          textAlign: "center",
        }}
      >
        {chip ? (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              height: 52,
              padding: "0 26px",
              borderRadius: 26,
              backgroundColor: "rgba(255, 255, 255, 0.10)",
              border: "1.5px solid rgba(255, 255, 255, 0.20)",
              color: V4.white,
              fontSize: V4.chipText,
              fontWeight: W.medium,
              ...enterV3(frame, 2),
            }}
          >
            <V4Icon name="sparkles" size={22} color={accent.end} />
            {chip}
          </div>
        ) : null}

        <div style={{ marginTop: 44 }}>
          {lines.map((line, i) => (
            <div
              key={i}
              style={{
                fontSize: fit.size,
                lineHeight: `${fit.lineH}px`,
                fontWeight: i === lines.length - 1 ? W.bold : W.light,
                letterSpacing: "-0.03em",
                color: V4.white,
                ...TEXT,
                ...enterV3(frame, 8 + i * 7),
              }}
            >
              {line}
            </div>
          ))}
        </div>

        <div
          style={{
            marginTop: 44,
            width: Math.round(140 * barP),
            height: 6,
            borderRadius: 3,
            backgroundImage: cardGradient(accent),
          }}
        />

        {subtitle ? (
          <div
            style={{
              marginTop: 34,
              maxWidth: 1120,
              fontSize: 38,
              lineHeight: "54px",
              fontWeight: W.medium,
              color: "rgba(255, 255, 255, 0.72)",
              ...TEXT,
              ...enterV3(frame, 20),
            }}
          >
            {subtitle}
          </div>
        ) : null}
      </div>
    </V4Frame>
  );
};
