import { Easing, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { CountNumber } from "../explainer/v3";
import { validCues } from "../layouts/TitleBullets";
import { TEXT, V4Body, V4Frame, V4Header, itemEnter, useAppear, useCueState, type V4Props } from "./common";
import { DONUT_COUNT_FRAMES, donutCenter, progress01, revealAt } from "./motion";
import { CONTENT_H, V4, W, resolveV4Accent, resolveV4Donut } from "./tokens";

// 도넛(원형) 그래프 (합계 100% 비율용, 순수 SVG — 외부 라이브러리 없음):
// 카드 높이에 거의 꽉 차는 큰 도넛(456px) + 큼직한 범례 숫자(88px) + 프로젝터 가독성(비활성 48% 이상).
// 숫자는 가운데 한 곳에서만 센다: 지금 강조된 조각의 값을 그 조각에 맞춰 0부터 (motion.ts donutCenter). 오른쪽 목록 숫자는 처음부터 최종값.
const SIZE = 452;
const CX = SIZE / 2;
const CY = SIZE / 2;
const R = 166;
const STROKE = 56;
const CIRC = 2 * Math.PI * R;

// 색 (tokens.ts V4_DONUT): 테마 기본 색 계열 안에서 밝기만 다르게. 조각(고리·범례 점)은 slices, 글자(가운데 숫자·강조된 값)는 texts
// (흰 바탕·강조 행 바탕 모두 명암비 4.5:1 이상). 예전 셋째·넷째(회색 V4.sub·V4.track)는 흐려 보이고 가운데 숫자도 회색이 됐다.

const formatNum = (v: number): string => (Number.isInteger(v) ? String(v) : v.toFixed(1).replace(/\.0$/, ""));

export const DonutChart = ({ title, chip, donuts = [], cues, durationInSeconds, v4Theme, audioSrc, placement }: V4Props) => {
  const frame = useCurrentFrame();
  const accent = resolveV4Accent(v4Theme);
  const n = donuts.length;
  const state = useCueState(n, cues, durationInSeconds);
  const starts = useAppear(n, cues, durationInSeconds);
  const cardE = itemEnter(frame, 0, "up");
  const colors = resolveV4Donut(v4Theme);

  const total = donuts.reduce((acc, d) => acc + (Number.isFinite(d.value) && d.value > 0 ? d.value : 0), 0);
  const safeTotal = total > 0 ? total : 100;

  const segments = donuts.reduce<{ frac: number; offsetFrac: number; color: string; text: string }[]>((acc, d, i) => {
    const prev = i > 0 ? acc[i - 1].offsetFrac + acc[i - 1].frac : 0;
    const val = Number.isFinite(d.value) && d.value > 0 ? d.value : 0;
    acc.push({ frac: val / safeTotal, offsetFrac: prev, color: colors.slices[i % 4], text: colors.texts[i % 4] });
    return acc;
  }, []);

  // 가운데: 첫 큐 전에는 합계, 큐가 시작되면 그 항목의 값을 0부터 (조각 그리기와 같은 16프레임·같은 곡선)
  const center = donutCenter(frame, validCues(cues, n, durationInSeconds), starts);
  const activeIdx = center.idx;
  const centerValue = activeIdx >= 0 ? donuts[activeIdx].value : Math.round(safeTotal);
  const centerUnit = activeIdx >= 0 ? donuts[activeIdx].unit : donuts[0]?.unit ?? "%";
  const centerColor = activeIdx >= 0 ? segments[activeIdx].text : V4.text;
  const centerCountP = activeIdx >= 0 ? progress01(frame, center.from, DONUT_COUNT_FRAMES) : 1;

  return (
    <V4Frame audioSrc={audioSrc} style={{ backgroundColor: V4.bg }}>
      <V4Header chip={chip} title={title} accent={accent} placement={placement} />
      <V4Body placement={placement}>
        <div
          style={{
            position: "absolute",
            left: V4.padX,
            top: V4.contentTop,
            width: V4.innerW,
            height: CONTENT_H,
            boxSizing: "border-box",
            padding: "20px 52px",
            borderRadius: V4.radius,
            backgroundColor: V4.white,
            boxShadow: "0 2px 10px rgba(15, 23, 42, 0.03)",
            display: "flex",
            alignItems: "center",
            gap: 64,
            ...cardE,
          }}
        >
          {/* 왼쪽: 카드 높이에 꽉 차는 대형 순수 SVG 도넛 그래프 */}
          <div style={{ position: "relative", width: SIZE, height: SIZE, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} style={{ overflow: "visible" }}>
              <circle cx={CX} cy={CY} r={R} fill="none" stroke={V4.barTrack} strokeWidth={STROKE} />
              {segments.map((seg, i) => {
                const start = starts[i];
                const drawP = interpolate(frame, [start, start + DONUT_COUNT_FRAMES], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                  easing: Easing.out(Easing.cubic),
                });
                const h = state.highlight[i] ?? 0;
                const dim = state.dim[i] ?? 0;
                const rawLen = seg.frac * CIRC;
                const gap = rawLen > 14 ? 5 : 0;
                const visLen = Math.max(0, (rawLen - gap) * drawP);
                const rot = -90 + seg.offsetFrac * 360;
                // 비활성 조각도 55% 이상 불투명도 유지 (프로젝터 가독성)
                const op = activeIdx >= 0 ? 1 - 0.42 * dim : 1;
                return (
                  <circle
                    key={i}
                    cx={CX}
                    cy={CY}
                    r={R}
                    fill="none"
                    stroke={seg.color}
                    strokeWidth={STROKE + 8 * h}
                    strokeDasharray={`${visLen.toFixed(2)} ${CIRC.toFixed(2)}`}
                    transform={`rotate(${rot.toFixed(2)} ${CX} ${CY})`}
                    opacity={Number(op.toFixed(3))}
                  />
                );
              })}
            </svg>
            <div style={{ position: "absolute", display: "flex", alignItems: "baseline", justifyContent: "center", whiteSpace: "nowrap" }}>
              <CountNumber
                num={formatNum(centerValue)}
                p={centerCountP}
                style={{ fontSize: 96, lineHeight: "96px", fontWeight: W.light, letterSpacing: "-0.04em", color: centerColor }}
              />
              <span style={{ marginLeft: 4, fontSize: 44, fontWeight: W.medium, color: centerColor }}>{centerUnit}</span>
            </div>
          </div>

          {/* 오른쪽: 글자·숫자를 크게 키우고 간격을 넓힌 항목 목록 */}
          <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", justifyContent: "center", gap: n >= 4 ? 14 : 26 }}>
            {donuts.map((item, i) => {
              const h = state.highlight[i] ?? 0;
              const dim = state.dim[i] ?? 0;
              const start = starts[i];
              const rev = revealAt(frame, start);
              const segColor = segments[i].color;
              const labelColor = interpolateColors(dim, [0, 1], [V4.text, V4.sub]);
              const valColor = interpolateColors(h, [0, 1], [interpolateColors(dim, [0, 1], [V4.text, V4.sub]), segments[i].text]);
              // 아직 켜지지 않은 항목도 50% 이상 불투명도 유지 (프로젝터 가독성)
              const rowOp = 0.5 + 0.5 * rev;
              return (
                <div
                  key={i}
                  style={{
                    position: "relative",
                    borderRadius: 22,
                    padding: n >= 4 ? "14px 26px" : "18px 30px",
                    display: "flex",
                    alignItems: "center",
                    gap: 24,
                    opacity: Number(rowOp.toFixed(3)),
                  }}
                >
                  {h > 0.01 ? (
                    <div
                      style={{
                        position: "absolute",
                        inset: 0,
                        borderRadius: 22,
                        backgroundColor: accent.tint,
                        opacity: Number((h * 0.92).toFixed(3)),
                      }}
                    />
                  ) : null}
                  <div
                    style={{
                      position: "relative",
                      width: 26,
                      height: 26,
                      borderRadius: 13,
                      backgroundColor: segColor,
                      flexShrink: 0,
                    }}
                  />
                  <div style={{ position: "relative", flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: n >= 4 ? 38 : 46, lineHeight: n >= 4 ? "48px" : "58px", fontWeight: h > 0.5 ? W.bold : W.medium, color: labelColor, ...TEXT }}>
                      {item.label}
                    </div>
                    {item.note ? (
                      <div style={{ marginTop: 2, fontSize: 28, lineHeight: "36px", fontWeight: W.medium, color: V4.muted, ...TEXT }}>{item.note}</div>
                    ) : null}
                  </div>
                  <div style={{ position: "relative", flexShrink: 0, textAlign: "right", whiteSpace: "nowrap" }}>
                    {/* 처음부터 최종값 (세는 곳은 가운데 한 곳) */}
                    <span style={{ fontSize: n >= 4 ? 70 : 88, lineHeight: n >= 4 ? "70px" : "88px", fontWeight: h > 0.5 ? W.medium : W.light, letterSpacing: "-0.03em", color: valColor }}>
                      {formatNum(item.value)}
                    </span>
                    <span style={{ marginLeft: 6, fontSize: n >= 4 ? 36 : 44, fontWeight: W.medium, color: valColor }}>{item.unit}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </V4Body>
    </V4Frame>
  );
};
