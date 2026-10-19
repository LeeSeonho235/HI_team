import type { SceneProps } from "./types";

// 템플릿별 강조 대상(e1..eN)의 개수. server/media/templates.py 의 expected_markers 와 같은 규칙이어야 한다.
//   image_focus: 그림 e1 + 캡션 e2..   steps, cards, title_bullets: 항목 순서대로   section_title: 없음
export const cueTargetCount = (props: SceneProps): number => {
  if (props.template === "section_title") return 0;
  if (props.template === "image_focus") return props.bullets.length + 1;
  return props.bullets.length;
};
