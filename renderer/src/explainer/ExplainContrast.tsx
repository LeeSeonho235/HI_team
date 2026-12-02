import { AbsoluteFill, Audio, interpolate, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon, isIconName } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { ExTitle, appearFrame, dimmed, progress } from "./common";
import { Placed } from "../placement";
import { contrastStep } from "./textBudget";

import { CARD, LIFT, liftShadow, boxCardStyle, cardStyle, exRootBg, isLayoutV3, enterV3 } from "./v3";
import type { ExplainContrastProps } from "../types";

export type { ExplainContrastProps };

// 설명형: 전/후 비교. 왼쪽 상자 = 잘못된 예(e1, 회색), 가운데 화살표, 오른쪽 상자 = 올바른 예(e2, 포인트 색). 빨강은 쓰지 않는다.
// 왼쪽 상자는 자기 큐 시각에 나타나고, 오른쪽은 큐 시각에 화살표가 그려지고(12프레임) 6프레임 뒤 나타난다 (explain_flow 와 같은 방식).
// 상자 맨 위 줄: 선 아이콘 + 칸 라벨(labels, 마커 없음, 없으면 "잘못된 예"/"올바른 예", 40px 한 줄). 그 아래 전·후 글.
// 아이콘이 없거나(null·목록 밖) 생략되면 왼쪽 "x", 오른쪽 "circle-check" (server/pipeline/scenes_to_pptx.py 와 같은 기본값).
// 상자 배경: 왼쪽은 아주 옅은 회색, 오른쪽은 포인트 색을 흰색에 8% 섞은 색 (글 #1A1A1A 와 대비가 충분하도록 옅게).
// 글자 크기는 textBudget.ts 의 contrastStep: 48 -> 44 -> 40px, 칸마다 3줄(단어 중간 끊김 없이), 두 칸에 한 크기.
// 상자 높이는 3줄(60) 기준으로 고정 332px: 위 462, 아래 794, 막대 아래 816 (자막 띠 윗변 914, 내용 한도 898).
// 지금 말하는 칸은 상자 아래 막대가 그려진다.
export const DEFAULT_LABELS = ["잘못된 예", "올바른 예"] as const; // server/media/templates.py CONTRAST_DEFAULT_LABELS 와 같다
export const DEFAULT_ICONS = ["x", "circle-check"] as const;
const LEFT_BG = "#F3F4F6";
const RIGHT_TINT = 0.08;
// #RRGGBB 를 흰색과 섞는다 (a = 색의 비율). 형식이 다르면 흰 배경.
const tint = (hex: string, a: number) => {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!m) return EX.bg;
  const mix = (h: string) => Math.round(255 - (255 - parseInt(h, 16)) * a);
  return `rgb(${mix(m[1])}, ${mix(m[2])}, ${mix(m[3])})`;
};
const CENTER_Y = Math.round((EX_BODY_TOP + EX.safeBottom) / 2); // 628
const BOX_W = 752;
const GAP = 96; // 상자 사이 (화살표 64 + 양쪽 16)
const PAD = 28;
const HEAD_H = 64; // 아이콘 크기(EX.iconBox)와 같음
const HEAD_GAP = 24;
const LABEL_GAP = 20;
const LABEL_SIZE = 40;
const LABEL_LINE_H = 52;
const MAX_LINES = 3;
const LINE_H_MAX = 60; // 가장 큰 단계의 줄 높이 (상자 높이 고정용)
const BOX_H = 2 * (PAD + EX.lineStroke) + HEAD_H + HEAD_GAP + MAX_LINES * LINE_H_MAX; // 332
const TOP = CENTER_Y - BOX_H / 2; // 462
const ARROW_GAP = 12; // 가운데 칸 96 = 12 + 화살표 72 + 12
const ARROW_HEAD = 22;
const ARROW_STROKE = 6;
const BAR_H = 6;
const BAR_GAP = 16;
const ARROW_FRAMES = 12;
const STEP_DELAY = 6;
const ENTER_STAGGER = 15;

export const ExplainContrast = ({ title, label, bullets, labels, icons, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainContrastProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const step = contrastStep(bullets);
  const labelAt = (i: number) => (Array.isArray(labels) && typeof labels[i] === "string" && labels[i].trim() ? labels[i] : DEFAULT_LABELS[i] ?? "");
  const colorAt = (i: number) => (i === 0 ? EX.subText : theme.primary);
  const left = (i: number) => EX.padX + i * (BOX_W + GAP);
  const startAt = (i: number) => appearFrame(valid, i, 24 + i * ENTER_STAGGER);
  const arrowP = n > 1 ? progress(frame, startAt(1), ARROW_FRAMES) : 0;
  const x0 = left(0) + BOX_W + ARROW_GAP;
  const x1 = left(1) - ARROW_GAP;
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, TOP]}>
      <svg width={1920} height={1080} style={{ position: "absolute", left: 0, top: 0 }} fill="none">
        {arrowP > 0 ? (
          <g stroke={theme.primary} strokeWidth={ARROW_STROKE} strokeLinecap="round" strokeLinejoin="round" opacity={dimmed(state.dim[1] ?? 0)}>
            <path d={`M${x0} ${CENTER_Y}L${x1} ${CENTER_Y}`} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - arrowP} />
            <path
              d={`M${x1 - ARROW_HEAD * 0.75} ${CENTER_Y - ARROW_HEAD}L${x1} ${CENTER_Y}L${x1 - ARROW_HEAD * 0.75} ${CENTER_Y + ARROW_HEAD}`}
              opacity={interpolate(arrowP, [0.75, 1], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })}
            />
          </g>
        ) : null}
      </svg>
      {bullets.slice(0, 2).map((text, i) => {
        const enter = enterAt(frame, startAt(i) + (i === 0 ? 0 : STEP_DELAY));
        const color = colorAt(i);
        const icon = isIconName(icons?.[i]) ? icons?.[i] : DEFAULT_ICONS[i];
        return (
          <div
            key={i}
            style={{ position: "absolute", left: left(i), top: TOP, width: BOX_W, opacity: enter.opacity * dimmed(state.dim[i]), transform: v3 ? `${enter.transform} translateY(${(-LIFT * state.highlight[i]).toFixed(3)}px)` : enter.transform }}
          >
            <div
              style={{
                boxSizing: "border-box",
                width: BOX_W,
                height: BOX_H,
                padding: PAD,
                border: `${EX.lineStroke}px solid ${color}`,
                borderRadius: 24,
                backgroundColor: i === 0 ? LEFT_BG : tint(theme.primary, RIGHT_TINT),
                overflow: "hidden",
                // 버전 3: 같은 크기·바탕의 카드 (테두리 4 -> 2px, 줄어든 만큼 안쪽 여백에 더함) + 그림자
                ...(v3 ? { ...boxCardStyle(color, i === 0 ? LEFT_BG : tint(theme.primary, RIGHT_TINT)), boxShadow: cardStyle().boxShadow + liftShadow(state.highlight[i]), padding: PAD + EX.lineStroke - CARD.boxBorderW } : {}),
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: LABEL_GAP, height: HEAD_H, marginBottom: HEAD_GAP }}>
                <div style={{ width: EX.iconBox, height: EX.iconBox, flexShrink: 0 }}>
                  <Icon name={icon} size={EX.iconBox} color={color} strokePx={EX.iconStrokePx} />
                </div>
                <div data-slot={`labels.${i}`}
                  style={{
                    fontSize: LABEL_SIZE,
                    lineHeight: `${LABEL_LINE_H}px`,
                    fontWeight: 700,
                    color,
                    whiteSpace: "nowrap",
                    overflow: "hidden",
                  }}
                >
                  {labelAt(i)}
                </div>
              </div>
              <div data-slot={`bullets.${i}`}
                style={{
                  fontSize: step.size,
                  lineHeight: `${step.lineH}px`,
                  fontWeight: 500,
                  color: EX.text,
                  wordBreak: "keep-all",
                  overflowWrap: "anywhere",
                }}
              >
                {text}
              </div>
            </div>
            <div
              style={{
                margin: `${BAR_GAP}px auto 0`,
                width: `${(state.highlight[i] * 100).toFixed(3)}%`,
                height: BAR_H,
                borderRadius: BAR_H / 2,
                backgroundColor: color,
              }}
            />
          </div>
        );
      })}
      </Placed>
    </AbsoluteFill>
  );
};
