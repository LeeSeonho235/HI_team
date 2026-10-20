import type { CSSProperties } from "react";

// 흰 배경 템플릿(title_bullets V2, checklist, cards, steps)의 세로 배치. 안전 영역(위아래 여백 140px, y 140~940)의 높이 안에서
// 콘텐츠 블록(포인트 선 + 제목 + 본문)을 수직 중앙에 두고, 시각적 중심이 약간 위로 오도록 UP_BIAS 의 절반만큼 올린다.
// 항목 수별 크기는 각 레이아웃의 단계 상수다 (DOM 측정·랜덤·시각 함수 없음).
export const SAFE_H = 1080 - 140 * 2;
const UP_BIAS = 60;

export const blockStyle: CSSProperties = {
  height: SAFE_H,
  boxSizing: "border-box",
  display: "flex",
  flexDirection: "column",
  justifyContent: "center",
  paddingBottom: UP_BIAS,
};
