import { useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { TEXT, V4Frame, type V4Props } from "./common";
import { Placed } from "../placement";
import { V4, W, resolveV4Accent } from "./tokens";
import { orbitSweep } from "./motion";
import { charEm, v4CoverStep } from "../explainer/textBudget";

// 표지: 굵은 큰 제목 2줄 + 부제, 오른쪽에 테마색 장식 (옅은 큰 원 1개 + 얇은 궤도선 1개 + 궤도 위 작은 원 2개).
// 단색만 쓴다 (그라데이션·blur 없음: x264 계단 무늬). 색: 큰 원 end 를 옅게(배경과 구분되는 정도), 궤도선 end 옅게, 큰 점 main, 작은 점 end.
// 장식은 오른쪽 끝(궤도 오른쪽 1870)을 고정하고, 제목·부제의 예상 오른쪽 끝 + 48 보다 색 칠한 원이 오른쪽에 오도록 작게 한다 (최소 0.75배).
// 글자 위를 지날 수 있는 것은 얇은 궤도선뿐이고, 장식은 글 뒤에 그린다. props 와 프레임으로만 정한다 (같은 입력이면 같은 화면).
// 궤도 위 작은 원 2개는 장면 내내 시계 반대 방향으로 천천히 돈다 (초당 2.5도, 최대 70도, motion.ts orbitSweep).
// 큰 점은 오른쪽 위(-40도)에서 위쪽으로 (-110도까지: 큰 원 왼쪽 끝보다 오른쪽이라 제목과 떨어져 있다),
// 작은 점은 왼쪽 아래(125도)에서 아래쪽을 지나 오른쪽 아래로 (55도까지: 궤도 맨 아래 y 820 + 반지름 46 = 866, 자막 띠 968 위).
const DECO = {
  right: 1870, // 궤도 오른쪽 끝 x
  cy: 480,
  orbitR: 340,
  orbitLine: 2,
  orbitOpacity: 0.4,
  discOpacity: 0.13, // 큰 원: 밝은 강조색(end)을 이만큼 (tint 보다 조금 진하게, 다섯 테마 모두 은은하게)
  discR: 250, // 옅은 큰 원 반지름
  dots: [
    { angle: -40, r: 76, tone: "main" }, // 오른쪽 위 큰 점
    { angle: 125, r: 46, tone: "end" }, // 왼쪽 아래 작은 점
  ],
  textGap: 48,
  minScale: 0.75,
} as const;
const TITLE_LEFT = V4.padX;
const TITLE_TOP = 300;
const TITLE_W = 1180; // textBudget.ts v4CoverStep 의 폭
const SUB_SIZE = 40;

// 한 줄 글의 예상 폭(px). 추정 폭(textBudget.ts charEm: 한글 0.88, 라틴·숫자 1)은 Pretendard Bold 실측 이상이라 넉넉하다. 글 칸 폭을 넘으면 칸 폭.
const lineW = (t: string, size: number) => Math.min(TITLE_W, Array.from(t).reduce((w, ch) => w + charEm(ch), 0) * size);

export const decoScale = (lines: string[], titleSize: number, subtitle?: string) => {
  const textRight = TITLE_LEFT + Math.max(0, ...lines.map((t) => lineW(t, titleSize)), subtitle ? lineW(subtitle, SUB_SIZE) : 0) + DECO.textGap;
  // 색 칠한 원 중 가장 왼쪽 = 옅은 큰 원의 왼쪽 끝 = right - (orbitR + discR) x s (작은 점은 궤도 위라 그보다 오른쪽이거나 글 아래)
  const s = (DECO.right - textRight) / (DECO.orbitR + DECO.discR);
  return Math.max(DECO.minScale, Math.min(1, s));
};

export const Cover = ({ titleLines, subtitle, brand, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const lines = titleLines ?? [];
  const fit = v4CoverStep(lines); // 제목 줄마다 한 줄, 넘치면 한 단계씩 줄인다 (textBudget.ts)
  const s = decoScale(lines, fit.size, subtitle);
  const cx = DECO.right - DECO.orbitR * s;
  const cy = DECO.cy;
  const orbitR = DECO.orbitR * s;
  const discR = DECO.discR * s;
  const toneColor = { main: accent.main, end: accent.end } as const;
  const discIn = enterV3(frame, 0);
  const discEnter = { ...discIn, opacity: DECO.discOpacity * discIn.opacity };
  const orbitIn = enterV3(frame, 4);
  const orbitEnter = { ...orbitIn, opacity: DECO.orbitOpacity * orbitIn.opacity }; // 궤도선은 밝은 강조색(end)을 옅게
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      {/* 장식 (글 뒤) */}
      <div
        style={{
          position: "absolute",
          left: cx - discR,
          top: cy - discR,
          width: discR * 2,
          height: discR * 2,
          borderRadius: "50%",
          backgroundColor: accent.end,
          ...discEnter,
        }}
      />
      <div
        style={{
          position: "absolute",
          left: cx - orbitR,
          top: cy - orbitR,
          width: orbitR * 2,
          height: orbitR * 2,
          boxSizing: "border-box",
          borderRadius: "50%",
          border: `${DECO.orbitLine}px solid ${accent.end}`,
          ...orbitEnter,
        }}
      />
      {DECO.dots.map((d, i) => {
        const rad = ((d.angle - orbitSweep(frame)) * Math.PI) / 180;
        const r = d.r * s;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: cx + orbitR * Math.cos(rad) - r,
              top: cy + orbitR * Math.sin(rad) - r,
              width: r * 2,
              height: r * 2,
              borderRadius: "50%",
              backgroundColor: toneColor[d.tone],
              ...enterV3(frame, 8 + i * 4),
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
      <Placed id="title" placement={placement} fill origin={[V4.padX, TITLE_TOP]}>
      <div style={{ position: "absolute", left: TITLE_LEFT, top: TITLE_TOP, width: TITLE_W }}>
        {/* 제목 줄들 = 화면 글 "title" (adapter 가 제목을 줄로 나눈다) */}
        <div data-slot="title">
        {lines.map((t, i) => (
          <div
            key={i}
            style={{
              fontSize: fit.size,
              lineHeight: `${fit.lineH}px`,
              fontWeight: W.bold,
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
              fontSize: SUB_SIZE,
              lineHeight: "56px",
              fontWeight: W.medium,
              color: V4.subOnBg,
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
