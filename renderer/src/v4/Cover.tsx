import { useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { TEXT, V4Frame, type V4Props } from "./common";
import { V4, W, resolveV4Accent } from "./tokens";
import { v4CoverStep } from "../explainer/textBudget";

// 표지: 좌상단 브랜드 표시 + 얇고 큰 제목 2줄 + 부제, 오른쪽 흐릿한 그라데이션 원 3개.
const ORBS = [
  { x: 1160, y: 130, d: 640, from: "#F49CB8", to: "#BAC8FF" },
  { x: 1410, y: 450, d: 520, from: "#FF7B9B", to: "#FFC8D7" },
  { x: 1030, y: 540, d: 460, from: "#C8D2FF", to: "#F7BBD1" },
];
const BLUR = 78;

export const Cover = ({ titleLines, subtitle, brand, v4Theme, audioSrc }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const lines = titleLines ?? [];
  const fit = v4CoverStep(lines); // 제목 줄마다 한 줄, 넘치면 한 단계씩 줄인다 (textBudget.ts)
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      {ORBS.map((o, i) => {
        const e = enterV3(frame, i * 4);
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: o.x,
              top: o.y,
              width: o.d,
              height: o.d,
              borderRadius: "50%",
              backgroundImage: `linear-gradient(135deg, ${o.from}, ${o.to})`,
              filter: `blur(${BLUR}px)`,
              opacity: 0.95 * e.opacity,
            }}
          />
        );
      })}
      {brand ? (
        <div
          style={{
            position: "absolute",
            left: V4.padX,
            top: V4.chipTop,
            display: "inline-flex",
            alignItems: "center",
            gap: 12,
            fontSize: 30,
            fontWeight: W.medium,
            letterSpacing: "-0.01em",
            color: V4.sub,
            ...enterV3(frame, 2),
          }}
        >
          <span style={{ width: 12, height: 12, borderRadius: 6, backgroundColor: accent.main }} />
          {brand}
        </div>
      ) : null}
      <div style={{ position: "absolute", left: V4.padX, top: 300, width: 1180 }}>
        {lines.map((t, i) => (
          <div
            key={i}
            style={{
              fontSize: fit.size,
              lineHeight: `${fit.lineH}px`,
              fontWeight: W.light,
              letterSpacing: "-0.03em",
              color: V4.text,
              ...TEXT,
              ...enterV3(frame, 6 + i * 6),
            }}
          >
            {t}
          </div>
        ))}
        {subtitle ? (
          <div
            style={{
              marginTop: 48,
              fontSize: 40,
              lineHeight: "56px",
              fontWeight: W.medium,
              color: V4.sub,
              ...TEXT,
              ...enterV3(frame, 6 + lines.length * 6 + 4),
            }}
          >
            {subtitle}
          </div>
        ) : null}
      </div>
    </V4Frame>
  );
};
