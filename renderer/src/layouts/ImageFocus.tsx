import { AbsoluteFill, Audio, Img, interpolateColors, staticFile, useCurrentFrame } from "remotion";
import { useTheme } from "../theme/ThemeContext";
import { FONT_FAMILY } from "../theme/fonts";
import { cueTargetCount } from "../cueTargets";
import { HIGHLIGHT_SCALE, cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";
import { ExTitle } from "../explainer/common";
import { EX } from "../theme/explainer";
import { Placed } from "../placement";

import type { ImageFocusProps } from "../types";

export type { ImageFocusProps };

// 강조 대상 id: 그림 e1, 캡션 e2.. (cue 의 target 이 맞으면 강조)
// 레이아웃은 그림 비율로 고른다 (캡션이 있을 때만):
//   side : 그림 왼쪽, 캡션 오른쪽 열 (일반·세로 그림)
//   stack: 그림이 본문 폭까지 커지고 캡션은 그 아래 가로 한 줄 (가로로 매우 긴 그림)
// 그림은 흐리게 하지 않는다 (내용이 담긴 요소). 강조는 테두리·그림자·살짝 확대로, 흐려지는 쪽은 다른 캡션이다.
// 제목은 설명 화면과 같은 자리·모양(ExTitle). 그림이 작아지지 않게 본문은 제목 바로 아래(간격 40)부터 높이 660:
// 위 284 ~ 아래 944 (예전 배치는 약 355 ~ 995). 1줄 자막 띠 윗변(968)보다 위에서 끝난다.
const CONTENT_TOP = EX.safeTop + EX.titleBarH + EX.titleBarGap + EX.titleLineH + 40; // 284
const CONTENT_H = 660;
const CONTENT_W = 1920 - 160 * 2;
const GAP = 80;
const BORDER = 6;
const CAPTION_COL_MIN = 620; // side 에서 캡션 열이 최소로 가질 폭 (그림 상자는 나머지)
const CAPTION_COL_MAX = 800;
const STACK_CAPTION_H = 120; // stack 에서 캡션 줄 높이 (40px 2줄)
const STACK_GAP = 32;
const STACK_WINS_RATIO = 1.25; // stack 의 그림 면적이 side 의 이 배수 이상일 때만 stack
const MAX_UPSCALE = 2.0; // 작은 원본이 흐려지지 않게 확대 상한
const CAPTION_DIM_OPACITY = 0.5;
const IMAGE_HIGHLIGHT_SCALE = 1 + (HIGHLIGHT_SCALE - 1) * 0.3; // 약 1.024

const resolveImage = (src: string) => (/^https?:\/\//.test(src) ? src : staticFile(src));

// contain: 상자 안에 비율을 유지하며 들어가는 크기 (잘리지 않음, 확대는 MAX_UPSCALE 까지). 테두리가 그림에 붙도록 크기를 직접 계산한다.
export const fit = (w: number, h: number, boxW: number, boxH: number) => {
  const scale = Math.min(boxW / w, boxH / h, MAX_UPSCALE);
  return { width: Math.round(w * scale), height: Math.round(h * scale) };
};

export type ImageFocusLayout = {
  mode: "side" | "stack";
  size: { width: number; height: number };
  captionW: number; // side: 캡션 열 폭
};

// 순수 함수: 그림 크기와 캡션 개수만으로 정한다 (같은 입력이면 같은 결과).
export const chooseLayout = (image: { width: number; height: number }, captions: number): ImageFocusLayout => {
  const inner = BORDER * 2;
  if (captions === 0) {
    return { mode: "side", size: fit(image.width, image.height, CONTENT_W - inner, CONTENT_H - inner), captionW: 0 };
  }
  const side = fit(image.width, image.height, CONTENT_W - CAPTION_COL_MIN - GAP - inner, CONTENT_H - inner);
  const stack = fit(image.width, image.height, CONTENT_W - inner, CONTENT_H - STACK_CAPTION_H - STACK_GAP - inner);
  if (stack.width * stack.height >= STACK_WINS_RATIO * side.width * side.height) {
    return { mode: "stack", size: stack, captionW: 0 };
  }
  const captionW = Math.min(CAPTION_COL_MAX, CONTENT_W - GAP - (side.width + inner));
  return { mode: "side", size: side, captionW };
};

export const ImageFocus = (props: ImageFocusProps) => {
  const { title, image, bullets, audioSrc, durationInSeconds, cues, placement } = props;
  const theme = useTheme();
  const frame = useCurrentFrame();
  const count = cueTargetCount(props); // e1 = 그림
  const state = cueState(frame, count, validCues(cues, count, durationInSeconds));
  const layout = chooseLayout(image, bullets.length);
  const stacked = layout.mode === "stack";
  const enter = fadeUp(frame, 15);
  const h0 = state.highlight[0];

  const picture = (
    <Placed id="image" placement={placement}>
    <div
      style={{
        boxSizing: "content-box",
        width: layout.size.width,
        height: layout.size.height,
        border: `${BORDER}px solid ${interpolateColors(h0, [0, 1], [theme.border, theme.accent])}`,
        boxShadow: `0 ${Math.round(14 * h0)}px ${Math.round(36 * h0)}px rgba(${theme.shadowRgb},${(0.35 * h0).toFixed(3)})`,
        opacity: enter.opacity,
        transform: `${enter.transform} scale(${1 + (IMAGE_HIGHLIGHT_SCALE - 1) * h0})`,
      }}
    >
      <Img src={resolveImage(image.src)} style={{ width: layout.size.width, height: layout.size.height, display: "block" }} />
    </div>
    </Placed>
  );

  const captions = bullets.map((text, i) => {
    const capEnter = fadeUp(frame, 35 + i * 15);
    const h = state.highlight[i + 1];
    return (
      <li
        key={i}
        style={{
          fontSize: stacked ? 40 : 48,
          lineHeight: 1.3,
          color: interpolateColors(h, [0, 1], [theme.text, theme.accent]),
          marginBottom: stacked ? 0 : 40,
          flex: stacked ? 1 : undefined,
          opacity: capEnter.opacity * (1 - (1 - CAPTION_DIM_OPACITY) * state.dim[i + 1]),
          transform: `${capEnter.transform} scale(${1 + (HIGHLIGHT_SCALE - 1) * h})`,
          transformOrigin: "left center",
        }}
      >
        <span style={{ color: theme.accent, marginRight: 20 }}>●</span>
        <span data-slot={`bullets.${i}`}>{text}</span>
      </li>
    );
  });

  return (
    <AbsoluteFill style={{ backgroundColor: EX.bg, fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} placement={placement} />
      {stacked ? (
        <div style={{ position: "absolute", top: CONTENT_TOP, left: EX.padX, width: CONTENT_W, height: CONTENT_H, display: "flex", flexDirection: "column", alignItems: "center" }}>
          <div style={{ height: CONTENT_H - STACK_CAPTION_H - STACK_GAP, display: "flex", alignItems: "center" }}>{picture}</div>
          <Placed id="body" placement={placement}>
          <ul style={{ listStyle: "none", padding: 0, margin: `${STACK_GAP}px 0 0`, width: CONTENT_W, height: STACK_CAPTION_H, display: "flex", gap: 40 }}>
            {captions}
          </ul>
          </Placed>
        </div>
      ) : (
        <div style={{ position: "absolute", top: CONTENT_TOP, left: EX.padX, width: CONTENT_W, display: "flex", alignItems: "center", justifyContent: "center", gap: GAP, height: CONTENT_H }}>
          {picture}
          {bullets.length > 0 ? (
            <Placed id="body" placement={placement}>
            <ul style={{ listStyle: "none", padding: 0, margin: 0, width: layout.captionW }}>{captions}</ul>
            </Placed>
          ) : null}
        </div>
      )}
    </AbsoluteFill>
  );
};
