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
import { V3, V3Background, isLayoutV3 } from "./v3";

// 설명형 템플릿 표. 임시로 Scene.tsx 의 LAYOUTS 와 분리해 두었다: 서버 계약(templates.py 의 RENDERABLE)에 아직 없어서,
// LAYOUTS 키 = RENDERABLE 을 확인하는 test_templates 를 지키기 위함. 서버 PR 에서 LAYOUTS 로 합치고 테스트를 함께 고친다.
// 설명형은 모두 SlideTransition 으로 감싼다(씬 시작에 밀려 들어오고 끝에 밀려 나감, 기본 둘 다 켬).
// 밀려 나갈 때는 Scene 의 끝 페이드 아웃을 끄고(fadeOut false), slideOut=false 면 기존 페이드 아웃을 그대로 쓴다.
type Layout = { render: (props: SceneProps) => ReactElement; bg: (theme: Theme, props: SceneProps) => string; fadeOut?: (props: SceneProps) => boolean };

const slideOf = (p: SceneProps) => {
  const s = p as ExplainSlideProps;
  return { slideIn: s.slideIn !== false, slideOut: s.slideOut !== false };
};
const v3 = (p: SceneProps) => isLayoutV3((p as ExplainSlideProps).layoutVersion);
// 배치 버전 3 은 배경을 전환 바깥 층(V3Background)에 그리고, 끝 페이드 아웃도 그 바탕색으로 덮는다. 버전 1·2 는 예전 그대로.
const slide = (p: SceneProps, el: ReactElement) =>
  v3(p) ? <SlideTransition {...slideOf(p)} background={<V3Background />}>{el}</SlideTransition> : <SlideTransition {...slideOf(p)}>{el}</SlideTransition>;
const exBg = (_t: Theme, p: SceneProps) => (v3(p) ? V3.bg : EX.bg);
const fadeOut = (p: SceneProps) => !slideOf(p).slideOut;

export const EXPLAINER_LAYOUTS: Partial<Record<TemplateName, Layout>> = {
  explain_lines: { render: (p) => slide(p, <ExplainLines {...(p as ExplainLinesProps)} />), bg: exBg, fadeOut },
  explain_fanout: { render: (p) => slide(p, <ExplainFanout {...(p as ExplainFanoutProps)} />), bg: exBg, fadeOut },
  explain_table: { render: (p) => slide(p, <ExplainTable {...(p as ExplainTableProps)} />), bg: exBg, fadeOut },
  explain_flow: { render: (p) => slide(p, <ExplainFlow {...(p as ExplainFlowProps)} />), bg: exBg, fadeOut },
  explain_callout: { render: (p) => slide(p, <ExplainCallout {...(p as ExplainCalloutProps)} />), bg: exBg, fadeOut },
  explain_contrast: { render: (p) => slide(p, <ExplainContrast {...(p as ExplainContrastProps)} />), bg: exBg, fadeOut },
  explain_checklist: { render: (p) => slide(p, <ExplainChecklist {...(p as ExplainChecklistProps)} />), bg: exBg, fadeOut },
};
