import { AbsoluteFill, Audio, interpolate, interpolateColors, staticFile, useCurrentFrame } from "remotion";
import { COLORS, FPS } from "../theme/tokens";
import { FONT_FAMILY } from "../theme/fonts";

export type Cue = { t: number; target: string; action: "highlight" };

export type TitleBulletsProps = {
  title: string;
  bullets: [string, string, string];
  audioSrc: string;
  durationInSeconds: number;
  cues?: Cue[];
};

const resolveAudio = (src: string) => (/^https?:\/\//.test(src) ? src : staticFile(src));

const fadeUp = (frame: number, start: number) => ({
  opacity: interpolate(frame, [start, start + 15], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
  transform: `translateY(${interpolate(frame, [start, start + 15], [24, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })}px)`,
});

const CUE_TRANSITION_FRAMES = 9;
const DIM_OPACITY = 0.35;
const HIGHLIGHT_SCALE = 1.08;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

// 유효한 cue만 남긴다: 알 수 없는 target, 영상 길이를 벗어난 t, 지원하지 않는 action은 무시.
const validCues = (cues: Cue[] | undefined, count: number, durationInSeconds: number) =>
  (cues ?? [])
    .filter(
      (c) =>
        c &&
        c.action === "highlight" &&
        typeof c.t === "number" &&
        Number.isFinite(c.t) &&
        c.t >= 0 &&
        c.t < durationInSeconds &&
        Array.from({ length: count }, (_, i) => `e${i + 1}`).includes(c.target),
    )
    .map((c, order) => ({ ...c, order }))
    .sort((a, b) => a.t - b.t || a.order - b.order);

// 글머리별 강조도 h(0~1)와 흐림 정도 dim(0~1)을 프레임에서 계산한다.
const cueState = (frame: number, count: number, cues: ReturnType<typeof validCues>) => {
  const started = cues.filter((c) => c.t * FPS <= frame);
  if (started.length === 0) return { highlight: Array(count).fill(0), dim: Array(count).fill(0) };
  const cur = started[started.length - 1];
  const prev = started.length > 1 ? started[started.length - 2] : null;
  const p = clamp01((frame - cur.t * FPS) / CUE_TRANSITION_FRAMES);
  const a = prev ? 1 : p;
  const highlight = Array.from({ length: count }, (_, i) => {
    const id = `e${i + 1}`;
    return (cur.target === id ? p : 0) + (prev && prev.target === id && cur.target !== id ? 1 - p : 0);
  });
  return { highlight, dim: highlight.map((h) => a * (1 - h)) };
};

export const TitleBullets = ({ title, bullets, audioSrc, durationInSeconds, cues }: TitleBulletsProps) => {
  const frame = useCurrentFrame();
  const state = cueState(frame, bullets.length, validCues(cues, bullets.length, durationInSeconds));
  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={{ width: 120, height: 10, backgroundColor: COLORS.accent, marginBottom: 40 }} />
      <h1 style={{ fontSize: 96, fontWeight: 700, color: COLORS.accent, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
      <ul style={{ listStyle: "none", padding: 0, margin: "80px 0 0" }}>
        {bullets.map((text, i) => {
          const enter = fadeUp(frame, 20 + i * 15);
          const h = state.highlight[i];
          const opacity = enter.opacity * (1 - (1 - DIM_OPACITY) * state.dim[i]);
          const scale = 1 + (HIGHLIGHT_SCALE - 1) * h;
          return (
            <li
              key={i}
              style={{
                fontSize: 56,
                fontWeight: 400,
                color: interpolateColors(h, [0, 1], [COLORS.text, COLORS.accent]),
                marginBottom: 48,
                opacity,
                transform: `${enter.transform} scale(${scale})`,
                transformOrigin: "left center",
              }}
            >
              <span style={{ color: COLORS.accent, marginRight: 24 }}>●</span>
              {text}
            </li>
          );
        })}
      </ul>
    </AbsoluteFill>
  );
};
