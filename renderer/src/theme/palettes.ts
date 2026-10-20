import { COLORS } from "./tokens";

// 색은 컴포넌트에 직접 쓰지 않고 이 Theme 에서 읽는다 (useTheme). 서버는 색이 아니라 팔레트 ID 만 넘긴다 (SceneBaseProps.theme).
// 새 팔레트는 PALETTES 에 한 줄을 더한다 (PaletteId 는 거기서 나온다). 기본값(DEFAULT_THEME_ID)은 지금까지의 버건디다.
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

// bg·text·accent 는 tokens.ts 의 COLORS 를 그대로 쓴다 (버건디가 기존 값 그대로이도록).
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

// 새 팔레트: 주색만 다르고 구조는 같다. 대비비(WCAG)는 모두 4.5 이상 (docs/Architecture.md 7장 표).
const TEAL: Theme = {
  primary: "#0F766E",
  secondary: "#E6F4F2",
  bg: "#FFFFFF",
  text: "#1A1A1A",
  accent: "#0F766E",
  border: "#D3D7DD",
  shadowRgb: "15,118,110",
  dark: { bg: "#06201E", text: "#FFFFFF", accent: "#5EEAD4" },
  strong: { bg: "#0F766E", text: "#FFFFFF", accent: "#CCFBF1" },
};

const NAVY: Theme = {
  primary: "#1E3A8A",
  secondary: "#EAEFFA",
  bg: "#FFFFFF",
  text: "#1A1A1A",
  accent: "#1E3A8A",
  border: "#D3D7DD",
  shadowRgb: "30,58,138",
  dark: { bg: "#0B1537", text: "#FFFFFF", accent: "#93C5FD" },
  strong: { bg: "#1E3A8A", text: "#FFFFFF", accent: "#DBEAFE" },
};

const ORANGE: Theme = {
  primary: "#C2410C",
  secondary: "#FDF0E7",
  bg: "#FFFFFF",
  text: "#1A1A1A",
  accent: "#C2410C",
  border: "#D3D7DD",
  shadowRgb: "194,65,12",
  dark: { bg: "#2B1105", text: "#FFFFFF", accent: "#FDBA74" },
  strong: { bg: "#C2410C", text: "#FFFFFF", accent: "#FFEDD5" },
};

export const DEFAULT_THEME_ID = "burgundy";
export const PALETTES = { [DEFAULT_THEME_ID]: BURGUNDY, teal: TEAL, navy: NAVY, orange: ORANGE } as const satisfies Record<string, Theme>;
export type PaletteId = keyof typeof PALETTES; // 허용 팔레트 ID 목록 ("burgundy" | "teal" | "navy" | "orange")

// 모르는 ID 나 생략은 기본 팔레트.
export const resolveTheme = (id?: string): Theme =>
  id !== undefined && Object.prototype.hasOwnProperty.call(PALETTES, id) ? PALETTES[id as PaletteId] : PALETTES[DEFAULT_THEME_ID];
