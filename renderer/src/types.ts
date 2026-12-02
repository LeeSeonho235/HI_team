// 서버(server/pipeline/scene.py)가 렌더러에 넘기는 props 의 계약. 항목 수 범위는 server/media/templates.py 와 같아야 한다.
//
// 강조 대상 id 는 e1..eN (N = 강조할 항목 수). 큐의 target 이 이 id 와 맞으면 강조하고, 모르는 id 는 무시한다.
//   - title_bullets: 글머리 i 의 id 는 e{i+1}
//   - image_focus  : 그림이 e1, 캡션이 e2.. (최소 구현: 제목, 그림 contain, 캡션 0~3, cue 강조)
//   - slide_image  : 원본 슬라이드 그림이 e1, 항목이 e2.. (0~3개). regions[i] 는 항목 i 의 영역 [x,y,w,h] (1920x1080 기준), 강조 때 스포트라이트·확대
//   - steps, cards : 항목 i 의 id 는 e{i+1}
//   - section_title: 강조 항목 없음, cues 는 비어 있다 (있어도 무시)
//   - big_statement: 핵심 문장 1개 (e1). 한글 40자 이내를 기준으로 글자 크기를 길이 단계로 정한다
//   - definition   : 용어(e1, 15자 이내)와 정의 문장(e2, 45자 이내)
//   - checklist    : 체크 항목 2~4개 (각 24자 이내), 큐가 시작되면 칸에 체크가 그려지고 유지된다
//   - explain_lines : 설명형. 문장 1~4개(e1..eN), 한도는 줄 수(문장당 2줄, 합계 6줄, explainer/textBudget.ts)
//   - explain_fanout: 설명형. 중심 개념 hub(마커 없음) + 항목 2~4개(e1..eN, 각 한 줄 14em)
//   - explain_table : 설명형. 열 이름 columns 2~4개(마커 없음) + 행 이름 2~4개(e1..eN) + 칸 cells(check·x·none) 또는 칸 글 texts(짧은 글, 두 줄 이내)
//   - explain_flow  : 설명형. 단계 2~4개(e1..eN)가 왼쪽에서 오른쪽으로 화살표로 이어짐
//   - explain_callout: 설명형. 강조 라벨 badge(마커 없음) + 문장 1~2개(e1..eN)
//   - explain_checklist: 설명형. 확인 항목 3~5개(e1..eN)가 위에서 아래로 하나씩 나타나고 앞의 체크가 켜짐
//   - explain_contrast: 설명형. 왼쪽 잘못된 예(e1) -> 화살표 -> 오른쪽 올바른 예(e2). 칸 라벨 labels(마커 없음, 선택)

import type { PaletteId } from "./theme/palettes";
import type { Placement } from "./placement";

export type { PaletteId, Placement };
export type Cue = { t: number; target: string; action: "highlight" };
// 자막 한 개: 씬 기준 초 [start, end), lines 는 서버가 나눈 1~2줄 (subtitle/Subtitle.tsx)
export type SubtitleCue = { start: number; end: number; lines: string[] };
// 자막 모양 (선택, 대본 수정 화면에서 장면마다). 크기 배율 scale(0.8~1.4, 기본 1)과 위치 lift(띠를 위로 올리는 px, 기본 0)
export type SubtitleStyle = { scale?: number; lift?: number };

export type TemplateName =
  | "title_bullets"
  | "image_focus"
  | "slide_image"
  | "steps"
  | "cards"
  | "section_title"
  | "big_statement"
  | "definition"
  | "checklist"
  | "explain_lines"
  | "explain_fanout"
  | "explain_table"
  | "explain_flow"
  | "explain_callout"
  | "explain_contrast"
  | "explain_checklist";

export type SceneImage = { src: string; width: number; height: number };

export type SceneBaseProps = {
  title: string;
  audioSrc: string;
  durationInSeconds: number;
  cues?: Cue[];
  theme?: PaletteId | (string & {}); // 팔레트 ID (theme/palettes.ts). 생략하거나 모르는 ID 면 기본 팔레트(burgundy)
  subtitles?: SubtitleCue[]; // 자막 (서버 --subtitles burn 일 때만). 없거나 비어 있으면 아무것도 그리지 않아 기존과 같다
  subtitleStyle?: SubtitleStyle; // 자막 모양 (subtitle/Subtitle.tsx). 없으면 기본 크기라 기존과 같다
  placement?: Placement; // 화면 배치 (placement.tsx). 없으면 감싸개를 그리지 않아 기존과 같다
};

// 구현됨
export type TitleBulletsProps = SceneBaseProps & {
  template?: "title_bullets"; // 생략하면 title_bullets
  bullets: string[]; // 1~4개
};

// 구현됨 (최소): 그림 src 는 --public-dir 기준 상대경로(images/img_<sha8>.<ext>), width·height 는 원본 픽셀
export type ImageFocusProps = SceneBaseProps & { template: "image_focus"; image: SceneImage; bullets: string[] }; // 캡션 0~3개

// 원본 슬라이드 그림 (표·도형이 많은 슬라이드, layouts/SlideImage.tsx). 제목은 그리지 않는다(원본에 있다)
export type SlideImageProps = SceneBaseProps & {
  template: "slide_image";
  image: SceneImage;
  bullets: string[]; // 강조 항목 0~3개 (화면에 따로 쓰지 않고 영역만 강조)
  regions?: number[][]; // bullets 와 같은 순서. 없거나 잘못된 영역은 강조 없이 넘어간다
};

// 구현됨
export type StepsProps = SceneBaseProps & { template: "steps"; bullets: string[] }; // 2~4개
export type CardsProps = SceneBaseProps & { template: "cards"; bullets: string[] }; // 2~4개
export type SectionTitleProps = SceneBaseProps & { template: "section_title"; label?: string; bullets: [] };

// 구현됨 (R1, 렌더러만. 서버 계약 templates.py 에는 아직 없다: S1 에서 추가)
export type BigStatementProps = SceneBaseProps & { template: "big_statement"; bullets: [string] }; // 1개
export type DefinitionProps = SceneBaseProps & { template: "definition"; bullets: [string, string] }; // [용어, 정의]
export type ChecklistProps = SceneBaseProps & { template: "checklist"; bullets: string[] }; // 2~4개

// 설명형 (렌더러만, 서버 계약에는 아직 없다). 선택 배열 icons·marks·tones 는 bullets 와 같은 순서.
// icons: 허용 목록(icons/lucide.ts) 이름, 목록 밖·빈 값·null 이면 아이콘 없음. marks: 밑줄 칠 핵심어(그 문장 안의 부분 문자열, 12자 이하).
// tones: "warn" 이면 경고 아이콘과 빨강(밑줄·화살표).
export type ExplainTone = "normal" | "warn";
// 장면 사이 전환 (explainer/SlideTransition.tsx). 둘 다 생략하면 켬. slideIn=false 면 제자리에서 시작(전환 전과 같음),
// slideOut=false 면 기존 마지막 8프레임 페이드 아웃. 서버는 덱 안에서 앞(뒤) 씬이 설명형이 아니거나 없으면 slideIn(slideOut)을
// false 로 넘긴다(서버 PR). 강의 경계로 정하지 않는다: 강의 조립은 다시 렌더하지 않는다(규칙 9).
export type ExplainSlideProps = { slideIn?: boolean; slideOut?: boolean; layoutVersion?: number; label?: string };
// layoutVersion: 배치 버전 (서버 scene 의 layout_version, 문서 흐름 새 작업만). 없거나 1 이면 예전 배치 그대로 (2: explainer/common.tsx BodyV2, 3: explainer/v3.tsx).
// label: 제목 위 섹션 라벨 ("02 · 사용 제한", 서버 scene 의 label). 설명형은 배치 버전 3 에서만 그린다.
export type ExplainLinesProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_lines";
  bullets: string[]; // 문장 1~4개
  icons?: (string | null)[];
  marks?: (string | null)[];
  tones?: ExplainTone[];
  preview?: boolean; // 목차 미리 보기 도입: 문장이 처음부터 차례로 다 보이고 밑줄·강조만 내레이션을 따른다 (없으면 false)
};
export type ExplainFanoutProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_fanout";
  hub: string; // 중심 개념 (마커 없음)
  bullets: string[]; // 항목 2~4개
  icons?: (string | null)[];
  tones?: ExplainTone[];
};
// 한도는 explainer/textBudget.ts (tableStep, flowStep, calloutBadgeStep, calloutStep).
export type ExplainCell = "check" | "x" | "none";
export type ExplainTableProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_table";
  columns: string[]; // 열 이름 2~4개 (마커 없음)
  bullets: string[]; // 행 이름 2~4개
  cells?: ExplainCell[][]; // 행 x 열. 모르는 값이나 빠진 칸은 빈칸으로 그린다. texts 가 있으면 쓰지 않는다
  texts?: string[][]; // 글 칸 표: 행 x 열 칸 글 (PPT 의 글 표). 있으면 행 이름 칸과 열 칸을 같은 폭으로 나누고 칸에 글을 쓴다
  tones?: ExplainTone[]; // 행마다. warn 이면 그 행의 엑스가 빨강
};
export type ExplainFlowProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_flow";
  bullets: string[]; // 단계 2~4개
  icons?: (string | null)[];
  tones?: ExplainTone[];
};
export type ExplainCalloutProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_callout";
  badge: string; // 강조 라벨 ("중요", "주의"). 마커 없음. label(제목 위 섹션 라벨)과 다른 키
  bullets: string[]; // 문장 1~2개
  marks?: (string | null)[];
  tone?: "warn" | "info"; // 장면 단위, 기본 info
};
export type ExplainContrastProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_contrast";
  bullets: string[]; // 정확히 2개 [전(잘못된 예), 후(올바른 예)]. 한도는 textBudget.ts 의 contrastStep (칸마다 3줄)
  labels?: string[]; // 칸 라벨 2개 (마커 없음). 없으면 "잘못된 예", "올바른 예" (server/media/templates.py CONTRAST_DEFAULT_LABELS)
  icons?: (string | null)[];
};

export type ExplainChecklistProps = SceneBaseProps & ExplainSlideProps & {
  template: "explain_checklist";
  bullets: string[]; // 확인 항목 3~5개 (문장). 추가 필드 없음. 한도는 textBudget.ts 의 checklistStep (항목당 2줄, 합계 7줄)
};

// Scene 컴포지션이 받는 props. template 이 없으면 title_bullets.
export type SceneProps =
  | TitleBulletsProps
  | ImageFocusProps
  | SlideImageProps
  | StepsProps
  | CardsProps
  | SectionTitleProps
  | BigStatementProps
  | DefinitionProps
  | ChecklistProps
  | ExplainLinesProps
  | ExplainFanoutProps
  | ExplainTableProps
  | ExplainFlowProps
  | ExplainCalloutProps
  | ExplainContrastProps
  | ExplainChecklistProps;
