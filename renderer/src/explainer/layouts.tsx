import type { ReactElement } from "react";
import { EX } from "../theme/explainer";
import type { Theme } from "../theme/palettes";
import type {
  ExplainCalloutProps,
  ExplainChecklistProps,
  ExplainContrastProps,
  ExplainFanoutProps,
  ExplainFlowProps,
  ExplainLinesProps,
  ExplainSlideProps,
  ExplainTableProps,
  SceneProps,
  TemplateName,
} from "../types";
import { ExplainCallout } from "./ExplainCallout";
import { ExplainChecklist } from "./ExplainChecklist";
import { ExplainContrast } from "./ExplainContrast";
import { ExplainFanout } from "./ExplainFanout";
import { ExplainFlow } from "./ExplainFlow";
import { ExplainLines } from "./ExplainLines";
import { ExplainTable } from "./ExplainTable";
import { SlideTransition } from "./SlideTransition";

// 설명형 템플릿 표. 임시로 Scene.tsx 의 LAYOUTS 와 분리해 두었다: 서버 계약(templates.py 의 RENDERABLE)에 아직 없어서,
// LAYOUTS 키 = RENDERABLE 을 확인하는 test_templates 를 지키기 위함. 서버 PR 에서 LAYOUTS 로 합치고 테스트를 함께 고친다.
// 설명형은 모두 SlideTransition 으로 감싼다(씬 시작에 밀려 들어오고 끝에 밀려 나감, 기본 둘 다 켬).
// 밀려 나갈 때는 Scene 의 끝 페이드 아웃을 끄고(fadeOut false), slideOut=false 면 기존 페이드 아웃을 그대로 쓴다.
type Layout = { render: (props: SceneProps) => ReactElement; bg: (theme: Theme) => string; fadeOut?: (props: SceneProps) => boolean };

const slideOf = (p: SceneProps) => {
  const s = p as ExplainSlideProps;
  return { slideIn: s.slideIn !== false, slideOut: s.slideOut !== false };
};
const slide = (p: SceneProps, el: ReactElement) => <SlideTransition {...slideOf(p)}>{el}</SlideTransition>;
const fadeOut = (p: SceneProps) => !slideOf(p).slideOut;

export const EXPLAINER_LAYOUTS: Partial<Record<TemplateName, Layout>> = {
  explain_lines: { render: (p) => slide(p, <ExplainLines {...(p as ExplainLinesProps)} />), bg: () => EX.bg, fadeOut },
  explain_fanout: { render: (p) => slide(p, <ExplainFanout {...(p as ExplainFanoutProps)} />), bg: () => EX.bg, fadeOut },
  explain_table: { render: (p) => slide(p, <ExplainTable {...(p as ExplainTableProps)} />), bg: () => EX.bg, fadeOut },
  explain_flow: { render: (p) => slide(p, <ExplainFlow {...(p as ExplainFlowProps)} />), bg: () => EX.bg, fadeOut },
  explain_callout: { render: (p) => slide(p, <ExplainCallout {...(p as ExplainCalloutProps)} />), bg: () => EX.bg, fadeOut },
  explain_contrast: { render: (p) => slide(p, <ExplainContrast {...(p as ExplainContrastProps)} />), bg: () => EX.bg, fadeOut },
  explain_checklist: { render: (p) => slide(p, <ExplainChecklist {...(p as ExplainChecklistProps)} />), bg: () => EX.bg, fadeOut },
};
