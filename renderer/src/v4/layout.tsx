import type { ReactElement } from "react";
import { AbsoluteFill } from "remotion";
import type { SceneProps } from "../types";
import { BarChart } from "./BarChart";
import { Bento } from "./Bento";
import { BigNumbers } from "./BigNumbers";
import { Callout } from "./Callout";
import { Columns } from "./Columns";
import { Compare } from "./Compare";
import type { V4Kind, V4Props } from "./common";
import { Cover } from "./Cover";
import { LabelRows } from "./LabelRows";
import { ListRed } from "./ListRed";
import { Timeline } from "./Timeline";
import { V4, isLayoutV4 } from "./tokens";
import { V4Transition, type V4TransitionKind } from "./transitions";

// 배치 버전 4 (시연용): Scene.tsx 가 props.layoutVersion === 4 일 때만 이 표를 쓴다. 모습은 props.v4 로 고른다.
const KINDS: Record<V4Kind, (p: V4Props) => ReactElement> = {
  cover: Cover,
  list_red: ListRed,
  columns: Columns,
  bento: Bento,
  big_numbers: BigNumbers,
  bar_chart: BarChart,
  callout: Callout,
  timeline: Timeline,
  compare: Compare,
  label_rows: LabelRows,
};

const DEFAULT_TRANSITION: Record<V4Kind, V4TransitionKind> = {
  cover: "fade",
  list_red: "slide-left",
  columns: "slide-up",
  bento: "fade",
  big_numbers: "zoom-soft",
  bar_chart: "slide-left",
  callout: "zoom-soft",
  timeline: "slide-up",
  compare: "slide-left",
  label_rows: "fade",
};

export const isV4Scene = (p: SceneProps) => isLayoutV4((p as { layoutVersion?: unknown }).layoutVersion);

export const V4_LAYOUT = {
  render: (p: SceneProps) => {
    const v = p as unknown as V4Props;
    const Kind = KINDS[v.v4];
    if (!Kind) throw new Error(`배치 버전 4 에 없는 모습: ${String(v.v4)}`);
    const kind = v.transition ?? DEFAULT_TRANSITION[v.v4] ?? "slide-left";
    return (
      <V4Transition
        kind={kind}
        enter={v.slideIn !== false}
        exit={v.slideOut !== false}
        background={<AbsoluteFill style={{ backgroundColor: V4.bg }} />}
      >
        <Kind {...v} />
      </V4Transition>
    );
  },
  bg: () => V4.bg,
  fadeOut: (p: SceneProps) => (p as unknown as V4Props).slideOut === false,
};
