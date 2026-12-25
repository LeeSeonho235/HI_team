import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { COUNT } from "../explainer/countUp";
import { progress } from "../explainer/common";
import { TEXT, V4Band, V4Body, V4Frame, V4Header, V4Panel, itemEnter, useAppear, useBand, useCueState, type V4Props } from "./common";
import { revealAt } from "./motion";
import { fitNumbersSame } from "./fit";
import { CONTENT_H, V4, W, barSoftOf, resolveV4Accent } from "./tokens";

// 가로 막대 그래프: 흰 판 안에서 막대가 왼쪽에서 자라며 수치를 비교한다. 빈 막대 바탕은 없다.
// 항목 이름은 처음부터 보이고, 막대가 자라기 시작하는 시각(그 항목을 말할 때)에 숫자가 나타나며 센다 (그 전에는 "0분"을 보이지 않는다).
// 지금 읽는 줄은 판 안쪽 8px 여백 안에서 accent.main 단색 띠 + 흰 이름·막대·숫자. 띠는 앞 줄에서 다음 줄로 미끄러지고 (motion.ts bandAt),
// 띠가 덮은 곳만 흰 글자로 보인다 (common.tsx V4Band). 띠 밖 막대는 accent.end 를 흰색에 40% 섞은 옅은 단색(tokens.ts barSoftOf). 이름은 늘 Bold (띠 안·밖 같은 자리).
// 숫자는 Bold, 모든 줄이 같은 크기 (가장 긴 수가 숫자 칸에 들어가는 가장 큰 크기, 84부터, fit.ts). 단위는 36.
// 4줄 이상: 판 위아래 여백을 줄여 줄 높이를 확보하고(48 -> 12), 강조 띠를 줄 위아래 3px 안쪽에 둔다
// (줄 119 - 6 = 띠 113, 이름 52 + 간격 4 + 설명 36 = 92 -> 글과 띠 가장자리 위아래 10px 이상). 3줄 이하는 예전 그대로.
const PAD_X = 64;
const PAD_Y = 48;
const PAD_Y_DENSE = 12;
const LABEL_W = 320;
const NUM_MAX_W = 420;
const UNIT = 36;
export const BarChart = ({ title, chip, bars = [], cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bars.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const maxVal = Math.max(...bars.map((b) => b.max ?? b.value), 1);
  const cardE = itemEnter(frame, 0, "up");
  const dense = n >= 4;
  const padY = dense ? PAD_Y_DENSE : PAD_Y;
  const bandY = dense ? 3 : 4; // 강조 띠의 줄 안쪽 위아래 여백
  const rowH = Math.floor((CONTENT_H - 2 * padY) / Math.max(n, 1));
  const num = fitNumbersSame(bars.map((b) => ({ num: String(b.value), unit: b.unit })), NUM_MAX_W, { max: 84, min: 48, unitOf: () => UNIT, gap: 6 });
  const numW = Math.min(NUM_MAX_W, num.width + 8);

  const band = useBand(n, cues, durationInSeconds, (i) => ({ x: V4.panelInset, y: padY + i * rowH + bandY, w: V4.innerW - 2 * V4.panelInset, h: rowH - 2 * bandY }));
  const box = { width: V4.innerW, height: CONTENT_H, padding: `${padY}px ${PAD_X}px`, display: "flex", flexDirection: "column" as const };

  // 줄들. on = 띠 안의 흰 사본 (같은 배치)
  const rows = (on: boolean) =>
    bars.map((bar, i) => {
      const dim = state.dim[i] ?? 0;
      const start = starts[i]; // 막대가 자라고 숫자가 나타나 올라가는 시각 = 그 항목을 말할 때 (motion.ts)
      const barP = interpolate(frame, [start, start + 26], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      });
      const countP = progress(frame, start, COUNT.frames);
      const ratio = Math.max(0.08, Math.min(1, bar.value / maxVal));
      const widthPct = (ratio * barP * 100).toFixed(2);
      const baseColor = on ? V4.white : interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
      const noteColor = on ? V4.onAccentSub : V4.sub;

      return (
        <div key={i} style={{ position: "relative", height: rowH, display: "flex", alignItems: "center", gap: 40 }}>
          <div style={{ position: "relative", width: LABEL_W, flexShrink: 0 }}>
            <div style={{ fontSize: 40, lineHeight: "52px", fontWeight: W.bold, color: baseColor, ...TEXT }}>{bar.label}</div>
            {bar.note ? <div style={{ marginTop: 4, fontSize: 28, lineHeight: "36px", fontWeight: W.medium, color: noteColor, ...TEXT }}>{bar.note}</div> : null}
          </div>

          <div style={{ position: "relative", flex: 1, height: 40 }}>
            <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${widthPct}%`, borderRadius: 20, backgroundColor: on ? V4.white : barSoftOf(accent) }} />
          </div>

          <div style={{ position: "relative", width: numW, flexShrink: 0, textAlign: "right", whiteSpace: "nowrap", opacity: revealAt(frame, start) }}>
            <CountNumber
              num={String(bar.value)}
              p={countP}
              style={{ fontSize: num.size, lineHeight: `${num.size}px`, fontWeight: W.bold, letterSpacing: "-0.03em", color: baseColor }}
            />
            <span style={{ marginLeft: 6, fontSize: UNIT, fontWeight: W.bold, color: baseColor }}>{bar.unit}</span>
          </div>
        </div>
      );
    });

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
      <V4Panel style={{ height: CONTENT_H, padding: `${padY}px ${PAD_X}px`, display: "flex", flexDirection: "column", ...cardE }}>
        {rows(false)}
        <V4Band rect={band} accent={accent} radius={V4.radius - V4.panelInset} box={box}>
          {rows(true)}
        </V4Band>
      </V4Panel>
      </V4Body>
    </V4Frame>
  );
};
