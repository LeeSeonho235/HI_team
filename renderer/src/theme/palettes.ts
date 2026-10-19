import { COLORS } from "./tokens";

// 색은 컴포넌트에 직접 쓰지 않고 이 Theme 에서 읽는다 (useTheme). 서버는 색이 아니라 팔레트 ID 만 넘긴다 (SceneBaseProps.theme).
// 새 팔레트는 PALETTES 에 한 줄을 더한다. 기본값(DEFAULT_THEME_ID)은 지금까지의 버건디다.
export type Theme = {
  primary: string; // 주색: 제목, 번호 원, 악센트 선
  secondary: string; // 보조색: 연한 면(카드, 띠)
  bg: string; // 배경
  text: string; // 글자색
  accent: string; // 강조색: 강조 테두리·글자
  border: string; // 평소 옅은 테두리
  shadowRgb: string; // 강조 그림자 색 "r,g,b"
  dark: { bg: string; text: string; accent: string }; // 어두운 배경(section_title)용
  strong: { bg: string; text: string; accent: string }; // 주색 전면 배경(big_statement)용. 글자는 흰색, 악센트는 연한 색
};

// bg·text·accent 는 tokens.ts 의 COLORS 를 그대로 쓴다 (TitleBullets 는 COLORS 를 직접 읽으므로 값이 어긋나지 않게).
const BURGUNDY: Theme = {
  primary: COLORS.accent,
  secondary: "#F7EEF0",
  bg: COLORS.bg,
  text: COLORS.text,
  accent: COLORS.accent,
  border: "#D3D7DD",
  shadowRgb: "128,0,32",
  dark: { bg: "#2A0810", text: "#FFFFFF", accent: "#E58AA0" },
  strong: { bg: COLORS.accent, text: "#FFFFFF", accent: "#FFD6DE" },
};

export const DEFAULT_THEME_ID = "burgundy";
export const PALETTES: Record<string, Theme> = { [DEFAULT_THEME_ID]: BURGUNDY };

// 모르는 ID 나 생략은 기본 팔레트.
export const resolveTheme = (id?: string): Theme => (id !== undefined && PALETTES[id]) || PALETTES[DEFAULT_THEME_ID];
