import { createContext, useContext, type ReactNode } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { V4, V4_ACCENTS, type V4Accent } from "./tokens";

// 첫 장면 퇴장 전용 오프닝 전환 2종 (모두 우->좌 0.8초, 완만한 곡선, 마지막 프레임 순수 배경 #F2F3F7 완결)
export type V4OpeningTransitionKind = "wipe-ribbon" | "band-stack";
export type V4TransitionKind = "slide-left" | "slide-up" | "fade" | "zoom-soft" | V4OpeningTransitionKind;

export const V4_OPENING_TRANSITIONS: readonly V4OpeningTransitionKind[] = ["wipe-ribbon", "band-stack"];

export const isOpeningTransitionKind = (k: string | undefined): k is V4OpeningTransitionKind =>
  k === "wipe-ribbon" || k === "band-stack";

const ENTER_FRAMES = 14;
const EXIT_FRAMES = 10;
const OPENING_EXIT_FRAMES = 24; // 0.8초(30fps 기준)로 여유 있게 흘러가 어지럽지 않도록 조정
const W = 1920;
const H = 1080;
const WIPE_SKEW = 220;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

const V4TransitionCtx = createContext(false);
export const useV4ImmediateHeader = () => useContext(V4TransitionCtx);

const ribbonPolygon = (leftX: number, width: number) => {
  const rightX = leftX + width;
  return `polygon(${(leftX + WIPE_SKEW).toFixed(1)}px 0px, ${(rightX + WIPE_SKEW).toFixed(1)}px 0px, ${rightX.toFixed(1)}px ${H}px, ${leftX.toFixed(1)}px ${H}px)`;
};

// 1) 대각선 2겹 브랜드 리본 (오른쪽 밖 -> 화면 통과 -> 왼쪽 밖)
const DiagonalRibbonOverlay = ({ p, accent }: { p: number; accent: V4Accent }) => {
  if (p <= 0 || p >= 1) return null;
  const x0 = W - (W + 520 + WIPE_SKEW + 60) * p;
  const x1 = W + 110 - (W + 110 + 300 + WIPE_SKEW + 60) * p;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <AbsoluteFill style={{ backgroundColor: accent.tint, clipPath: ribbonPolygon(x0, 520) }} />
      <AbsoluteFill style={{ backgroundColor: accent.main, clipPath: ribbonPolygon(x1, 300) }} />
    </AbsoluteFill>
  );
};

// 2) 3단 수평 시차 스윕 (상·중·하 3개 띠가 미세한 시차로 우->좌 정리)
const BandStackOverlay = ({ rawP, accent }: { rawP: number; accent: V4Accent }) => {
  if (rawP <= 0) return null;
  const bandH = H / 3; // 360px
  const delays = [0, 0.11, 0.22];
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {delays.map((delay, i) => {
        const bp = Easing.inOut(Easing.sin)(clamp01((rawP - delay) / 0.78));
        if (bp <= 0) return null;
        const leadX = W - (W + 320) * bp;
        const bgLeft = leadX + 318;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: 0,
              top: i * bandH,
              width: W,
              height: i < 2 ? bandH + 1 : bandH,
              overflow: "hidden",
            }}
          >
            {bgLeft < W ? (
              <div style={{ position: "absolute", left: Math.floor(bgLeft), top: 0, right: 0, bottom: 0, backgroundColor: V4.bg }} />
            ) : null}
            <div style={{ position: "absolute", left: Math.round(leadX + 108), top: 0, width: 212, bottom: 0, backgroundColor: accent.tint }} />
            <div style={{ position: "absolute", left: Math.round(leadX), top: 0, width: 110, bottom: 0, backgroundColor: accent.main }} />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// v4 전용 장면 전환: 본문 장면은 기존 4종(slide-left, slide-up, fade, zoom-soft)을 유지하고,
// 첫 장면 퇴장 시에만 우->좌 오프닝 전환 2종(wipe-ribbon, band-stack) 중 하나를 자동 배정한다.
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
  const resolvedOut = exitKind ?? kind;
  const isOpeningExit = exit && isOpeningTransitionKind(resolvedOut);
  const exitFrames = isOpeningExit ? OPENING_EXIT_FRAMES : EXIT_FRAMES;
  const outStart = Math.max(0, durationInFrames - exitFrames);

  const inP = enter
    ? interpolate(frame, [0, ENTER_FRAMES], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) })
    : 1;
  const rawOutP = exit
    ? interpolate(frame, [outStart, isOpeningExit ? durationInFrames - 1 : durationInFrames], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 0;
  const outP = isOpeningExit ? Easing.inOut(Easing.sin)(rawOutP) : Easing.in(Easing.cubic)(rawOutP);

  let tx = 0;
  let ty = 0;
  let scale = 1;
  let opacity = 1;

  if (isOpeningExit) {
    if (resolvedOut === "wipe-ribbon") {
      const hide = interpolate(outP, [0.25, 0.65], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
      scale = 1 - 0.008 * hide;
      opacity = inP * (1 - hide);
    } else {
      scale = 1 - 0.008 * outP;
      opacity = inP;
    }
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
        {isOpeningExit && resolvedOut === "wipe-ribbon" ? <DiagonalRibbonOverlay p={outP} accent={accent} /> : null}
        {isOpeningExit && resolvedOut === "band-stack" ? <BandStackOverlay rawP={rawOutP} accent={accent} /> : null}
      </AbsoluteFill>
    </V4TransitionCtx.Provider>
  );
};
