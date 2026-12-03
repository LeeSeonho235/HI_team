import { createContext, useContext, type ReactNode } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export type V4TransitionKind = "slide-left" | "slide-up" | "fade" | "zoom-soft";

const ENTER_FRAMES = 14;
const EXIT_FRAMES = 10;
const V4TransitionCtx = createContext(false);
export const useV4ImmediateHeader = () => useContext(V4TransitionCtx);

// v4 전용 장면 전환: slide-left(가로 밀기), slide-up(아래→위), fade(부드러운 페이드), zoom-soft(부드러운 확대).
export const V4Transition = ({
  kind = "slide-left",
  enter = true,
  exit = true,
  background,
  children,
}: {
  kind?: V4TransitionKind;
  enter?: boolean;
  exit?: boolean;
  background?: ReactNode;
  children: ReactNode;
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const outStart = Math.max(0, durationInFrames - EXIT_FRAMES);

  const inP = enter ? interpolate(frame, [0, ENTER_FRAMES], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) }) : 1;
  const outP = exit ? interpolate(frame, [outStart, durationInFrames], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.in(Easing.cubic) }) : 0;

  let tx = 0;
  let ty = 0;
  let scale = 1;
  let opacity = 1;

  if (kind === "slide-left") {
    tx = (1 - inP) * 1920 - outP * 1920;
  } else if (kind === "slide-up") {
    ty = (1 - inP) * 240 - outP * 140;
    opacity = inP * (1 - outP);
  } else if (kind === "fade") {
    scale = 0.985 + 0.015 * inP - 0.01 * outP;
    opacity = inP * (1 - outP);
  } else if (kind === "zoom-soft") {
    scale = 0.93 + 0.07 * inP + 0.03 * outP;
    opacity = inP * (1 - outP);
  }

  const transforms: string[] = [];
  if (tx !== 0 || ty !== 0) transforms.push(`translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, 0)`);
  if (scale !== 1) transforms.push(`scale(${scale.toFixed(4)})`);

  return (
    <V4TransitionCtx.Provider value={enter}>
      <AbsoluteFill style={{ overflow: "hidden" }}>
        {background}
        <AbsoluteFill
          style={{
            opacity,
            transform: transforms.length > 0 ? transforms.join(" ") : undefined,
          }}
        >
          {children}
        </AbsoluteFill>
      </AbsoluteFill>
    </V4TransitionCtx.Provider>
  );
};
