import { interpolateColors, useCurrentFrame } from "remotion";
import { TEXT, V4Band, V4Body, V4Frame, V4Header, V4Panel, itemEnter, useAppear, useBand, useCueState, type V4Props } from "./common";
import { revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent } from "./tokens";
import { estimateLines, v4LabelRowsStep } from "../explainer/textBudget";

// 라벨 + 한 줄 요약: 흰 판 하나 안에 n줄, 줄 사이 연회색 선. 왼쪽은 글자 라벨(보조색 Medium), 오른쪽은 굵은 본문.
// 지금 읽는 줄은 판 안쪽 8px 여백 안에서 accent.main 단색 띠 + 흰 글자 (띠는 판 밖으로 나가지 않는다).
// 띠는 앞 줄에서 다음 줄로 미끄러지고 (motion.ts bandAt), 띠가 덮은 곳만 흰 글자로 보인다 (common.tsx V4Band).
// 라벨 칸 폭(4개 이상 260, 아니면 300)과 간격(40/56)은 예전 알약과 같아서 본문 글 폭·글 한도(v4LabelRowsStep)는 그대로다.
// 왼쪽 라벨 글자: 한 화면의 라벨은 모두 같은 크기. 모든 라벨이 라벨 칸 한 줄에 드는 가장 큰 크기(36 -> 32 -> 28),
// 한 줄에 안 들면 줄 높이 안에 드는 가장 큰 크기, 그래도 안 되면 최소 28. 라벨 칸 폭은 그대로라 본문 글 한도와 무관하다.
const LABEL_FONT = [36, 32, 28] as const;
const PAD_X = 56;
export const LabelRows = ({ title, chip, labels = [], bullets = [], cues, durationInSeconds, v4Theme, enterStyle = "left", audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = bullets.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const padY = n >= 5 ? 16 : 24;
  const labelW = n >= 4 ? 260 : 300;
  const fit = v4LabelRowsStep(bullets); // 시작 크기 5개 36 / 4개 44 / 3개 54, 넘치면 한 단계씩 줄인다 (textBudget.ts)
  const rowH = Math.floor((CONTENT_H - 2 * padY) / Math.max(n, 1));
  const labelTexts = bullets.map((_, i) => labels[i] ?? "");
  const labelLines = (sz: number) => Math.max(1, ...labelTexts.map((t) => estimateLines(t, labelW / sz)));
  const labelFont =
    LABEL_FONT.find((sz) => labelLines(sz) <= 1) ?? LABEL_FONT.find((sz) => labelLines(sz) * (sz + 12) <= rowH - 8) ?? LABEL_FONT[LABEL_FONT.length - 1];
  const cardE = itemEnter(frame, 0, "up");
  const box = { width: V4.innerW, height: CONTENT_H, padding: `${padY}px ${PAD_X}px` };
  const band = useBand(n, cues, durationInSeconds, (i) => ({ x: V4.panelInset, y: padY + i * rowH + 4, w: V4.innerW - 2 * V4.panelInset, h: rowH - 8 }));
  // 줄들: on = 띠 안의 흰 글자 사본 (같은 배치, 선·data-slot 없이)
  const rows = (on: boolean) =>
    bullets.map((text, i) => {
      const e = itemEnter(frame, i + 1, enterStyle);
      const dim = state.dim[i] ?? 0;
      const near = Math.max(state.highlight[i] ?? 0, state.highlight[i - 1] ?? 0); // 강조 띠에 닿는 선은 숨긴다
      const bodyColor = on ? V4.white : interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
      const labelColor = on ? V4.onAccentSub : V4.sub;
      return (
        <div key={i} style={{ position: "relative", height: rowH, display: "flex", alignItems: "center", gap: n >= 4 ? 40 : 56, ...e }}>
          {i > 0 && !on ? <div style={{ position: "absolute", left: 0, right: 0, top: 0, height: 2, backgroundColor: V4.line, opacity: 1 - near }} /> : null}
          <div style={{ position: "relative", width: labelW, flexShrink: 0, fontSize: labelFont, lineHeight: `${labelFont + 12}px`, fontWeight: W.medium, color: labelColor, ...TEXT }}>
            {labels[i] ?? ""}
          </div>
          <div
            data-slot={on ? undefined : `bullets.${i}`}
            style={{ position: "relative", flex: 1, fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: W.bold, color: bodyColor, ...TEXT, opacity: revealAt(frame, starts[i]) }}
          >
            {text}
          </div>
        </div>
      );
    });
  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
      <V4Panel style={{ height: CONTENT_H, padding: `${padY}px ${PAD_X}px`, opacity: cardE.opacity }}>
        {rows(false)}
        <V4Band rect={band} accent={accent} radius={V4.radius - V4.panelInset} box={box}>
          {rows(true)}
        </V4Band>
      </V4Panel>
      </V4Body>
    </V4Frame>
  );
};
