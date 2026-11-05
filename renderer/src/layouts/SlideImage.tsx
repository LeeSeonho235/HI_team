import { AbsoluteFill, Audio, Img, interpolateColors, staticFile, useCurrentFrame } from "remotion";
import { useTheme } from "../theme/ThemeContext";
import { cueTargetCount } from "../cueTargets";
import { fadeUp, cueState, resolveAudio, validCues } from "./TitleBullets";
import { subtitleTop } from "../subtitle/Subtitle";

import type { SlideImageProps, SubtitleStyle } from "../types";

export type { SlideImageProps };

// 원본 슬라이드 그림(original 모드, Architecture 4.1): 표·도형이 많아 다시 그리기 어려운 슬라이드를 원본 그대로 보여 준다.
// 슬라이드 그림이 e1, 강조 항목이 e2.. 이고 regions[i] 는 항목 i 의 영역 [x, y, w, h] (원본 슬라이드를 1920x1080 으로 본 픽셀).
// 대본이 항목을 말하면(cue) 그 영역만 밝게 남기고 나머지를 어둡게 덮으며(스포트라이트) 그 영역 쪽으로 살짝 확대한다.
// 제목은 그리지 않는다 (원본 슬라이드에 이미 있다). 영역이 없거나 잘못된 항목은 강조 없이 넘어간다.
const MARGIN = 48; // 슬라이드 둘레 여백 (테두리 포함)
const BORDER = 4;
const CANVAS_W = 1920; // regions 좌표의 기준 (server/media/pptx_parse.py 의 CANVAS)
const CANVAS_H = 1080;
const ZOOM = 1.12; // 영역 강조 때 최대 확대 (클수록 가장자리가 많이 잘린다)
const SPOT_DIM = 0.55; // 영역 밖을 덮는 어두움
const SPOT_PAD = 16; // 영역 둘레 여유 (원본 픽셀)

const resolveImage = (src: string) => (/^https?:\/\//.test(src) ? src : staticFile(src));

// 순수 함수: 슬라이드 그림이 들어갈 크기 (비율 유지, 여백 안, 잘리지 않음)
// 자막이 있으면 그림을 자막 띠(1줄) 윗변 subtitleTop 위까지만 그린다: 기본 크기 968, 자막 크기를 키우면 그만큼 그림이 작아진다
export const slideBox = (w: number, h: number, subtitles = false, style?: SubtitleStyle) => {
  const boxW = 1920 - MARGIN * 2 - BORDER * 2;
  const boxH = (subtitles ? subtitleTop(style) : 1080) - MARGIN * 2 - BORDER * 2;
  const scale = Math.min(boxW / w, boxH / h);
  return { width: Math.round(w * scale), height: Math.round(h * scale) };
};

type Region = [number, number, number, number];

// 쓸 수 있는 영역만: 숫자 4개, 폭·높이 양수, 캔버스 안과 겹침. 아니면 null (그 항목은 강조만 없이 넘어간다)
export const validRegion = (r: unknown): Region | null => {
  if (!Array.isArray(r) || r.length !== 4 || !r.every((v) => typeof v === "number" && Number.isFinite(v))) return null;
  const [x, y, w, h] = r as number[];
  if (w <= 0 || h <= 0 || x >= CANVAS_W || y >= CANVAS_H || x + w <= 0 || y + h <= 0) return null;
  return [x, y, w, h];
};

export const SlideImage = (props: SlideImageProps) => {
  const { image, bullets, regions, audioSrc, durationInSeconds, cues, subtitles, subtitleStyle } = props;
  const withSubs = (subtitles?.length ?? 0) > 0;
  const theme = useTheme();
  const frame = useCurrentFrame();
  const count = cueTargetCount(props); // e1 = 슬라이드 전체
  const state = cueState(frame, count, validCues(cues, count, durationInSeconds));
  const size = slideBox(image.width, image.height, withSubs, subtitleStyle);
  const sx = size.width / CANVAS_W;
  const sy = size.height / CANVAS_H;
  const enter = fadeUp(frame, 0);

  // 지금 가장 강한 영역 강조 (전환 중에는 두 영역이 섞이지 않게 더 강한 쪽 하나만)
  let active: { region: Region; h: number } | null = null;
  bullets.forEach((_, i) => {
    const region = validRegion(regions?.[i]);
    const h = state.highlight[i + 1];
    if (region && h > 0 && (!active || h > active.h)) active = { region, h };
  });
  const spot = active as { region: Region; h: number } | null;
  const h = spot ? spot.h : 0;
  const [rx, ry, rw, rh] = spot
    ? [spot.region[0] - SPOT_PAD, spot.region[1] - SPOT_PAD, spot.region[2] + SPOT_PAD * 2, spot.region[3] + SPOT_PAD * 2]
    : [0, 0, 0, 0];
  const originX = spot ? (rx + rw / 2) * sx : size.width / 2;
  const originY = spot ? (ry + rh / 2) * sy : size.height / 2;
  const scale = 1 + (ZOOM - 1) * h;
  const h0 = state.highlight[0];

  return (
    <AbsoluteFill
      style={{ backgroundColor: theme.bg, alignItems: "center", justifyContent: "center", paddingBottom: withSubs ? 1080 - subtitleTop(subtitleStyle) : 0 }}
    >
      <Audio src={resolveAudio(audioSrc)} />
      <div
        style={{
          boxSizing: "content-box",
          width: size.width,
          height: size.height,
          border: `${BORDER}px solid ${interpolateColors(h0, [0, 1], [theme.border, theme.accent])}`,
          overflow: "hidden",
          position: "relative",
          opacity: enter.opacity,
        }}
      >
        <div
          style={{
            width: size.width,
            height: size.height,
            transform: `scale(${scale})`,
            transformOrigin: `${originX}px ${originY}px`,
            position: "relative",
          }}
        >
          <Img src={resolveImage(image.src)} style={{ width: size.width, height: size.height, display: "block" }} />
          {spot ? (
            <svg width={size.width} height={size.height} style={{ position: "absolute", left: 0, top: 0 }}>
              <path
                fillRule="evenodd"
                fill={`rgba(0,0,0,${(SPOT_DIM * h).toFixed(3)})`}
                d={`M0 0H${size.width}V${size.height}H0Z M${rx * sx} ${ry * sy}h${rw * sx}v${rh * sy}h${-rw * sx}Z`}
              />
              <rect
                x={rx * sx}
                y={ry * sy}
                width={rw * sx}
                height={rh * sy}
                fill="none"
                stroke={theme.accent}
                strokeWidth={4 / scale}
                opacity={h}
                rx={8}
              />
            </svg>
          ) : null}
        </div>
      </div>
    </AbsoluteFill>
  );
};
