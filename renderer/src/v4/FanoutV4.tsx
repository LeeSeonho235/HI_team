import { Easing, interpolate, useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { ENTER_BASE, TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, useCardFill, useCueState, useAppear, type V4Props } from "./common";
import { MOTION, easeOutCubic, iconInScale, progress01, revealAt } from "./motion";
import { V4Icon, type V4IconName } from "./icons";
import { CONTENT_H, V4, W, iconBgOf, resolveV4Accent } from "./tokens";
import { FANOUT_SHORT_CHARS, estimateLines, v4FanoutStep } from "../explainer/textBudget";

const HUB_FONT = [36, 32, 28] as const; // 묶음 이름 알약: 한 줄에 들어가는 가장 큰 크기
// 묶음 이름 알약 바탕: 표지 큰 원(Cover.tsx DECO.discOpacity)과 같은 세기로 accent.end 를 회색 바탕 위에 겹친다.
// 강조색 글자는 teal·orange 에서 이 바탕과 4.5:1 이 안 돼서(4.40·4.11) 글자는 본문색 V4.text (다섯 테마 13:1 이상, check-v4-adapter 21번).
export const HUB_FILL_OPACITY = 0.13;
const ICON_D = 96; // 갈래 카드 원형 아이콘(경고 표시도 같은 크기)
const ICON_GAP = 24;
const FALLBACK_ICONS: V4IconName[] = ["list", "layers", "file", "sliders"];

// v4 벤토 방사형(explain_fanout 전용):
// - variant="left": 왼쪽 42% 강조색 단색 패널(흰 Bold 라벨 + 묶음 이름) + 오른쪽 갈래 카드 세로
// - variant="top" : 위 가운데 묶음 이름 알약 + 분기선 + 아래 갈래 카드 (카드 가운데 원형 아이콘과 글)
export const FanoutV4 = ({ title, chip, fanout, tones, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const hub = fanout?.hub ?? title;
  const branches = fanout?.branches ?? [];
  const variant = fanout?.variant ?? "left";
  const n = branches.length;
  const state = useCueState(n, cues, durationInSeconds);
  const fills = useCardFill(n, cues, durationInSeconds); // 갈래 카드: 강조색이 왼쪽부터 채워지고 빠진다 (채워진 곳만 흰 글자, motion.ts fillAt)
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const fit = v4FanoutStep(branches.map((b) => b.text), variant); // 9자 이상 항목의 글자 크기, 넘치면 한 단계씩 줄인다 (textBudget.ts)

  if (variant === "top") {
    // 높이: 묶음 이름 알약 띠 72 + 분기선 48 + 카드 380 = 500. 카드 = 위아래 여백 32 + 원형 아이콘 96 + 간격 24 + 글 칸 196
    // (글 칸 폭 evenW(n) - 80, 높이 196 은 예전과 같아 글 한도 v4FanoutStep 은 그대로)
    const hubH = 72;
    const treeH = 48;
    const cardH = CONTENT_H - hubH - treeH; // 380
    const cardW = Math.floor((V4.innerW - (n - 1) * V4.gap) / Math.max(n, 1));
    const hubE = itemEnter(frame, 0, "scale");
    const treeP = interpolate(frame, [ENTER_BASE + 4, ENTER_BASE + 22], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.out(Easing.cubic),
    });
    const centerX = V4.innerW / 2;
    const midY = Math.round(treeH / 2);
    const hubFont = HUB_FONT.find((sz) => estimateLines(hub, (V4.innerW - 96) / sz) <= 1) ?? HUB_FONT[HUB_FONT.length - 1];
    // 한 화면의 카드는 글자 크기를 모두 같게: 9자 이상 글이 하나라도 있으면 그 글이 들어가는 크기(v4FanoutStep), 모두 짧으면 52.
    // 아이콘·글 첫 줄 위치도 같게: 가장 줄이 많은 카드 기준으로 묶음(아이콘 + 간격 + 글) 높이를 정해 모든 카드가 같은 위쪽 여백에서 시작한다.
    const anyLong = branches.some((b) => Array.from(b.text).length > FANOUT_SHORT_CHARS);
    const textSize = anyLong ? fit.size : 52;
    const textLH = anyLong ? fit.lineH : 66;
    const maxLines = Math.max(1, ...branches.map((b) => estimateLines(b.text, (cardW - 80) / textSize)));
    const blockTop = Math.max(32, Math.round((cardH - (ICON_D + ICON_GAP + maxLines * textLH)) / 2));

    return (
      <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
        <V4Header chip={chip} title={title} accent={accent} placement={placement} />
        <V4Body placement={placement}>
        <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H }}>
          {/* 위 가운데 묶음 이름 알약 */}
          <div style={{ height: hubH, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <div
              data-slot={fanout?.hub !== undefined ? "hub" : undefined}
              style={{
                position: "relative",
                maxWidth: V4.innerW,
                minHeight: 64,
                boxSizing: "border-box",
                padding: "8px 44px",
                borderRadius: 32,
                color: V4.text,
                fontSize: hubFont,
                lineHeight: "48px",
                fontWeight: W.bold,
                textAlign: "center",
                ...TEXT,
                ...hubE,
              }}
            >
              <div style={{ position: "absolute", inset: 0, borderRadius: 32, backgroundColor: accent.end, opacity: HUB_FILL_OPACITY }} />
              <span style={{ position: "relative" }}>{hub}</span>
            </div>
          </div>

          {/* 묶음 이름 -> 아래 카드 분기선 */}
          <svg width={V4.innerW} height={treeH} viewBox={`0 0 ${V4.innerW} ${treeH}`} style={{ display: "block", opacity: treeP }}>
            <line x1={centerX} y1={0} x2={centerX} y2={midY} stroke={accent.main} strokeWidth={3} strokeOpacity={0.45} />
            {branches.map((_, i) => {
              const cx = i * (cardW + V4.gap) + cardW / 2;
              const h = state.highlight[i] ?? 0;
              const active = h > 0.3;
              const dx = cx - centerX;
              let d: string;
              if (Math.abs(dx) < 2) {
                d = `M ${centerX} ${midY} L ${cx} ${treeH}`;
              } else {
                const dir = dx > 0 ? 1 : -1;
                const r = Math.min(12, Math.abs(dx) / 2, treeH - midY - 2);
                d = `M ${centerX} ${midY} L ${cx - dir * r} ${midY} Q ${cx} ${midY} ${cx} ${midY + r} L ${cx} ${treeH}`;
              }
              return (
                <path
                  key={i}
                  d={d}
                  fill="none"
                  stroke={active ? accent.main : accent.end} // 말한 갈래는 밝은 강조색, 지금 읽는 갈래는 강조색
                  strokeWidth={active ? 3.5 : 2.5}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  pathLength={1}
                  strokeDasharray={1}
                  strokeDashoffset={1 - easeOutCubic(progress01(frame, starts[i], MOTION.lineDraw))} // 갈래선은 그 항목을 말할 때 그려진다 (motion.ts)
                />
              );
            })}
            <circle cx={centerX} cy={midY} r={5} fill={accent.main} />
          </svg>

          {/* 아래 갈래 카드: 가운데 원형 아이콘 + 글 */}
          <div style={{ display: "flex", gap: V4.gap }}>
            {branches.map((br, i) => {
              const h = state.highlight[i] ?? 0;
              const e = itemEnter(frame, i + 1, "up");
              const iconName = br.icon ?? FALLBACK_ICONS[i % FALLBACK_ICONS.length];
              const iconBg = (on: boolean) => (on ? "rgba(255, 255, 255, 0.20)" : iconBgOf(accent));
              const iconT = `scale(${iconInScale(frame, starts[i]).toFixed(4)})`; // 아이콘은 그 갈래가 나타날 때 0.9 -> 1배 (motion.ts)
              const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
              return (
                <V4Card key={i} h={h} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: cardW, height: cardH, ...e }}>
                  {(on) => (
                    <div style={{ height: "100%", padding: `${blockTop}px 40px 32px`, boxSizing: "border-box", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "flex-start", gap: ICON_GAP }}>
                      {warn ? (
                        <WarnMark size={ICON_D} radius={ICON_D / 2} icon={44} />
                      ) : (
                        <div style={{ width: ICON_D, height: ICON_D, borderRadius: ICON_D / 2, flexShrink: 0, backgroundColor: iconBg(on), display: "flex", alignItems: "center", justifyContent: "center", transform: iconT }}>
                          <V4Icon name={iconName} size={44} color={on ? V4.white : accent.main} />
                        </div>
                      )}
                      <div
                        data-slot={on ? undefined : `bullets.${i}`}
                        style={{
                          width: "100%",
                          textAlign: "center",
                          fontSize: textSize,
                          lineHeight: `${textLH}px`,
                          fontWeight: W.bold,
                          color: on ? V4.white : V4.text,
                          ...TEXT,
                        }}
                      >
                        {br.text}
                      </div>
                    </div>
                  )}
                </V4Card>
              );
            })}
          </div>
        </div>
        </V4Body>
      </V4Frame>
    );
  }

  // variant === "left": 풀블리드 42:58 스플릿 스크린
  const leftW = 806;
  const rightX = leftW + 76;
  const rightW = 1920 - rightX - 96;
  const gapY = n >= 4 ? 22 : 30;
  const cardH = Math.min(248, Math.floor((680 - (n - 1) * gapY) / Math.max(n, 1)));
  const totalStackH = n * cardH + (n - 1) * gapY;
  const stackTop = Math.round((890 - totalStackH) / 2);

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      {/* 왼쪽 42% 강조색 단색 패널 + 오른쪽 얇은 강조선 (넓은 면 그라데이션·blur 광원 없음: x264 계단 무늬) */}
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          width: leftW,
          height: 1080,
          backgroundColor: accent.main,
          overflow: "hidden",
        }}
      >
        <div style={{ position: "absolute", right: 0, top: 0, width: V4.edge, height: 1080, backgroundColor: accent.end }} />
        <div
          style={{
            position: "relative",
            height: 890,
            padding: "108px 76px 80px 104px",
            boxSizing: "border-box",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          {/* 칩은 섹션 라벨이 있을 때만 (원문에 없는 기본 글을 넣지 않는다). 없어도 자리(높이 48)는 남겨 제목 위치가 같다 */}
          {/* 라벨은 섹션 라벨이 있을 때만 (원문에 없는 기본 글을 넣지 않는다). 다른 화면 머리글처럼 흰 Bold 글자. 없어도 자리(높이 48)는 남겨 제목 위치가 같다 */}
          <div
            style={{
              height: 48,
              fontSize: V4.headerLabel,
              lineHeight: "48px",
              fontWeight: W.bold,
              letterSpacing: "-0.01em",
              color: V4.white,
              whiteSpace: "nowrap",
              ...enterV3(frame, 2),
            }}
          >
            {chip ?? ""}
          </div>

          <div style={{ ...enterV3(frame, 6) }}>
            <div style={{ fontSize: 34, lineHeight: "48px", fontWeight: W.medium, color: V4.onAccentSub, ...TEXT }}>{title}</div>
            <div
              style={{
                marginTop: 22,
                fontSize: 78,
                lineHeight: "98px",
                fontWeight: W.bold,
                letterSpacing: "-0.03em",
                color: V4.white,
                ...TEXT,
              }}
            >
              {hub}
            </div>
            <div style={{ marginTop: 34, width: 92, height: 6, borderRadius: 3, backgroundColor: accent.end }} />
          </div>

          {/* 아래 칸: 예전 "n가지 핵심 내용"(원문에 없는 글) 자리. 가운데 제목 블록 위치를 지키려고 빈 칸만 남긴다 */}
          <div style={{ height: 34 }} />
        </div>
      </div>

      {/* 오른쪽 58% 갈래 벤토 카드 스택 */}
      <V4Body placement={placement} origin={[rightX, stackTop]}>
      <div style={{ position: "absolute", left: rightX, top: stackTop, width: rightW, display: "flex", flexDirection: "column", gap: gapY }}>
        {branches.map((br, i) => {
          const h = state.highlight[i] ?? 0;
          const e = itemEnter(frame, i + 1, "left");
          const iconName = br.icon ?? FALLBACK_ICONS[i % FALLBACK_ICONS.length];
          const iconBg = (on: boolean) => (on ? "rgba(255, 255, 255, 0.20)" : iconBgOf(accent));
          const iconT = `scale(${iconInScale(frame, starts[i]).toFixed(4)})`; // 아이콘은 그 갈래가 나타날 때 0.9 -> 1배 (motion.ts)
          const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
          return (
            <V4Card key={i} h={h} accent={accent} fill={fills[i]} reveal={revealAt(frame, starts[i])} style={{ width: rightW, height: cardH, ...e }}>
              {(on) => (
                <div style={{ height: "100%", padding: "0 48px", display: "flex", alignItems: "center", gap: 32 }}>
                  {warn ? (
                    <WarnMark size={68} radius={20} icon={30} />
                  ) : (
                    <div style={{ width: 68, height: 68, borderRadius: 20, backgroundColor: iconBg(on), display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, transform: iconT }}>
                      <V4Icon name={iconName} size={30} color={on ? V4.white : accent.main} />
                    </div>
                  )}
                  <div data-slot={on ? undefined : `bullets.${i}`} style={{ flex: 1, fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: W.bold, color: on ? V4.white : V4.text, ...TEXT }}>
                    {br.text}
                  </div>
                  <div style={{ fontSize: 44, fontWeight: W.regular, letterSpacing: "-0.02em", color: on ? V4.onAccentSub : accent.main, flexShrink: 0 }}>{nn(i)}</div>
                </div>
              )}
            </V4Card>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
