import { AbsoluteFill, Audio, interpolate, staticFile, useCurrentFrame } from "remotion";
import { COLORS } from "../theme/tokens";
import { FONT_FAMILY } from "../theme/fonts";

export type TitleBulletsProps = {
  title: string;
  bullets: [string, string, string];
  audioSrc: string;
  durationInSeconds: number;
};

const resolveAudio = (src: string) => (/^https?:\/\//.test(src) ? src : staticFile(src));

const fadeUp = (frame: number, start: number) => ({
  opacity: interpolate(frame, [start, start + 15], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
  transform: `translateY(${interpolate(frame, [start, start + 15], [24, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })}px)`,
});

export const TitleBullets = ({ title, bullets, audioSrc }: TitleBulletsProps) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={{ width: 120, height: 10, backgroundColor: COLORS.accent, marginBottom: 40 }} />
      <h1 style={{ fontSize: 96, fontWeight: 700, color: COLORS.accent, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
      <ul style={{ listStyle: "none", padding: 0, margin: "80px 0 0" }}>
        {bullets.map((text, i) => (
          <li
            key={i}
            style={{ fontSize: 56, fontWeight: 400, color: COLORS.text, marginBottom: 48, ...fadeUp(frame, 20 + i * 15) }}
          >
            <span style={{ color: COLORS.accent, marginRight: 24 }}>●</span>
            {text}
          </li>
        ))}
      </ul>
    </AbsoluteFill>
  );
};
