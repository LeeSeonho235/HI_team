import type {
  ExplainCalloutProps,
  ExplainChecklistProps,
  ExplainContrastProps,
  ExplainFlowProps,
  ExplainLinesProps,
  ExplainSlideProps,
  SceneProps,
} from "../types";
import type { V4Props } from "./common";

const splitStep = (raw: string): { title: string; desc: string } => {
  for (const sep of [" — ", " - ", ": "]) {
    const idx = raw.indexOf(sep);
    if (idx > 0 && idx < raw.length - sep.length) {
      return { title: raw.slice(0, idx).trim(), desc: raw.slice(idx + sep.length).trim() };
    }
  }
  return { title: raw, desc: "" };
};

// 서버가 보내는 기존 설명형 SceneProps(layoutVersion: 4, v4 키 없음)를 v4 벤토 컴포넌트용 V4Props 로 변환한다.
// 표(explain_table)·방사형(explain_fanout)처럼 전용 구조가 필요한 템플릿은 null 을 돌려 기존 v3 로 안전하게 폴백한다.
export const adaptToV4 = (p: SceneProps): V4Props | null => {
  const raw = p as unknown as Partial<V4Props> & ExplainSlideProps;
  if (raw.v4) return raw as V4Props;

  const base = {
    ...p,
    layoutVersion: 4 as const,
    v4Theme: p.theme,
    chip: raw.label,
    slideIn: raw.slideIn,
    slideOut: raw.slideOut,
  };

  switch (p.template) {
    case "explain_lines": {
      const ex = p as ExplainLinesProps;
      const n = ex.bullets.length;
      if (n === 1) {
        return {
          ...base,
          v4: "callout",
          chip: raw.label ?? "핵심 안내",
          calloutLines: [p.title],
          subtitle: ex.bullets[0],
        };
      }
      if (n === 2 || ex.preview || ex.tones?.includes("warn")) {
        return { ...base, v4: "list_red", bullets: ex.bullets };
      }
      if (n === 3) {
        return { ...base, v4: "columns", bullets: ex.bullets };
      }
      return { ...base, v4: "bento", bullets: ex.bullets };
    }

    case "explain_flow": {
      const ex = p as ExplainFlowProps;
      return {
        ...base,
        v4: "timeline",
        bullets: ex.bullets,
        steps: ex.bullets.map((b, i) => ({
          step: `STEP ${String(i + 1).padStart(2, "0")}`,
          ...splitStep(b),
        })),
      };
    }

    case "explain_contrast": {
      const ex = p as ExplainContrastProps;
      const leftLabel = ex.labels?.[0] ?? "잘못된 예";
      const rightLabel = ex.labels?.[1] ?? "올바른 예";
      return {
        ...base,
        v4: "compare",
        bullets: ex.bullets,
        compare: {
          left: { badge: "BEFORE", heading: leftLabel, items: [ex.bullets[0] ?? ""] },
          right: { badge: "AFTER", heading: rightLabel, items: [ex.bullets[1] ?? ""] },
        },
      };
    }

    case "explain_callout": {
      const ex = p as ExplainCalloutProps;
      return {
        ...base,
        v4: "callout",
        chip: ex.badge || raw.label || "핵심 안내",
        calloutLines: ex.bullets.length > 0 ? ex.bullets : [p.title],
        subtitle: ex.bullets.length > 0 ? p.title : undefined,
      };
    }

    case "explain_checklist": {
      const ex = p as ExplainChecklistProps;
      return {
        ...base,
        v4: "label_rows",
        bullets: ex.bullets,
        labels: ex.bullets.map((_, i) => `CHECK ${String(i + 1).padStart(2, "0")}`),
      };
    }

    default:
      return null;
  }
};
