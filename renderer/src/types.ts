// 서버(server/pipeline/scene.py)가 렌더러에 넘기는 props 의 계약. 항목 수 범위는 server/media/templates.py 와 같아야 한다.
//
// 강조 대상 id 는 e1..eN (N = 강조할 항목 수). 큐의 target 이 이 id 와 맞으면 강조하고, 모르는 id 는 무시한다.
//   - title_bullets: 글머리 i 의 id 는 e{i+1}
//   - image_focus  : 그림이 e1, 캡션이 e2.. (최소 구현: 제목, 그림 contain, 캡션 0~3, cue 강조)
//   - steps, cards : 항목 i 의 id 는 e{i+1}
//   - section_title: 강조 항목 없음, cues 는 비어 있다 (있어도 무시)
//   - big_statement: 핵심 문장 1개 (e1). 한글 40자 이내를 기준으로 글자 크기를 길이 단계로 정한다
//   - definition   : 용어(e1, 15자 이내)와 정의 문장(e2, 45자 이내)
//   - checklist    : 체크 항목 2~4개 (각 24자 이내), 큐가 시작되면 칸에 체크가 그려지고 유지된다

import type { PaletteId } from "./theme/palettes";

export type { PaletteId };
export type Cue = { t: number; target: string; action: "highlight" };

export type TemplateName =
  | "title_bullets"
  | "image_focus"
  | "steps"
  | "cards"
  | "section_title"
  | "big_statement"
  | "definition"
  | "checklist";

export type SceneImage = { src: string; width: number; height: number };

export type SceneBaseProps = {
  title: string;
  audioSrc: string;
  durationInSeconds: number;
  cues?: Cue[];
  theme?: PaletteId | (string & {}); // 팔레트 ID (theme/palettes.ts). 생략하거나 모르는 ID 면 기본 팔레트(burgundy)
};

// 구현됨
export type TitleBulletsProps = SceneBaseProps & {
  template?: "title_bullets"; // 생략하면 title_bullets
  bullets: string[]; // 1~4개
};

// 구현됨 (최소): 그림 src 는 --public-dir 기준 상대경로(images/img_<sha8>.<ext>), width·height 는 원본 픽셀
export type ImageFocusProps = SceneBaseProps & { template: "image_focus"; image: SceneImage; bullets: string[] }; // 캡션 0~3개

// 구현됨
export type StepsProps = SceneBaseProps & { template: "steps"; bullets: string[] }; // 2~4개
export type CardsProps = SceneBaseProps & { template: "cards"; bullets: string[] }; // 2~4개
export type SectionTitleProps = SceneBaseProps & { template: "section_title"; label?: string; bullets: [] };

// 구현됨 (R1, 렌더러만. 서버 계약 templates.py 에는 아직 없다: S1 에서 추가)
export type BigStatementProps = SceneBaseProps & { template: "big_statement"; bullets: [string] }; // 1개
export type DefinitionProps = SceneBaseProps & { template: "definition"; bullets: [string, string] }; // [용어, 정의]
export type ChecklistProps = SceneBaseProps & { template: "checklist"; bullets: string[] }; // 2~4개

// Scene 컴포지션이 받는 props. template 이 없으면 title_bullets.
export type SceneProps =
  | TitleBulletsProps
  | ImageFocusProps
  | StepsProps
  | CardsProps
  | SectionTitleProps
  | BigStatementProps
  | DefinitionProps
  | ChecklistProps;
