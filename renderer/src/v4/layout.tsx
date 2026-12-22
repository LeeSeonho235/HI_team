import type { ReactElement } from "react";
import { AbsoluteFill } from "remotion";
import { EXPLAINER_LAYOUTS } from "../explainer/layouts";
import type { SceneProps, TemplateName } from "../types";
import { adaptToV4 } from "./adapter";
import { BarChart } from "./BarChart";
import { Bento } from "./Bento";
import { BigNumbers } from "./BigNumbers";
import { Callout } from "./Callout";
import { Columns } from "./Columns";
import { Compare } from "./Compare";
import type { V4Kind, V4Props } from "./common";
import { Cover } from "./Cover";
import { DonutChart } from "./DonutChart";
import { FanoutV4 } from "./FanoutV4";
import { LabelRows } from "./LabelRows";
import { LineChart } from "./LineChart";
import { ListRed } from "./ListRed";
import { TableV4 } from "./TableV4";
import { Timeline } from "./Timeline";
import { V4, isLayoutV4, resolveV4Accent } from "./tokens";
import {
  V4Transition,
  V4_OPENING_TRANSITIONS,
  isOpeningTransitionKind,
  type V4OpeningTransitionKind,
  type V4TransitionKind,
} from "./transitions";

// 배치 버전 4: Scene.tsx 가 props.layoutVersion === 4 일 때 이 표를 쓴다.
// v4 키가 있으면 시연·직접 지정 모드로, 없으면 adapter.ts 로 기존 서버 템플릿을 자동 변환한다.
const KINDS: Record<V4Kind, (p: V4Props) => ReactElement> = {
  cover: Cover,
  list_red: ListRed,
  columns: Columns,
  bento: Bento,
  big_numbers: BigNumbers,
  bar_chart: BarChart,
  donut_chart: DonutChart,
  line_chart: LineChart,
  callout: Callout,
  timeline: Timeline,
  compare: Compare,
  label_rows: LabelRows,
  fanout: FanoutV4,
  table: TableV4,
};

const DEFAULT_TRANSITION: Record<V4Kind, V4TransitionKind> = {
  cover: "fade",
  list_red: "slide-left",
  columns: "slide-up",
  bento: "fade",
  big_numbers: "zoom-soft",
  bar_chart: "slide-left",
  donut_chart: "zoom-soft",
  line_chart: "slide-left",
  callout: "zoom-soft",
  timeline: "slide-up",
  compare: "slide-left",
  label_rows: "fade",
  fanout: "fade",
  table: "slide-up",
};

// 영상마다 첫 장면 전환이 단조롭게 반복되지 않도록 제목 기반 결정론적 해시로 우->좌 2종 중 하나를 자동 배정한다.
// AI 호출이나 난수를 쓰지 않아 추가 비용·프레임 불일치가 전혀 없다.
const pickOpeningExit = (seed: string): V4OpeningTransitionKind => {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return V4_OPENING_TRANSITIONS[(h >>> 0) % V4_OPENING_TRANSITIONS.length];
};

const fallbackV3 = (p: SceneProps) => {
  const key = (p.template ?? "title_bullets") as TemplateName;
  const layout = EXPLAINER_LAYOUTS[key];
  if (!layout) return null;
  const v3Props = { ...p, layoutVersion: 3 } as SceneProps;
  return { layout, props: v3Props };
};

export const isV4Scene = (p: SceneProps) => isLayoutV4((p as { layoutVersion?: unknown }).layoutVersion);

export const V4_LAYOUT = {
  render: (p: SceneProps) => {
    const v = adaptToV4(p);
    if (!v) {
      const fb = fallbackV3(p);
      if (fb) return fb.layout.render(fb.props);
      throw new Error(`배치 버전 4 에서 지원하지 않는 템플릿: ${String(p.template)}`);
    }
    const Kind = KINDS[v.v4];
    if (!Kind) throw new Error(`배치 버전 4 에 없는 모습: ${String(v.v4)}`);
    const baseKind = DEFAULT_TRANSITION[v.v4] ?? "slide-left";
    const explicitTransition = (p as { transition?: V4TransitionKind }).transition ?? v.transition;
    const kind = explicitTransition ?? baseKind;
    // 첫 장면(slideIn === false && slideOut === true)이 다음 장면으로 넘어갈 때만
    // 우->좌 자체 완결형 오프닝 전환 2종 중 하나를 1회 발동한다.
    const isOpeningExit = v.slideIn === false && v.slideOut === true;
    const openingSeed = `${v.title ?? ""}|${v.chip ?? ""}|${v.v4}`;
    const exitKind: V4TransitionKind = isOpeningExit
      ? isOpeningTransitionKind(explicitTransition)
        ? explicitTransition
        : pickOpeningExit(openingSeed)
      : kind;
    const accent = resolveV4Accent(v.v4Theme);
    return (
      <V4Transition
        kind={isOpeningTransitionKind(kind) ? baseKind : kind}
        exitKind={exitKind}
        enter={v.slideIn !== false}
        exit={v.slideOut !== false}
        accent={accent}
        background={<AbsoluteFill style={{ backgroundColor: V4.bg }} />}
      >
        <Kind {...v} />
      </V4Transition>
    );
  },
  bg: () => V4.bg,
  fadeOut: (p: SceneProps) => {
    const v = adaptToV4(p);
    if (!v) {
      const fb = fallbackV3(p);
      return fb?.layout.fadeOut ? fb.layout.fadeOut(fb.props) : true;
    }
    return v.slideOut === false;
  },
};
