import { AbsoluteFill, Audio, Img, interpolate, interpolateColors, staticFile, useCurrentFrame } from "remotion";
import { COLORS } from "../theme/tokens";
import { FONT_FAMILY } from "../theme/fonts";
import { DIM_OPACITY, HIGHLIGHT_SCALE, cueState, fadeUp, resolveAudio, validCues } from "./TitleBullets";

import type { ImageFocusProps } from "../types";

export type { ImageFocusProps };

// 최소 구현: 제목, 그림(contain), 캡션 0~3개, cue 강조. 다듬기는 이후 PR.
// 강조 대상 id: 그림 e1, 캡션 e2.. (cue 의 target 이 맞으면 강조, 나머지는 흐리게)
const IMAGE_BOX_H = 640;
const CAPTION_COL_W = 620;
const GAP = 80;
const CONTENT_W = 1920 - 160 * 2;
const BORDER = 6;

const resolveImage = (src: string) => (/^https?:\/\//.test(src) ? src : staticFile(src));

// contain: 상자 안에 비율을 유지하며 들어가는 크기 (잘리지 않음). 테두리가 그림에 붙도록 크기를 직접 계산한다.
const fit = (w: number, h: number, boxW: number, boxH: number) => {
  const scale = Math.min(boxW / w, boxH / h);
  return { width: Math.round(w * scale), height: Math.round(h * scale) };
};

export const ImageFocus = ({ title, image, bullets, audioSrc, durationInSeconds, cues }: ImageFocusProps) => {
  const frame = useCurrentFrame();
  const count = bullets.length + 1; // e1 = 그림
  const state = cueState(frame, count, validCues(cues, count, durationInSeconds));
  const boxW = bullets.length > 0 ? CONTENT_W - CAPTION_COL_W - GAP : CONTENT_W;
  const size = fit(image.width, image.height, boxW - BORDER * 2, IMAGE_BOX_H - BORDER * 2);
  const enter = fadeUp(frame, 15);
  const imgOpacity = enter.opacity * (1 - (1 - DIM_OPACITY) * state.dim[0]);
  const imgScale = 1 + (HIGHLIGHT_SCALE - 1) * 0.5 * state.highlight[0];
  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, fontFamily: FONT_FAMILY, padding: "140px 160px" }}>
      <Audio src={resolveAudio(audioSrc)} />
      <div style={{ width: 120, height: 10, backgroundColor: COLORS.accent, marginBottom: 40 }} />
      <h1 style={{ fontSize: 96, fontWeight: 700, color: COLORS.accent, margin: 0, ...fadeUp(frame, 0) }}>{title}</h1>
      <div style={{ display: "flex", alignItems: "center", gap: GAP, marginTop: 40, height: IMAGE_BOX_H }}>
        <div style={{ width: boxW, height: IMAGE_BOX_H, display: "flex", alignItems: "center", justifyContent: "center" }}>
          <div
            style={{
              boxSizing: "content-box",
              width: size.width,
              height: size.height,
              border: `${BORDER}px solid ${interpolateColors(state.highlight[0], [0, 1], ["rgba(128,0,32,0)", COLORS.accent])}`,
              opacity: imgOpacity,
              transform: `${enter.transform} scale(${imgScale})`,
            }}
          >
            <Img src={resolveImage(image.src)} style={{ width: size.width, height: size.height, display: "block" }} />
          </div>
        </div>
        {bullets.length > 0 ? (
          <ul style={{ listStyle: "none", padding: 0, margin: 0, width: CAPTION_COL_W }}>
            {bullets.map((text, i) => {
              const capEnter = fadeUp(frame, 35 + i * 15);
              const h = state.highlight[i + 1];
              const opacity = capEnter.opacity * (1 - (1 - DIM_OPACITY) * state.dim[i + 1]);
              return (
                <li
                  key={i}
                  style={{
                    fontSize: 48,
                    color: interpolateColors(h, [0, 1], [COLORS.text, COLORS.accent]),
                    marginBottom: 40,
                    opacity,
                    transform: `${capEnter.transform} scale(${1 + (HIGHLIGHT_SCALE - 1) * h})`,
                    transformOrigin: "left center",
                  }}
                >
                  <span style={{ color: COLORS.accent, marginRight: 20 }}>●</span>
                  {text}
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};
