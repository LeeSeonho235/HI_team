import type { ReactElement } from "react";
import { EX } from "../theme/explainer";
import type { Theme } from "../theme/palettes";
import type { ExplainCalloutProps, ExplainFanoutProps, ExplainFlowProps, ExplainLinesProps, ExplainTableProps, SceneProps, TemplateName } from "../types";
import { ExplainCallout } from "./ExplainCallout";
import { ExplainFanout } from "./ExplainFanout";
import { ExplainFlow } from "./ExplainFlow";
import { ExplainLines } from "./ExplainLines";
import { ExplainTable } from "./ExplainTable";

// 설명형 템플릿 표. 임시로 Scene.tsx 의 LAYOUTS 와 분리해 두었다: 서버 계약(templates.py 의 RENDERABLE)에 아직 없어서,
// LAYOUTS 키 = RENDERABLE 을 확인하는 test_templates 를 지키기 위함. 서버 PR 에서 LAYOUTS 로 합치고 테스트를 함께 고친다.
type Layout = { render: (props: SceneProps) => ReactElement; bg: (theme: Theme) => string };

export const EXPLAINER_LAYOUTS: Partial<Record<TemplateName, Layout>> = {
  explain_lines: { render: (p) => <ExplainLines {...(p as ExplainLinesProps)} />, bg: () => EX.bg },
  explain_fanout: { render: (p) => <ExplainFanout {...(p as ExplainFanoutProps)} />, bg: () => EX.bg },
  explain_table: { render: (p) => <ExplainTable {...(p as ExplainTableProps)} />, bg: () => EX.bg },
  explain_flow: { render: (p) => <ExplainFlow {...(p as ExplainFlowProps)} />, bg: () => EX.bg },
  explain_callout: { render: (p) => <ExplainCallout {...(p as ExplainCalloutProps)} />, bg: () => EX.bg },
};
