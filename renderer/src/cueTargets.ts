import type { SceneProps } from "./types";

// 템플릿별 강조 대상(e1..eN)의 개수. server/media/templates.py 의 expected_markers 와 같은 규칙이어야 한다.
//   image_focus, slide_image: 그림 e1 + 캡션(항목) e2..   steps, cards, title_bullets, checklist: 항목 순서대로   section_title: 없음
//   big_statement: e1 하나   definition: e1 용어, e2 정의 (모두 bullets.length 와 같다)
//   explain_lines: 문장 순서대로   explain_fanout: 항목 순서대로 (중심 개념 hub 는 마커 없음)
//   explain_table: 행 순서대로 (열 이름 columns 는 마커 없음)   explain_flow: 단계 순서대로   explain_callout: 문장 순서대로 (강조 라벨 badge 는 마커 없음)
//   explain_checklist: 확인 항목 순서대로
//   explain_contrast: e1 왼쪽(잘못된 예), e2 오른쪽(올바른 예) (칸 라벨 labels 는 마커 없음)
export const cueTargetCount = (props: SceneProps): number => {
  if (props.template === "section_title") return 0;
  if (props.template === "image_focus" || props.template === "slide_image") return props.bullets.length + 1;
  return props.bullets.length;
};
