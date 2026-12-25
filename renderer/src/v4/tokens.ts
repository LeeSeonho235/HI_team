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

// 꺾은선 그래프(LineChart.tsx) 선 색 (다른 템플릿은 쓰지 않는다, 2026-12-22). 새 색 없이 각 테마의 값에서 고른다:
// 밝은 강조색(end)이 흰 판·선 아래 면(tint) 모두 3:1 이상이면 end, 아니면 같은 테마의 bgEnd (teal end 2.49·orange end 2.80 -> bgEnd 3.74·3.56).
// 흰 판 / tint 명암비: lg_red 4.45/3.79 · burgundy 6.35/5.58 · navy 3.68/3.19 · teal 3.74/3.31 · orange 3.56/3.19 (check-v4-adapter 23번).
// 말하는 점·큰 숫자·시기 알약은 accent.main, 선 아래 면은 accent.tint 단색.
export const V4_LINE: Record<string, string> = {
  lg_red: V4_ACCENTS.lg_red.end,
  burgundy: V4_ACCENTS.burgundy.end,
  navy: V4_ACCENTS.navy.end,
  teal: V4_ACCENTS.teal.bgEnd,
  orange: V4_ACCENTS.orange.bgEnd,
};

export const resolveV4Line = (themeId?: string): string =>
  themeId && Object.prototype.hasOwnProperty.call(V4_LINE, themeId) ? V4_LINE[themeId] : V4_LINE.lg_red;

// 강조 카드·칸·줄은 accent.main 단색이다 (그라데이션 없음, 2026-12-22). 흰 글자 명암비: navy 10.4 · lg_red 7.9 · burgundy 10.8 · teal 5.5 · orange 5.2.

export const V4 = {
  // 색: 기본 LG 레드 계열, 글자, 보조, 선 네 가지만
  red: V4_ACCENTS.lg_red.main,
  redEnd: V4_ACCENTS.lg_red.end,
  redBgEnd: V4_ACCENTS.lg_red.bgEnd,
  pink: V4_ACCENTS.lg_red.tint,
  text: "#0F172A",
  sub: "#64748B", // 흰 판 위 보조 글·말하지 않는 항목 글 (흰 바탕 4.76:1)
  subOnBg: "#566476", // 회색 바탕(bg) 위에 바로 놓이는 보조 글·말하지 않는 항목 글 (bg 5.44:1, 흰 6.03:1, 테마 tint 4.5:1 이상)
  muted: "#94A3B8", // 글자가 아닌 표시(엑스·줄표)와 자리표시에만
  line: "#E5E7EB",
  barTrack: "#E2E8F0",
  track: "#CBD5E1", // 막대 빈 칸·갈래선 (강조 전)
  // 강조색(accent.main) 위 흰 글자: 본문은 white, 보조 글(라벨·설명·단위)은 onAccentSub (다섯 테마 4.76:1 이상, 85% 는 teal 4.42·orange 4.17 로 모자랐다),
  // 글자가 아닌 표시(표의 엑스·줄표)는 onAccentMark (3:1 이상). check-v4-adapter 22번.
  onAccentSub: "rgba(255, 255, 255, 0.94)",
  onAccentMark: "rgba(255, 255, 255, 0.75)",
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
  chipTop: 96, // 표지 brand 글 위치 (시연 fixture 만)
  chipH: 52, // Callout 칩
  chipText: 26, // Callout 칩 글
  // 머리글 (V4Header): y 92 에 강조색 글자 라벨(32 Bold, 줄높이 44), 간격 16, 제목(y 152, 크기는 textBudget.ts v4TitleStep: 한 줄 92/112, 두 줄 80/96 -> 72/88 -> 64/78)
  headerTop: 92,
  headerLabel: 32,
  headerLabelLineH: 44,
  headerGap: 16,
  labelText: 24, // 번호 라벨(STEP 01, CHECK 01, 꼬리표)·작은 칩. 라벨 최소
  minLabel: 24, // 라벨 최소 글자 크기 (칩·STEP·CHECK·번호)
  minBody: 28, // 본문 최소 글자 크기 (CLAUDE.md, 1080p 기준)
  contentTop: 380,
  contentBottom: 880, // 아래는 자막 자리 (자막 1줄 띠 윗변 968, lift 최대일 때 914)
  radius: 34,
  panelInset: 8, // 흰 판 하나 안의 강조 칸·줄과 판 가장자리 사이 (BigNumbers·TableV4·LabelRows)
  gap: 28,
};
export const CONTENT_H = V4.contentBottom - V4.contentTop; // 500

// 두 색을 섞은 단색 (#RRGGBB). t = fg 의 비율 (0~1). 넓은 면은 그라데이션 대신 이런 단색을 쓴다.
export const mixHex = (fg: string, bg: string, t: number): string => {
  const ch = (hex: string, k: number) => parseInt(hex.slice(1 + 2 * k, 3 + 2 * k), 16);
  return `#${[0, 1, 2].map((k) => Math.round(ch(fg, k) * t + ch(bg, k) * (1 - t)).toString(16).padStart(2, "0")).join("").toUpperCase()}`;
};
// 아이콘 원·칸 바탕 (FanoutV4·Timeline·Compare): 밝은 강조색(end)을 흰색에 ICON_BG_MIX 만큼 섞은 단색 (tint 보다 조금 더 색이 보인다).
// 그 위 아이콘 선(accent.main)은 다섯 테마 모두 3:1 이상 (그래픽 기준, check-v4-adapter 21번).
export const ICON_BG_MIX = 0.2;
export const iconBgOf = (a: V4Accent) => mixHex(a.end, V4.white, ICON_BG_MIX);
// 막대 그래프의 강조되지 않은 막대 (BarChart): 밝은 강조색(end)을 흰색에 BAR_SOFT_MIX 만큼 섞은 옅은 단색 (강조 줄의 강조색 띠 + 흰 막대보다 덜 눈에 띄게).
export const BAR_SOFT_MIX = 0.4;
export const barSoftOf = (a: V4Accent) => mixHex(a.end, V4.white, BAR_SOFT_MIX);

// 굵기: 숫자 Light, 제목·본문 Medium, 강조 Bold
export const W = { light: 300, regular: 400, medium: 500, bold: 700 };
