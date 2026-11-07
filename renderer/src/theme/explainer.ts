import { COLORS } from "./tokens";

// 설명형(explainer) 템플릿(explain_lines, explain_fanout, explain_table, explain_flow, explain_callout, explain_contrast, explain_checklist)의 토큰. 흰 배경 + 포인트 색 하나(theme.primary) + 경고만 빨강.
// 포인트 색은 팔레트에서 읽는다 (강의 하나에 팔레트 하나: 기본 권장 navy, burgundy·orange 는 경고 빨강과 가까워 비권장).
// 글 길이 한도와 글자 크기 단계는 explainer/textBudget.ts (서버 계약도 같은 계산을 써야 한다).
export const EX = {
  bg: "#FFFFFF",
  text: COLORS.text, // #1A1A1A, 흰 배경 대비 17.4
  subText: "#5B6270", // 대비 6.13
  warn: "#C81E1E", // 경고(아이콘, 화살표, 밑줄). 대비 5.74
  rule: "#D5D9E0", // 표의 행 구분선 (글자가 아닌 선이라 대비 기준 없음)
  padX: 160,
  safeTop: 140,
  safeBottom: 940,
  titleBarW: 80,
  titleBarH: 8,
  titleBarGap: 24,
  titleSize: 60,
  titleLineH: 72,
  // 본문·중심 개념·항목 글자 크기와 줄 높이는 단계로 고른다: explainer/textBudget.ts 의 STEPS
  iconBox: 64,
  iconGap: 36,
  iconStrokePx: 4, // 화면 기준 선 굵기 (24 격자로는 4 * 24 / iconBox)
  lineStroke: 4, // 도식 선, 화살표
  underlineH: 6,
  // 지금 말하지 않는 요소의 불투명도 바닥. 1 이면 흐리지 않는다 (참고 영상처럼 앞 문장을 그대로 둔다).
  dimOpacity: 1,
  // 장면 사이 전환 (explainer/SlideTransition.tsx): 화면 폭 하나만큼, 들어오기·나가기 각각 18프레임(0.6초), 곡선 sin.
  // 나가기 18프레임은 씬 끝 여유(음성 끝 + 0.8초 = 24프레임 이상) 안에 들어간다.
  slideDistance: 1920,
  slideFrames: 18,
};

// 제목 블록(포인트 막대 + 제목 한 줄) 아래 본문이 시작하는 y. 안전 영역 위 140 + 막대 8 + 24 + 제목 72 + 간격 72.
export const EX_BODY_TOP = EX.safeTop + EX.titleBarH + EX.titleBarGap + EX.titleLineH + 72; // 316
