import { useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { TEXT, V4Frame, type V4Props } from "./common";
import { Placed } from "../placement";
import { V4, W, resolveV4Accent } from "./tokens";
import { v4CoverStep } from "../explainer/textBudget";

// 표지: 얇고 큰 제목 2줄 + 부제, 오른쪽에 테마색 단색 원 3개 (그라데이션·blur 없음: x264 계단 무늬).
// 원 색: 강조색 옅은 바탕(tint) / 밝은 강조색 / 강조색을 낮은 불투명도로 겹친다.
const ORBS = [
  { x: 1160, y: 130, d: 640, tone: "tint", alpha: 1 },
  { x: 1410, y: 450, d: 520, tone: "end", alpha: 0.18 },
  { x: 1030, y: 540, d: 460, tone: "main", alpha: 0.1 },
] as const;

export const Cover = ({ titleLines, subtitle, brand, v4Theme, audioSrc, placement }: V4Props) => {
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
              backgroundColor: accent[o.tone],
              opacity: o.alpha * e.opacity,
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
      <Placed id="title" placement={placement} fill origin={[V4.padX, 300]}>
      <div style={{ position: "absolute", left: V4.padX, top: 300, width: 1180 }}>
        {/* 제목 줄들 = 화면 글 "title" (adapter 가 제목을 줄로 나눈다) */}
        <div data-slot="title">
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
        </div>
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
      </Placed>
    </V4Frame>
  );
};
