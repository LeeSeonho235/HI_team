import type { CSSProperties, ReactNode } from "react";
import { AbsoluteFill, Audio, Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { cueState, resolveAudio, validCues } from "../layouts/TitleBullets";
import { ENTER, enterV3 } from "../explainer/v3";
import type { Cue, ExplainCell, SceneBaseProps } from "../types";
import { Icon } from "../icons/Icon";
import { Placed } from "../placement";
import { V4_FONT, ensureV4Fonts } from "./fonts";
import { MOTION, appearStarts, bandAt, bandsAt, cardScale, fillAt, skeletonStart, type BandRect, type FillSpan } from "./motion";
import type { V4IconName } from "./icons";
import { V4, W, resolveV4Accent, type V4Accent } from "./tokens";
import { v4TitleStep } from "../explainer/textBudget";
import { useV4ImmediateHeader, type V4TransitionKind } from "./transitions";

// 시연 fixture 가 넘기는 props (서버 계약 밖). template 은 기존 이름(section_title·explain_lines)을 쓰고, 모습은 v4 로 고른다.
export type V4Kind =
  | "cover"
  | "list_red"
  | "columns"
  | "bento"
  | "big_numbers"
  | "bar_chart"
  | "donut_chart"
  | "line_chart"
  | "callout"
  | "timeline"
  | "compare"
  | "label_rows"
  | "fanout"
  | "table";
export type V4EnterStyle = "up" | "left" | "scale";
export type V4TimelineVariant = "horizontal" | "vertical";
export type V4FanoutVariant = "left" | "top";

export type V4BarItem = { label: string; value: number; max?: number; unit: string; note?: string };
export type V4DonutItem = { label: string; value: number; unit: string; note?: string };
// 꺾은선 점 하나: label = 시기 이름 (원문 그대로, "1분기"), num = 원문의 숫자 글 ("1,250,000"·"3.5"), value = 그 값
export type V4LinePoint = { label: string; value: number; num: string; unit: string };
export type V4StepItem = { step: string; title: string; desc: string; icon?: V4IconName };
export type V4CompareSide = { badge: string; heading: string; items: string[] };
// 좌우 비교의 모양 (adapter 가 칸 라벨로 정한다. 없으면 change):
// change = 전 -> 후 (꼬리표·가운데 화살표·오른쪽 강조), right_wrong = 나쁜 예/좋은 예 (꼬리표·오른쪽 강조, 화살표 없음),
// parallel = 나란한 두 가지 (꼬리표·화살표 없이 두 칸을 같은 모양으로)
export type V4CompareMode = "change" | "right_wrong" | "parallel";
export type V4FanoutBranch = { text: string; icon?: V4IconName };
export type V4TableData = {
  columns: string[];
  rows: string[];
  texts?: string[][];
  cells?: ExplainCell[][];
};

export type V4Props = SceneBaseProps & {
  template?: string;
  layoutVersion: 4;
  v4: V4Kind;
  v4Theme?: string; // 선택 테마 ID ("lg_red" | "navy" | "teal" | "orange" | "burgundy")
  transition?: V4TransitionKind;
  enterStyle?: V4EnterStyle;
  slideIn?: boolean;
  slideOut?: boolean;
  chip?: string; // 머리 알약 칩 글 ("제작 한도")
  brand?: string; // 표지 좌상단 글 (시연 fixture 가 직접 지정할 때만. 서버 props 변환은 넣지 않는다)
  bullets?: string[]; // 항목 (e1..eN)
  titleLines?: string[]; // 표지 제목 줄
  calloutLines?: string[]; // 핵심 1문장 배너 줄
  subtitle?: string; // 표지·배너 부제
  numbers?: { num: string; unit: string; caption: string }[]; // 큰 숫자 (bullets 와 같은 순서)
  bars?: V4BarItem[]; // 가로 막대 그래프
  donuts?: V4DonutItem[]; // 합계 100% 도넛(원형) 그래프
  points?: V4LinePoint[]; // 시기별 수치 꺾은선 그래프 (bullets 와 같은 순서)
  lineSubject?: string; // 꺾은선의 공통 대상 글 (원문, 제목·라벨에 없을 때만 adapter 가 넣는다). 판 왼쪽 위에 작게
  steps?: V4StepItem[]; // 단계 흐름 타임라인
  timelineVariant?: V4TimelineVariant; // 타임라인 방향 변주 ("horizontal" | "vertical")
  compare?: { left: V4CompareSide; right: V4CompareSide; mode?: V4CompareMode }; // 좌우 비교
  labels?: string[]; // 라벨 알약 (bullets 와 같은 순서)
  fanout?: { hub: string; branches: V4FanoutBranch[]; variant?: V4FanoutVariant }; // 방사형 허브+갈래
  table?: V4TableData; // 일반 글·체크 표
  tones?: ("normal" | "warn")[]; // 서버 설명형 tones (bullets 와 같은 순서). warn 이면 그 항목에 경고 표시
  tone?: "warn" | "info"; // 서버 explain_callout tone. warn 이면 경고 카드
  v4Shape?: { kind: string; variant?: string }; // 서버가 이웃을 보고 정한 모양 (scenes.json v4_shape, server/media/v4_shape.py). 그릴 수 없으면 adapter 규칙
  preview?: boolean; // 서버 explain_lines preview (목차 미리 보기): 항목이 처음부터 차례로 나온다
};

// 등장: 자리표시(카드 틀)는 처음에 차례로(skeletonStart), 글은 말하는 시각에(useAppear + revealAt). 크기·속도는 motion.ts.
// 등장이 끝나면 transform 을 뺀다 (예전: scale(1.0000)·translate3d(0px) 가 장면 끝까지 남아 합성 층이 생겼다).
export const ENTER_BASE = MOTION.fallback.base;
export const ENTER_STAGGER = MOTION.fallback.stagger;

export const enterAt = (frame: number, start: number, style: V4EnterStyle = "up"): { opacity: number; transform?: string } => {
  if (frame >= start + ENTER.frames) return { opacity: 1 };
  if (style === "up") return enterV3(frame, start);
  const p = interpolate(frame, [start, start + ENTER.frames], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  if (style === "left") {
    return { opacity: p, transform: `translate3d(${((1 - p) * -44).toFixed(1)}px, 0, 0)` };
  }
  return { opacity: p, transform: `scale(${(0.93 + 0.07 * p).toFixed(4)})` };
};

// 항목 i 의 자리표시(틀) 등장 (예전 itemEnter 와 같은 시각)
export const itemEnter = (frame: number, i: number, style: V4EnterStyle = "up") => enterAt(frame, skeletonStart(i), style);

// 항목마다 글이 나타나는 프레임 (motion.ts appearStarts, 큐가 없으면 예전처럼 처음에 차례로)
export const useAppear = (n: number, cues: Cue[] | undefined, durationInSeconds: number, preview = false) =>
  appearStarts(n, validCues(cues, n, durationInSeconds), durationInSeconds, preview);

// 큐 강조도 (0~1). cueState(9프레임 전환)를 그대로 쓴다: 지금 읽는 항목 highlight, 나머지 dim.
export const useCueState = (n: number, cues: Cue[] | undefined, durationInSeconds: number) => {
  const frame = useCurrentFrame();
  return cueState(frame, n, validCues(cues, n, durationInSeconds));
};

export const textOn = (h: number, from: string = V4.text, to: string = V4.white) => interpolateColors(h, [0, 1], [from, to]);

const keepAll: CSSProperties = { wordBreak: "keep-all", overflowWrap: "break-word", textWrap: "balance" };
export const TEXT = keepAll;

// 장면 바탕 + 오디오 + 글꼴. children 은 1920x1080 절대 배치.
export const V4Frame = ({ audioSrc, children, style }: { audioSrc: string; children: ReactNode; style?: CSSProperties }) => {
  ensureV4Fonts();
  return (
    <AbsoluteFill style={{ fontFamily: V4_FONT, color: V4.text, ...style }}>
      <Audio src={resolveAudio(audioSrc)} />
      {children}
    </AbsoluteFill>
  );
};

// 머리: y 92 강조색 글자 라벨(32 Bold, 줄높이 44) + 간격 16 + 제목(Bold, 자간 -0.03em). 남색 바탕(onRed)이면 라벨·제목 모두 흰 글자.
// 라벨이 없어도(label 없음) 라벨 줄 높이를 남겨 제목 위치(y 152)가 같다. 제목 크기는 textBudget.ts v4TitleStep (한 줄 92, 두 줄 80 -> 72 -> 64, 본문과 24px 이상).
// placement: 화면 배치 (../placement.tsx). 라벨 + 제목을 한 덩어리("title" 상자)로 옮기고 키운다. 제목 글 칸은 data-slot="title" (화면 글 고치기).
export const V4Header = ({ chip, title, onRed, accent, placement }: { chip?: string; title: string; onRed?: boolean; accent?: V4Accent; placement?: unknown }) => {
  const frame = useCurrentFrame();
  const a = accent ?? resolveV4Accent();
  const enter = enterV3(frame, useV4ImmediateHeader() ? -ENTER.frames : 0);
  const fit = v4TitleStep(title);
  return (
    <Placed id="title" placement={placement} fill origin={[V4.padX, V4.headerTop]}>
    <div style={{ position: "absolute", left: V4.padX, top: V4.headerTop, width: V4.innerW, ...enter }}>
      <div
        style={{
          height: V4.headerLabelLineH,
          fontSize: V4.headerLabel,
          lineHeight: `${V4.headerLabelLineH}px`,
          fontWeight: W.bold,
          letterSpacing: "-0.01em",
          color: onRed ? V4.white : a.main,
          whiteSpace: "nowrap",
        }}
      >
        {chip ?? ""}
      </div>
      <h1
        data-slot="title"
        style={{
          margin: `${V4.headerGap}px 0 0`,
          fontSize: fit.size,
          lineHeight: `${fit.lineH}px`,
          fontWeight: W.bold,
          letterSpacing: "-0.03em",
          color: onRed ? V4.white : V4.text,
          ...keepAll,
        }}
      >
        {title}
      </h1>
    </div>
    </Placed>
  );
};

// 본문 덩어리 ("body" 상자): 템플릿이 이미 계산한 좌표 그대로 화면 전체 틀로 감싼다. 장식(가장자리 띠·배경 패널)은 감싸지 않는다.
// origin: 그 덩어리의 왼쪽 위 (배율의 기준점). placement 가 없으면 감싸개 없이 예전과 같은 DOM.
export const V4Body = ({ placement, origin, children }: { placement?: unknown; origin?: readonly [number, number]; children: ReactNode }) => (
  <Placed id="body" placement={placement} fill origin={origin ?? [V4.padX, V4.contentTop]}>
    {children}
  </Placed>
);

// 카드: 흰색, 모서리 34. 강조되면 살짝 떠오르며 조금 커진다 (h, motion.ts MOTION.card, cardScale:
// 한쪽으로 커지는 폭 10px 이하라 카드 사이 간격 22~56px 안에서 옆 카드와 겹치지 않는다).
// 강조색은 children 이 함수일 때 fill([l, r], motion.ts fillAt) 구간만 왼쪽부터 채워지고 빠진다: 바탕 글(children(false))은 그대로 두고,
// 채워진 구간에만 강조색 + 흰 글자 사본(children(true), data-slot 없이)을 보인다 -> 어느 프레임에도 흰 바탕 위 본문색이거나 강조색 위 흰색.
// children 이 함수가 아니면 예전처럼 h 만큼 강조색 층.
export const V4Card = ({
  h,
  accent,
  lift = true,
  reveal = 1,
  fill,
  style,
  children,
}: {
  h: number;
  accent?: V4Accent;
  lift?: boolean;
  reveal?: number; // 0 = 자리표시(옅은 틀, 글 없음), 1 = 다 나타남 (motion.ts revealAt)
  fill?: FillSpan; // 강조색이 덮은 가로 구간 (useCardFill)
  style?: CSSProperties;
  children: ReactNode | ((on: boolean) => ReactNode);
}) => {
  const a = accent ?? resolveV4Accent();
  const liftY = lift ? -MOTION.card.lift * h : 0;
  const sc = cardScale(h, typeof style?.width === "number" ? style.width : 0, typeof style?.height === "number" ? style.height : 0);
  const baseTransform = style?.transform;
  const parts = [baseTransform, liftY !== 0 ? `translate3d(0, ${liftY.toFixed(1)}px, 0)` : "", sc !== 1 ? `scale(${sc.toFixed(4)})` : ""].filter(Boolean);
  const combinedTransform = parts.length ? parts.join(" ") : undefined;
  const render = typeof children === "function" ? children : null;
  const span = fill ?? { l: 0, r: 0 };
  const revealOp = reveal < 1 ? { opacity: reveal } : {};
  const boxShadow = h > 0.01 ? `0 20px 44px rgba(${a.shadowRgb}, ${(0.22 * h).toFixed(3)})` : "0 2px 10px rgba(15, 23, 42, 0.03)";
  return (
    <div
      style={{
        position: "relative",
        boxSizing: "border-box",
        borderRadius: V4.radius,
        backgroundColor: reveal < 1 ? `rgba(255, 255, 255, ${(MOTION.reveal.placeholder + (1 - MOTION.reveal.placeholder) * reveal).toFixed(3)})` : V4.white,
        overflow: "hidden",
        boxShadow: reveal < 1 ? `${boxShadow}, inset 0 0 0 2px rgba(203, 213, 225, ${(1 - reveal).toFixed(3)})` : boxShadow,
        ...style,
        transform: combinedTransform,
      }}
    >
      {!render && h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundColor: a.main, opacity: h }} /> : null}
      <div style={{ position: "relative", height: "100%", boxSizing: "border-box", ...revealOp }}>{render ? render(false) : (children as ReactNode)}</div>
      {render && span.r - span.l > 0.001 ? (
        <div
          aria-hidden
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: a.main,
            clipPath: `inset(0 ${((1 - span.r) * 100).toFixed(3)}% 0 ${(span.l * 100).toFixed(3)}%)`,
          }}
        >
          <div style={{ position: "relative", height: "100%", boxSizing: "border-box", ...revealOp }}>{render(true)}</div>
        </div>
      ) : null}
    </div>
  );
};

// 카드마다 강조색이 덮은 구간 (motion.ts fillAt, 큐 프레임에 시작)
export const useCardFill = (n: number, cues: Cue[] | undefined, durationInSeconds: number) => {
  const frame = useCurrentFrame();
  return fillAt(frame, validCues(cues, n, durationInSeconds), n);
};

// 흰 판 안의 칸·줄 (BigNumbers·TableV4·LabelRows): 판은 V4Panel, 칸은 판 안쪽 8px 여백(V4.panelInset) 안에 놓인다.
// h(0~1)만큼 accent.main 단색이 덮인다 (떠오르지 않는다). reveal < 1 이면 V4Card 와 같은 자리표시(옅은 테두리, 글 숨김).
export const V4Cell = ({
  h,
  accent,
  reveal = 1,
  radius = V4.radius - V4.panelInset,
  style,
  children,
}: {
  h: number;
  accent?: V4Accent;
  reveal?: number;
  radius?: number;
  style?: CSSProperties;
  children: ReactNode;
}) => {
  const a = accent ?? resolveV4Accent();
  return (
    <div
      style={{
        position: "relative",
        boxSizing: "border-box",
        borderRadius: radius,
        overflow: "hidden",
        ...(reveal < 1 ? { boxShadow: `inset 0 0 0 2px rgba(203, 213, 225, ${(1 - reveal).toFixed(3)})` } : {}),
        ...style,
      }}
    >
      {h > 0 ? <div style={{ position: "absolute", inset: 0, backgroundColor: a.main, opacity: h }} /> : null}
      <div style={{ position: "relative", height: "100%", boxSizing: "border-box", ...(reveal < 1 ? { opacity: reveal } : {}) }}>{children}</div>
    </div>
  );
};

// 줄 형태 강조 띠 (motion.ts bandAt): 띠는 앞 줄에서 다음 줄로 미끄러지고, 띠가 덮은 곳에만 흰 글자 사본(children)이 보인다.
// 띠 밖은 바탕 글(본문색), 띠 안은 강조색 위 흰 글자라 이동 중 어느 프레임에도 글자와 바탕의 명암비가 그대로다 (투명도로 섞지 않는다).
// box: 띠를 두는 판(부모)의 모습 그대로 (폭·높이·여백·flex). children 은 바탕 글과 같은 배치로 그리되 흰 글자·data-slot 없이.
export const useBand = (n: number, cues: Cue[] | undefined, durationInSeconds: number, rectOf: (i: number) => BandRect) => {
  const frame = useCurrentFrame();
  return bandAt(frame, validCues(cues, n, durationInSeconds), n, rectOf);
};
// 칸 묶음이 여럿일 때 (BigNumbers): 묶음 사이에서는 접히고 펼쳐지는 띠 조각 여러 개 (motion.ts bandsAt)
export const useBands = (n: number, cues: Cue[] | undefined, durationInSeconds: number, rectOf: (i: number) => BandRect, groupOf: (i: number) => number) => {
  const frame = useCurrentFrame();
  return bandsAt(frame, validCues(cues, n, durationInSeconds), n, rectOf, groupOf);
};
export const V4Band = ({ rect, accent, radius, box, children }: { rect: BandRect | null; accent: V4Accent; radius: number; box: CSSProperties; children: ReactNode }) =>
  rect && rect.w > 0.5 ? (
    <div
      aria-hidden
      style={{
        position: "absolute",
        left: rect.x,
        top: rect.y,
        width: rect.w,
        height: rect.h,
        borderRadius: Math.min(radius, rect.w / 2, rect.h / 2),
        overflow: "hidden",
        backgroundColor: accent.main,
      }}
    >
      <div style={{ position: "absolute", left: -rect.x, top: -rect.y, boxSizing: "border-box", ...box }}>{children}</div>
    </div>
  ) : null;

// 흰 판 하나 (본문 칸 전체). 칸·줄은 안쪽 V4.panelInset 여백 안에 놓는다.
export const V4Panel = ({ style, children }: { style?: CSSProperties; children: ReactNode }) => (
  <div
    style={{
      position: "absolute",
      left: V4.padX,
      top: V4.contentTop,
      width: V4.innerW,
      boxSizing: "border-box",
      borderRadius: V4.radius,
      backgroundColor: V4.white,
      boxShadow: "0 2px 10px rgba(15, 23, 42, 0.03)",
      ...style,
    }}
  >
    {children}
  </div>
);

// "01", "02" …
export const nn = (i: number) => String(i + 1).padStart(2, "0");

// 서버 tones 의 i 번째가 warn 인지 (없거나 모르는 값이면 아니다)
export const isWarnAt = (tones: unknown, i: number) => Array.isArray(tones) && tones[i] === "warn";

// 경고 표시: 빨간 칸 + 흰 ⚠ (lucide triangle-alert) + 흰 테두리. 강조 중이어도 같은 모양이라 어떤 강조색(빨강 계열 테마 포함) 위에서도 보인다.
export const WarnMark = ({ size, radius, icon }: { size: number; radius: number; icon: number }) => (
  <div
    style={{
      width: size,
      height: size,
      borderRadius: radius,
      backgroundColor: V4.warn,
      boxShadow: "0 0 0 3px rgba(255, 255, 255, 0.92)",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      flexShrink: 0,
    }}
  >
    <Icon name="triangle-alert" size={icon} color={V4.white} strokePx={2.6} />
  </div>
);
