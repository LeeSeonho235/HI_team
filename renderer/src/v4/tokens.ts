// 배치 버전 4 (props.layoutVersion === 4): 벤토 박스 스타일. 서버 기본값(templates.py LAYOUT_VERSION_DOC·LAYOUT_VERSION_PPT = 4)이라
// 새 설명형 장면은 모두 여기로 온다 (서버 props 는 adapter.ts 가 변환, renderer/fixtures/demo_v4_*.json 은 v4 키로 직접 지정).
// 버전 1~3 은 이 폴더의 어떤 값도 쓰지 않는다. 모습이 바뀌면 renderer/RENDER_EPOCH 를 +1 (docs/Architecture.md 7장 "배치 버전 4").
// 모든 값은 프레임 번호와 props 로만 정한다 (무작위·시간 의존 없음).
export const isLayoutV4 = (v: unknown): boolean => v === 4;

export type V4Accent = {
  main: string;
  end: string;
  bgEnd: string;
  tint: string;
  shadowRgb: string;
};

// 기본은 LG 레드, 기존 팔레트 ID(burgundy·navy·teal·orange)를 넘기면 해당 테마 색으로 자동 전환된다.
export const V4_ACCENTS: Record<string, V4Accent> = {
  lg_red: { main: "#A50034", end: "#D9386A", bgEnd: "#C2185B", tint: "#FCE8EE", shadowRgb: "165, 0, 52" },
  burgundy: { main: "#800020", end: "#B81D48", bgEnd: "#9B1136", tint: "#F7EEF0", shadowRgb: "128, 0, 32" },
  navy: { main: "#1E3A8A", end: "#3B82F6", bgEnd: "#1D4ED8", tint: "#EAEFFA", shadowRgb: "30, 58, 138" },
  teal: { main: "#0F766E", end: "#14B8A6", bgEnd: "#0D9488", tint: "#E6F4F2", shadowRgb: "15, 118, 110" },
  orange: { main: "#C2410C", end: "#F97316", bgEnd: "#EA580C", tint: "#FDF0E7", shadowRgb: "194, 65, 12" },
};

export const resolveV4Accent = (themeId?: string): V4Accent =>
  themeId && Object.prototype.hasOwnProperty.call(V4_ACCENTS, themeId) ? V4_ACCENTS[themeId] : V4_ACCENTS.lg_red;

// 도넛 그래프(DonutChart.tsx) 전용 색 (다른 템플릿은 쓰지 않는다. 테마 V4_ACCENTS 값은 그대로, 2026-12-17).
// 각 테마의 기본 색 계열 안에서 밝기만 다르게 (다른 계열 색은 섞지 않는다):
// - slices (고리 조각·범례 점): main -> (main 과 end 사이) -> (end 와 흰색 사이) 순서로 점점 밝게. 흰 바탕 명암비가 이웃 조각마다 약 1.5~1.9배씩 차이 나고 넷째는 1.5.
// - texts (가운데 숫자·강조된 값 글자): 조각 색이 흰 바탕·강조 행 바탕(tint) 모두 4.5:1 이상이면 그 색, 아니면 같은 계열에서 4.5:1 을 넘는 진한 색.
//   navy 조각 #1E3A8A(흰 10.36) #3065CB(5.46) #5E98F8(2.87) #BCD4FC(1.50), 글자 #1E3A8A(흰 10.36·tint 8.99) #3065CB(흰 5.46·tint 4.73).
export type V4DonutColors = { slices: readonly [string, string, string, string]; texts: readonly [string, string, string, string] };
export const V4_DONUT: Record<string, V4DonutColors> = {
  navy: { slices: ["#1E3A8A", "#3065CB", "#5E98F8", "#BCD4FC"], texts: ["#1E3A8A", "#3065CB", "#3065CB", "#3065CB"] },
  teal: { slices: ["#0F766E", "#12988B", "#2ABEAE", "#98E0D8"], texts: ["#0F766E", "#0F766E", "#0F766E", "#0F766E"] },
  lg_red: { slices: ["#A50034", "#D73568", "#E780A0", "#F4C7D5"], texts: ["#A50034", "#C82659", "#C82659", "#C82659"] },
  burgundy: { slices: ["#800020", "#BE2F57", "#D67D96", "#EEC9D4"], texts: ["#800020", "#BE2F57", "#BE2F57", "#BE2F57"] },
  orange: { slices: ["#C2410C", "#E66213", "#FA9149", "#FDC8A4"], texts: ["#C2410C", "#C2410C", "#C2410C", "#C2410C"] },
};

export const resolveV4Donut = (themeId?: string): V4DonutColors =>
  themeId && Object.prototype.hasOwnProperty.call(V4_DONUT, themeId) ? V4_DONUT[themeId] : V4_DONUT.lg_red;

export const cardGradient = (a: V4Accent = V4_ACCENTS.lg_red) => `linear-gradient(135deg, ${a.main} 0%, ${a.end} 100%)`;
export const bgGradient = (a: V4Accent = V4_ACCENTS.lg_red) => `linear-gradient(135deg, ${a.main} 0%, ${a.bgEnd} 100%)`;

export const V4 = {
  // 색: 기본 LG 레드 계열, 글자, 보조, 선 네 가지만
  red: V4_ACCENTS.lg_red.main,
  redEnd: V4_ACCENTS.lg_red.end,
  redBgEnd: V4_ACCENTS.lg_red.bgEnd,
  pink: V4_ACCENTS.lg_red.tint,
  text: "#0F172A",
  sub: "#64748B",
  muted: "#94A3B8",
  line: "#E5E7EB",
  barTrack: "#E2E8F0",
  track: "#CBD5E1", // 막대 빈 칸·갈래선 (강조 전)
  warn: "#C81E1E", // 경고 빨강 (v3 EX.warn 과 같은 값). 경고 아이콘 칸·경고 Callout 카드·표의 경고 행 엑스
  warnLine: "#E5484D", // 경고 카드 위쪽 얇은 강조선
  warnTint: "#FBE9E9", // 경고 행 엑스 바탕
  soft: "#F1F5F9", // 옅은 회색 칸 (비교 왼쪽 꼬리표·표의 엑스 바탕)
  edge: 8, // 넓은 강조색 면의 얇은 강조선 굵기 (단색 면 + 선, 그라데이션 대신)
  bg: "#F2F3F7",
  white: "#FFFFFF",
  // 배치
  padX: 120,
  innerW: 1920 - 2 * 120, // 1680
  chipTop: 96,
  chipH: 52,
  chipText: 26,
  labelText: 24, // 번호 라벨(STEP 01, CHECK 01, 꼬리표)·작은 칩. 라벨 최소
  minLabel: 24, // 라벨 최소 글자 크기 (칩·STEP·CHECK·번호)
  minBody: 28, // 본문 최소 글자 크기 (CLAUDE.md, 1080p 기준)
  titleGap: 28,
  titleSize: 76,
  titleLineH: 92,
  contentTop: 380,
  contentBottom: 880, // 아래는 자막 자리 (자막 1줄 띠 윗변 968, lift 최대일 때 914)
  radius: 34,
  gap: 28,
};
export const CONTENT_H = V4.contentBottom - V4.contentTop; // 500

export const redGradient = cardGradient(V4_ACCENTS.lg_red);
export const redBgGradient = bgGradient(V4_ACCENTS.lg_red);

// 굵기: 숫자 Light, 제목·본문 Medium, 강조 Bold
export const W = { light: 300, regular: 400, medium: 500, bold: 700 };
