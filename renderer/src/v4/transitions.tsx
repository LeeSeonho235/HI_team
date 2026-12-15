import { createContext, useContext, type ReactNode } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { V4_ACCENTS, type V4Accent } from "./tokens";

export type V4TransitionKind = "slide-left" | "slide-up" | "fade" | "zoom-soft" | "wipe-ribbon";

const ENTER_FRAMES = 14;
const EXIT_FRAMES = 10;
const RIBBON_EXIT_FRAMES = 12;
const W = 1920;
const H = 1080;
const WIPE_SKEW = 300;

const V4TransitionCtx = createContext(false);
export const useV4ImmediateHeader = () => useContext(V4TransitionCtx);

const ribbonPolygon = (leftX: number, width: number) => {
  const rightX = leftX + width;
  return `polygon(${(leftX + WIPE_SKEW).toFixed(1)}px 0px, ${(rightX + WIPE_SKEW).toFixed(1)}px 0px, ${rightX.toFixed(1)}px ${H}px, ${leftX.toFixed(1)}px ${H}px)`;
};

// 첫 장면 퇴장 전용 자체 완결형 2겹 대각선 브랜드 리본 (오른쪽 밖 -> 화면 통과 -> 왼쪽 밖).
// 마지막 프레임은 순수 배경(#F2F3F7)으로 끝나므로 독립 클립 이어 붙이기나 slide_image 인접 시 깜빡이지 않는다.
const DiagonalRibbonOverlay = ({ p, accent }: { p: number; accent: V4Accent }) => {
  if (p <= 0 || p >= 1) return null;
  const x0 = W - (W + 680 + WIPE_SKEW + 80) * p;
  const x1 = W + 180 - (W + 180 + 440 + WIPE_SKEW + 80) * p;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <AbsoluteFill style={{ backgroundColor: accent.tint, clipPath: ribbonPolygon(x0, 680) }} />
      <AbsoluteFill style={{ backgroundColor: accent.main, clipPath: ribbonPolygon(x1, 440) }} />
    </AbsoluteFill>
  );
};

// v4 전용 장면 전환: slide-left(가로 밀기), slide-up(아래→위), fade(부드러운 페이드), zoom-soft(부드러운 확대),
// wipe-ribbon(첫 장면 퇴장 전용 2겹 대각선 브랜드 리본).
export const V4Transition = ({
  kind = "slide-left",
  exitKind,
  enter = true,
  exit = true,
  accent = V4_ACCENTS.lg_red,
  background,
  children,
}: {
  kind?: V4TransitionKind;
  exitKind?: V4TransitionKind;
  enter?: boolean;
  exit?: boolean;
  accent?: V4Accent;
  background?: ReactNode;
  children: ReactNode;
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const isRibbonExit = exit && (exitKind ?? kind) === "wipe-ribbon";
  const exitFrames = isRibbonExit ? RIBBON_EXIT_FRAMES : EXIT_FRAMES;
  const outStart = Math.max(0, durationInFrames - exitFrames);

  const inP = enter ? interpolate(frame, [0, ENTER_FRAMES], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) }) : 1;
  const outP = exit
    ? interpolate(frame, [outStart, isRibbonExit ? durationInFrames - 1 : durationInFrames], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: isRibbonExit ? Easing.inOut(Easing.cubic) : Easing.in(Easing.cubic),
      })
    : 0;

  let tx = 0;
  let ty = 0;
  let scale = 1;
  let opacity = 1;

  if (isRibbonExit) {
    // 첫 장면 진입은 기존 규칙대로 두고, 퇴장 구간만 대각선 리본이 지나가며 깔끔하게 사라진다.
    const hide = interpolate(outP, [0.22, 0.62], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
    scale = 1 - 0.018 * hide;
    opacity = inP * (1 - hide);
  } else if (kind === "slide-left") {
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
        {isRibbonExit ? <DiagonalRibbonOverlay p={outP} accent={accent} /> : null}
      </AbsoluteFill>
    </V4TransitionCtx.Provider>
  );
};
