import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { enterV3 } from "../explainer/v3";
import { ENTER_BASE, TEXT, V4Card, V4Frame, V4Body, V4Header, WarnMark, isWarnAt, itemEnter, nn, textOn, useCueState, useAppear, type V4Props } from "./common";
import { MOTION, easeOutCubic, progress01, revealAt } from "./motion";
import { V4Icon, type V4IconName } from "./icons";
import { CONTENT_H, V4, W, cardGradient, resolveV4Accent } from "./tokens";
import { FANOUT_SHORT_CHARS, v4FanoutStep } from "../explainer/textBudget";

const FALLBACK_ICONS: V4IconName[] = ["list", "layers", "file", "sliders"];

// v4 벤토 방사형(explain_fanout 전용):
// - variant="left": 풀블리드 42:58 스플릿 스크린 (왼쪽 진한 다크-테마 그라데이션 + 오른쪽 밝은 갈래 카드) -> 첫 장면 구도 혁신
// - variant="top" : 상단 허브 배너 + 트리 분기선 + 하단 대형 워터마크 숫자 카드 -> 구조적 연결감·밀도 보강
export const FanoutV4 = ({ title, chip, fanout, tones, cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const hub = fanout?.hub ?? title;
  const branches = fanout?.branches ?? [];
  const variant = fanout?.variant ?? "left";
  const n = branches.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds); // 항목 글이 나타나는 프레임 (말하는 시각, motion.ts)
  const fit = v4FanoutStep(branches.map((b) => b.text), variant); // 9자 이상 항목의 글자 크기, 넘치면 한 단계씩 줄인다 (textBudget.ts)

  if (variant === "top") {
    const hubH = 112;
    const treeH = 54;
    const cardH = CONTENT_H - hubH - treeH; // 334
    const cardW = Math.floor((V4.innerW - (n - 1) * V4.gap) / Math.max(n, 1));
    const hubE = itemEnter(frame, 0, "scale");
    const treeP = interpolate(frame, [ENTER_BASE + 4, ENTER_BASE + 22], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.out(Easing.cubic),
    });
    const centerX = V4.innerW / 2;
    const midY = Math.round(treeH / 2);

    return (
      <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
        <V4Header chip={chip} title={title} accent={accent}  placement={placement} />
        <V4Body placement={placement}>
        <div style={{ position: "absolute", left: V4.padX, top: V4.contentTop, width: V4.innerW, height: CONTENT_H }}>
          {/* 상단 중심 허브 배너 */}
          <div
            style={{
              height: hubH,
              borderRadius: V4.radius,
              backgroundColor: V4.white,
              border: `2px solid rgba(${accent.shadowRgb}, 0.16)`,
              boxShadow: "0 4px 18px rgba(15, 23, 42, 0.04)",
              padding: "0 44px",
              boxSizing: "border-box",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              ...hubE,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
              <div
                style={{
                  width: 56,
                  height: 56,
                  borderRadius: 18,
                  backgroundImage: cardGradient(accent),
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <V4Icon name="layers" size={28} color={V4.white} />
              </div>
              <div data-slot={fanout?.hub !== undefined ? "hub" : undefined} style={{ fontSize: 42, lineHeight: "54px", fontWeight: W.bold, color: V4.text, ...TEXT }}>{hub}</div>
            </div>
          </div>

          {/* 상단 허브 -> 하단 카드 수직 트리 분기선 */}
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
                  stroke={active ? accent.main : V4.track}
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

          {/* 하단 가로 갈래 카드 (대형 워터마크 숫자 포함) */}
          <div style={{ display: "flex", gap: V4.gap }}>
            {branches.map((br, i) => {
              const h = state.highlight[i] ?? 0;
              const e = itemEnter(frame, i + 1, "up");
              const iconName = br.icon ?? FALLBACK_ICONS[i % FALLBACK_ICONS.length];
              const iconBg = interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"]);
              const iconColor = textOn(h, accent.main);
              const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
              const shortText = Array.from(br.text).length <= FANOUT_SHORT_CHARS;
              return (
                <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: cardW, height: cardH, ...e }}>
                  {/* 은은한 배경 워터마크 숫자 */}
                  <div
                    style={{
                      position: "absolute",
                      right: 28,
                      bottom: -14,
                      fontSize: 164,
                      lineHeight: "164px",
                      fontWeight: W.light,
                      letterSpacing: "-0.05em",
                      color: h > 0.5 ? "rgba(255, 255, 255, 0.14)" : `rgba(${accent.shadowRgb}, 0.07)`,
                      pointerEvents: "none",
                      userSelect: "none",
                    }}
                  >
                    {nn(i)}
                  </div>
                  <div style={{ position: "relative", height: "100%", padding: "36px 40px 42px", boxSizing: "border-box", display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                    {warn ? (
                      <WarnMark size={60} radius={18} icon={28} />
                    ) : (
                      <div style={{ width: 60, height: 60, borderRadius: 18, backgroundColor: iconBg, display: "flex", alignItems: "center", justifyContent: "center" }}>
                        <V4Icon name={iconName} size={28} color={iconColor} />
                      </div>
                    )}
                    <div
                      data-slot={`bullets.${i}`}
                      style={{
                        fontSize: shortText ? 52 : fit.size,
                        lineHeight: shortText ? "66px" : `${fit.lineH}px`,
                        fontWeight: W.bold,
                        color: textOn(h),
                        ...TEXT,
                      }}
                    >
                      {br.text}
                    </div>
                  </div>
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
          {chip ? (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                alignSelf: "flex-start",
                gap: 10,
                height: 48,
                padding: "0 22px",
                borderRadius: 24,
                backgroundColor: "rgba(255, 255, 255, 0.12)",
                border: "1.5px solid rgba(255, 255, 255, 0.24)",
                color: V4.white,
                fontSize: V4.labelText,
                fontWeight: W.medium,
                ...enterV3(frame, 2),
              }}
            >
              <V4Icon name="sparkles" size={20} color={accent.end} />
              {chip}
            </div>
          ) : (
            <div style={{ height: 48 }} />
          )}

          <div style={{ ...enterV3(frame, 6) }}>
            <div style={{ fontSize: 34, lineHeight: "48px", fontWeight: W.medium, color: "rgba(255, 255, 255, 0.72)", ...TEXT }}>{title}</div>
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
          const iconBg = interpolateColors(h, [0, 1], [accent.tint, "rgba(255, 255, 255, 0.20)"]);
          const iconColor = textOn(h, accent.main);
              const warn = isWarnAt(tones, i); // 서버 tones: warn 이면 아이콘 칸이 경고 표시
          return (
            <V4Card key={i} h={h} accent={accent} reveal={revealAt(frame, starts[i])} style={{ width: rightW, height: cardH, ...e }}>
              <div style={{ height: "100%", padding: "0 48px", display: "flex", alignItems: "center", gap: 32 }}>
                {warn ? (
                  <WarnMark size={68} radius={20} icon={30} />
                ) : (
                  <div style={{ width: 68, height: 68, borderRadius: 20, backgroundColor: iconBg, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
                    <V4Icon name={iconName} size={30} color={iconColor} />
                  </div>
                )}
                <div data-slot={`bullets.${i}`} style={{ flex: 1, fontSize: fit.size, lineHeight: `${fit.lineH}px`, fontWeight: W.bold, color: textOn(h), ...TEXT }}>
                  {br.text}
                </div>
                <div style={{ fontSize: 44, fontWeight: W.light, letterSpacing: "-0.02em", color: textOn(h, V4.muted, "rgba(255, 255, 255, 0.85)"), flexShrink: 0 }}>
                  {nn(i)}
                </div>
              </div>
            </V4Card>
          );
        })}
      </div>
      </V4Body>
    </V4Frame>
  );
};
