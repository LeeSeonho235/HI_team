import type { CSSProperties, ReactNode } from "react";
import { interpolate } from "remotion";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { FPS } from "../theme/tokens";
import { fadeUp, type validCues } from "../layouts/TitleBullets";
import { useSlideIn } from "./SlideTransition";
import { ENTER, HIGHLIGHT, SectionLabel, enterV3 } from "./v3";
import { Placed } from "../placement";

// 설명형 템플릿 공용: 제목 블록, 요소가 나타나는 프레임, 밑줄이 그려지는 핵심어.
type ValidCues = ReturnType<typeof validCues>;
const clampOpts = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

export type Tone = "normal" | "warn";
export const toneAt = (tones: unknown, i: number): Tone => (Array.isArray(tones) && tones[i] === "warn" ? "warn" : "normal");

// 요소 i 는 자기 큐(e{i+1})의 첫 시각에 나타난다 (말하는 순서대로). 큐가 없으면 예비 시각 fallback 프레임.
export const appearFrame = (cues: ValidCues, i: number, fallback: number) => {
  const first = cues.find((c) => c.target === `e${i + 1}`);
  return first ? Math.round(first.t * FPS) : fallback;
};

// 지금 말하지 않는 요소의 불투명도 (EX.dimOpacity 가 1 이면 흐리지 않는다)
export const dimmed = (dim: number) => 1 - (1 - EX.dimOpacity) * dim;

// 0~1 진행도: start 부터 frames 프레임 동안
export const progress = (frame: number, start: number, frames: number) => interpolate(frame, [start, start + frames], [0, 1], clampOpts);

// 들어오기가 켜져 있으면 제목은 처음부터 보인다(캔버스와 함께 밀려 들어옴). fadeUp 은 15프레임이라 시작을 -15 로 당기면
// 프레임 0 부터 끝난 상태(opacity 1, translateY(0px))이고, 그 뒤 프레임의 스타일은 원래와 같다.
// v3(배치 버전 3): 등장 곡선만 enterV3 (20프레임이라 들어오기 때는 -20 으로 당긴다).
// label(배치 버전 3 에서만): 제목 막대 자리(막대 8 + 간격 24 = 32px)에 섹션 라벨 한 줄 (SectionLabel). 제목 y·본문 시작 316 은 그대로.
// placement(선택): 화면 배치 (placement.tsx). 있으면 제목 블록을 "title" 감싸개로 감싼다.
export const ExTitle = ({ title, frame, point, v3, label, placement }: { title: string; frame: number; point: string; v3?: boolean; label?: string; placement?: unknown }) => {
  const slideIn = useSlideIn();
  const lbl = v3 && typeof label === "string" && label.trim() ? label.trim() : null;
  return (
    <Placed id="title" placement={placement}>
      <ExTitleBody title={title} point={point} label={lbl} enter={v3 ? enterV3(frame, slideIn ? -ENTER.frames : 0) : fadeUp(frame, slideIn ? -15 : 0)} />
    </Placed>
  );
};
const ExTitleBody = ({ title, point, enter, label }: { title: string; point: string; enter: CSSProperties; label: string | null }) => (
  <div style={{ ...enter }}>
    {label ? (
      <SectionLabel label={label} point={point} />
    ) : (
      <div style={{ width: EX.titleBarW, height: EX.titleBarH, borderRadius: EX.titleBarH / 2, backgroundColor: point, marginBottom: EX.titleBarGap }} />
    )}
    <h1 data-slot="title"
      style={{
        fontSize: EX.titleSize,
        lineHeight: `${EX.titleLineH}px`,
        fontWeight: 700,
        color: EX.text,
        margin: 0,
        wordBreak: "keep-all",
        overflowWrap: "anywhere",
      }}
    >
      {title}
    </h1>
  </div>
);

// 핵심어(mark)에 밑줄이 왼쪽에서 오른쪽으로 그려진다 (p: 0~1). mark 는 줄이 나뉘지 않는다.
// highlight(배치 버전 3)가 있으면 밑줄 대신 글자 뒤에 형광펜 띠가 왼쪽에서 오른쪽으로 칠해진다 (explainer/v3.tsx HIGHLIGHT).
// 띠는 nowrap 핵심어 안의 absolute 층이라 줄바꿈·글 폭에 영향이 없다. 없으면 예전 밑줄 그대로.
export const MarkedText = ({ text, mark, p, color, highlight }: { text: string; mark: string | null; p: number; color: string; highlight?: { fill: string; text: string } }) => {
  const at = mark ? text.indexOf(mark) : -1;
  if (!mark || at < 0) return <>{text}</>;
  if (highlight) {
    const H = HIGHLIGHT;
    return (
      <>
        {text.slice(0, at)}
        <span style={{ position: "relative", whiteSpace: "nowrap", color: highlight.text, isolation: "isolate" }}>
          <span
            style={{
              position: "absolute",
              zIndex: -1,
              left: `${-H.padEm}em`,
              top: `${H.topEm}em`,
              height: `${H.heightEm}em`,
              width: `calc(${(p * 100).toFixed(3)}% + ${(p * 2 * H.padEm).toFixed(4)}em)`,
              borderRadius: `${H.radiusEm}em`,
              backgroundColor: highlight.fill,
            }}
          />
          {mark}
        </span>
        {text.slice(at + mark.length)}
      </>
    );
  }
  return (
    <>
      {text.slice(0, at)}
      <span style={{ position: "relative", whiteSpace: "nowrap", color }}>
        {mark}
        <span
          style={{
            position: "absolute",
            left: 0,
            bottom: -2,
            height: EX.underlineH,
            width: `${(p * 100).toFixed(3)}%`,
            borderRadius: EX.underlineH / 2,
            backgroundColor: color,
          }}
        />
      </span>
      {text.slice(at + mark.length)}
    </>
  );
};

// 배치 버전 2 (props.layoutVersion === 2, 문서 흐름 새 작업만): explain_lines·explain_checklist·explain_callout 의 본문 묶음을
// 본문 영역(EX_BODY_TOP 316 ~ EX_CONTENT_BOTTOM 898) 안에서 남는 높이를 위 2 : 아래 3 으로 나눈 자리(시각적 중심)에 둔다.
// 글자 크기 단계·간격·폭은 그대로라 글 길이 한도(textBudget.ts, 서버 text_budget.py)와 무관하다. 본문이 영역보다 크면(계약 위반 입력)
// 위 여백이 0 이 되어 버전 1 처럼 EX_BODY_TOP 에서 시작한다. 없거나 1 이면 이 감싸개를 쓰지 않아 예전과 프레임까지 같다.
export const EX_CONTENT_BOTTOM = 898; // 내용 아래 끝: 자막 띠 위치 한도(subtitle/Subtitle.tsx, 서버 media/subtitles.py)의 전제
export const isLayoutV2 = (v: unknown): boolean => v === 2 || v === 3; // 버전 3 은 버전 2 배치를 그대로 쓴다 (explainer/v3.tsx)
const spacer = (grow: number): CSSProperties => ({ flexGrow: grow, flexShrink: 1, flexBasis: 0, minHeight: 0 });
export const BodyV2 = ({ children, style }: { children: ReactNode; style?: CSSProperties }) => (
  <div style={{ position: "absolute", top: EX_BODY_TOP, left: EX.padX, height: EX_CONTENT_BOTTOM - EX_BODY_TOP, display: "flex", flexDirection: "column" }}>
    <div style={spacer(2)} />
    <div style={{ flexShrink: 0, ...style }}>{children}</div>
    <div style={spacer(3)} />
  </div>
);
