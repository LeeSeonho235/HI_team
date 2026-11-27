import type { CSSProperties, ReactNode } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import { useSlideIn } from "./SlideTransition";
import { BodyV2, EX_CONTENT_BOTTOM, MarkedText } from "./common";
import { numberLead } from "./textBudget";
import { EX } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";

// 배치 버전 3 (props.layoutVersion === 3, 문서 흐름 새 작업만): 버전 2 의 배치(BodyV2, 체크 표 폭 1600) 위에 영상미만 더한다.
// 글 폭(TEXT_W)·글자 크기 단계·한도(textBudget.ts, 서버 text_budget.py)는 그대로다. 버전 1·2 는 이 파일의 어떤 값도 쓰지 않아 프레임까지 예전과 같다.
// 모든 값은 프레임 번호와 props 로만 정한다 (무작위·시간 의존 없음).
export const isLayoutV3 = (v: unknown): boolean => v === 3;

export const V3 = {
  bg: "#F5F7FA", // 회백색 배경. 본문 #1A1A1A 대비 16.2, 보조 글 #5B6270 5.7, 경고 #C81E1E 5.35
  // 왼쪽 위 포인트 색 방사형 빛 (0 이면 단색). 6% 는 최종 mp4(x264)에서 계단 무늬·블록이 보여 0(단색)으로 둔다 (2026-11-27 확인)
  glowAlpha: 0,
};

// #RRGGBB -> rgba(r,g,b,a). 형식이 다르면 투명.
export const rgba = (hex: string, a: number) => {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  return m ? `rgba(${parseInt(m[1], 16)}, ${parseInt(m[2], 16)}, ${parseInt(m[3], 16)}, ${a})` : "transparent";
};

// 템플릿 맨 바깥 바탕: 버전 3 은 투명 (배경은 장면 전환 바깥 층 V3Background 가 움직이지 않게 그린다). 버전 1·2 는 예전 흰색 그대로.
export const exRootBg = (layoutVersion: unknown) => (isLayoutV3(layoutVersion) ? "transparent" : EX.bg);

// 버전 3 배경: 단색 + 왼쪽 위 포인트 색 빛. 장면 전환(SlideTransition) 바깥 층이라 밀려 들어오고 나갈 때 움직이지 않는다.
export const V3Background = () => {
  const theme = useTheme();
  return (
    <AbsoluteFill style={{ backgroundColor: V3.bg }}>
      {V3.glowAlpha > 0 ? (
        <AbsoluteFill style={{ backgroundImage: `radial-gradient(ellipse 1400px 900px at 0px 0px, ${rgba(theme.primary, V3.glowAlpha)}, ${rgba(theme.primary, 0)})` }} />
      ) : null}
    </AbsoluteFill>
  );
};

// 색 섞기와 대비비 (WCAG). 형광펜 글자색을 팔레트마다 대비 4.5 이상으로 고르는 데만 쓴다.
const hexRgb = (hex: string): [number, number, number] | null => {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
};
// 색 hex 를 흰색 위에 a 만큼 얹은 불투명 색
export const mixWhite = (hex: string, a: number) => {
  const c = hexRgb(hex);
  if (!c) return "#FFFFFF";
  return "#" + c.map((v) => Math.round(255 + (v - 255) * a).toString(16).padStart(2, "0")).join("").toUpperCase();
};
const lum = (hex: string) => {
  const c = hexRgb(hex) ?? [255, 255, 255];
  const lin = (v: number) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
};
export const contrast = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

// 형광펜 (후보 4): 핵심어 뒤에 칠해지는 띠. 포인트 색 16%(경고 빨강은 12%)를 흰 카드 위에 얹은 색.
// 글자색은 그 색(포인트·경고)이 띠 위에서 대비 4.5 이상이면 그대로, 아니면 본문색 (teal·orange 는 본문색이 된다).
export const HIGHLIGHT = { alpha: 0.16, warnAlpha: 0.12, padEm: 0.08, topEm: 0.3, heightEm: 0.78, radiusEm: 0.12 };
export const highlightColors = (color: string) => {
  const fill = mixWhite(color, color === EX.warn ? HIGHLIGHT.warnAlpha : HIGHLIGHT.alpha);
  return { fill, text: contrast(color, fill) >= 4.5 ? color : EX.text };
};

// 숫자 카운트업 (후보 3): 문장(칸 글)이 숫자로 시작하면("12장면", "30MB", "1,000원") 숫자를 굵게·포인트 색으로, 나타날 때 0 -> 목표값으로 올린다.
// 판별은 textBudget.ts 의 numberLead 를 그대로 쓴다. 크기 배율은 없다 (글 칸 표의 기존 NUMBER_SCALE 만 예외): 줄 수 추정은 숫자를 1em 으로 세고
// 실제 굵은 숫자 폭은 그보다 좁아 줄 수가 늘지 않는다. 세는 동안에는 최종 숫자가 투명하게 자리를 잡고 그 위에 세는 숫자를 겹쳐 그려
// 줄바꿈이 흔들리지 않고, 다 센 프레임부터는 고정 표시와 같다.
// 세지 않고 굵게·색만: 버전 번호("1.2.3"), 연도(1900~2099 네 자리), 0 으로 시작("02", "0.5"), 1 이하.
export const COUNT = { frames: 18 };
const PLAIN = /^\d+(?:\.\d+)?$/;
const GROUPED = /^\d{1,3}(?:,\d{3})+$/;
export type Count = { target: number; decimals: number; grouped: boolean } | null;
export const countOf = (num: string): Count => {
  if (!PLAIN.test(num) && !GROUPED.test(num)) return null;
  if (num.startsWith("0")) return null;
  const target = Number(num.replace(/,/g, ""));
  if (!Number.isFinite(target) || target <= 1) return null;
  if (/^\d{4}$/.test(num) && target >= 1900 && target <= 2099) return null;
  const dot = num.indexOf(".");
  return { target, decimals: dot < 0 ? 0 : num.length - dot - 1, grouped: GROUPED.test(num) };
};
export const formatCount = (c: NonNullable<Count>, v: number) => {
  const s = v.toFixed(c.decimals);
  if (!c.grouped) return s;
  const [i, d] = s.split(".");
  return i.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (d ? "." + d : "");
};
const easeOutCubic = (t: number) => 1 - (1 - t) ** 3;
// p: 0~1 진행도 (나타난 프레임부터 COUNT.frames). 1 이면 원문 그대로.
export const countText = (num: string, p: number) => {
  const c = countOf(num);
  if (!c || p >= 1) return num;
  return formatCount(c, c.target * easeOutCubic(Math.max(0, p)));
};

// 강조 숫자 하나: 세는 동안에는 원문 숫자(투명)가 폭을 잡고 세는 숫자를 그 위에 오른쪽 정렬로 겹친다.
export const CountNumber = ({ num, p, style }: { num: string; p: number; style: CSSProperties }) => {
  const shown = countText(num, p);
  if (shown === num) return <span style={style}>{num}</span>;
  return (
    <span style={{ ...style, position: "relative" }}>
      <span style={{ visibility: "hidden" }}>{num}</span>
      {/* 오른쪽 정렬: 세는 숫자가 최종 숫자보다 짧아도 단위 글자("장면")에 붙어 있게 ("8장면" 앞에 빈칸) */}
      <span style={{ position: "absolute", left: 0, top: 0, right: 0, overflow: "hidden", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums", textAlign: "right" }}>{shown}</span>
    </span>
  );
};

// 버전 3 본문 글: 앞 숫자 강조·카운트업 + 핵심어 형광펜. 숫자가 없으면 MarkedText(형광펜) 그대로.
// 핵심어가 숫자와 겹치면 숫자 색·굵기는 형광펜 띠 안에서 그대로 쓰고, 핵심어가 숫자 중간에서 시작·끝나면 세지 않는다.
export const V3Text = ({ text, mark, markP, color, highlight, numberColor, countP }: {
  text: string; mark: string | null; markP: number; color: string; highlight?: { fill: string; text: string }; numberColor: string; countP: number;
}) => {
  const lead = numberLead(text);
  if (!lead) return <MarkedText text={text} mark={mark} p={markP} color={color} highlight={highlight} />;
  const n = lead.num.length;
  const numStyle: CSSProperties = { color: numberColor, fontWeight: 700 };
  const at = mark ? text.indexOf(mark) : -1;
  const m = mark && at >= 0 ? { at, end: at + mark.length } : null;
  const splitsNumber = m !== null && ((m.at > 0 && m.at < n) || (m.end > 0 && m.end < n));
  const p = splitsNumber ? 1 : countP;
  // [from, to) 구간을 숫자 부분과 나머지로 나눠 그린다
  const piece = (from: number, to: number, key: string) => {
    const a = Math.min(to, n);
    return (
      <span key={key}>
        {from < a ? (from === 0 && a === n ? <CountNumber num={lead.num} p={p} style={numStyle} /> : <span style={numStyle}>{text.slice(from, a)}</span>) : null}
        {text.slice(Math.max(from, n), to)}
      </span>
    );
  };
  if (!m || !highlight) return <>{piece(0, text.length, "all")}</>;
  const H = HIGHLIGHT;
  return (
    <>
      {m.at > 0 ? piece(0, m.at, "pre") : null}
      <span style={{ position: "relative", whiteSpace: "nowrap", color: highlight.text, isolation: "isolate" }}>
        <span
          style={{
            position: "absolute",
            zIndex: -1,
            left: `${-H.padEm}em`,
            top: `${H.topEm}em`,
            height: `${H.heightEm}em`,
            width: `calc(${(markP * 100).toFixed(3)}% + ${(markP * 2 * H.padEm).toFixed(4)}em)`,
            borderRadius: `${H.radiusEm}em`,
            backgroundColor: highlight.fill,
          }}
        />
        {piece(m.at, m.end, "mark")}
      </span>
      {m.end < text.length ? piece(m.end, text.length, "post") : null}
    </>
  );
};

// 카드 (후보 2). 안쪽 여백은 글 상자 바깥에 잡아 글 폭(TEXT_W)은 줄지 않는다. 카드 아래 끝 <= 898(EX_CONTENT_BOTTOM),
// 그림자 꼬리 <= 16px 이라 자막 띠 최대 위치(윗변 914)와 겹치지 않는다.
// mode "A": 경계선 1px + 부드러운 그림자, "B": 그림자 없이 경계선 1.5px (렌더 시간·압축 후 그림자 안 보임이면 B 로).
export const CARD = {
  mode: "A" as "A" | "B",
  bg: "#FFFFFF",
  radius: 20,
  divider: "#E4E8EF", // 목록 카드 안 문장 사이 구분선 (1px)
  A: { border: "#E3E7EE", borderW: 1, shadow: "0 1px 2px rgba(16, 24, 40, 0.06), 0 4px 12px rgba(16, 24, 40, 0.06)" },
  B: { border: "#D5DBE4", borderW: 1.5, shadow: "none" },
  boxBorderW: 2, // 이미 테두리가 있는 상자(callout·flow·contrast·hub): 4 -> 2, 줄어든 2px 는 안쪽 여백에 더해 글 영역이 같다
  rowTint: 0.06, // 목록 카드에서 지금 말하는 문장 행 바탕: 포인트 색 6%
  rowBarW: 6, // 그 행의 왼쪽 띠
};
export const cardSpec = () => (CARD.mode === "A" ? CARD.A : CARD.B);
export const cardStyle = (): CSSProperties => {
  const s = cardSpec();
  return { boxSizing: "border-box", backgroundColor: CARD.bg, border: `${s.borderW}px solid ${s.border}`, borderRadius: CARD.radius, boxShadow: s.shadow };
};
// 이미 있는 상자의 테두리 색을 살리고 굵기만 2px 로, 그림자는 카드와 같게
export const boxCardStyle = (borderColor: string, bg: string = CARD.bg): CSSProperties => ({
  backgroundColor: bg,
  border: `${CARD.boxBorderW}px solid ${borderColor}`,
  boxShadow: cardSpec().shadow,
});

// 목록 카드 (explain_lines·explain_checklist): 목록 전체를 카드 하나에 넣고, 좌우 안쪽 여백 LIST.padX, 오른쪽 끝 x 1760 (폭 1600).
// 위아래 안쪽 여백과 문장 간격은 남는 높이로 정한다: 최소(간격 = 지금 값, 여백 = 들어가는 만큼 최대 16)에서 시작해
// 남는 높이의 절반을 여백(상한 40)·간격(상한 56)의 남은 폭에 비례해 나눈다. 최악 입력(lines 6줄·4문장)은 최소값으로 898 안.
// 줄 수는 textBudget 추정(실제 이상)이라 실제 카드는 계산보다 크지 않다.
export const LIST = { padX: 40, padMax: 40, gapMax: 56, padCap: 16, share: 0.5, width: 1600 };
export const listCardGeometry = (lineCounts: number[], lineH: number, gapMin: number, area: number) => {
  const n = lineCounts.length;
  const bw = cardSpec().borderW;
  const inner = area - 2 * bw;
  const hMin = lineCounts.reduce((a, b) => a + b, 0) * lineH + Math.max(0, n - 1) * gapMin;
  const padMin = Math.max(0, Math.min(LIST.padCap, Math.floor((inner - hMin) / 2)));
  const left = inner - hMin - 2 * padMin;
  const room = 2 * (LIST.padMax - padMin) + Math.max(0, n - 1) * (LIST.gapMax - gapMin);
  const f = room > 0 && left > 0 ? Math.min(1, (left * LIST.share) / room) : 0;
  return { pad: Math.floor(padMin + f * (LIST.padMax - padMin)), gap: Math.floor(gapMin + f * (LIST.gapMax - gapMin)) };
};

// 목록 카드 안 한 행의 뒤 층: 지금 말하는 행 바탕(포인트 색 6%)과 왼쪽 띠(불투명도 h), 앞 행과의 구분선. 행 레이아웃 크기는 그대로(absolute).
// 행 상자 기준: 위아래로 간격의 절반(첫·마지막 행은 카드 안쪽 여백)까지, 좌우로 카드 안쪽 여백까지 덮는다 (카드 overflow hidden 이 모서리를 자름).
export const ListRowBack = ({ i, n, pad, gap, h, color }: { i: number; n: number; pad: number; gap: number; h: number; color: string }) => {
  const top = i === 0 ? pad : gap / 2;
  const bottom = i === n - 1 ? pad : gap / 2;
  const fullW = LIST.width - 2 * cardSpec().borderW;
  return (
    <>
      {h > 0 ? (
        <div style={{ position: "absolute", zIndex: -1, left: -LIST.padX, top: -top, width: fullW, bottom: -bottom, backgroundColor: mixWhite(color, CARD.rowTint), opacity: h }}>
          <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: CARD.rowBarW, backgroundColor: color }} />
        </div>
      ) : null}
      {i > 0 ? <div style={{ position: "absolute", left: 0, top: -gap / 2 - 0.5, width: fullW - 2 * LIST.padX, height: 1, backgroundColor: CARD.divider }} /> : null}
    </>
  );
};

// 목록 카드 본문 (BodyV2 의 세로 배치 안). 카드는 처음 6프레임부터 불투명도만 올라온다 (안쪽 행은 각자 나타남).
// 들어오기(slideIn)가 켜져 있으면 제목처럼 처음부터 보인다.
export const ListCard = ({ pad, gap, children }: { pad: number; gap: number; children: ReactNode }) => {
  const frame = useCurrentFrame();
  const opacity = useSlideIn() ? 1 : interpolate(frame, [0, 15], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <BodyV2 style={{ ...cardStyle(), width: LIST.width, padding: `${pad}px ${LIST.padX}px`, overflow: "hidden", opacity }}>
      <div style={{ display: "flex", flexDirection: "column", gap }}>{children}</div>
    </BodyV2>
  );
};

// 등장 모션 (후보 6): fadeUp(15프레임, 24px, 직선) 대신 20프레임, 16px, 끝이 부드럽게 멈추는 곡선. 불투명도는 앞 14프레임에 다 올라온다.
// fadeUp(layouts/TitleBullets.tsx)은 PPT 흐름 템플릿도 써서 바꾸지 않는다. 시작 프레임(말하는 시각)은 같다.
export const ENTER = { frames: 20, opacityFrames: 14, distance: 16 };
const enterEase = Easing.bezier(0.22, 1, 0.36, 1);
export const enterV3 = (frame: number, start: number) => ({
  opacity: interpolate(frame, [start, start + ENTER.opacityFrames], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
  transform: `translateY(${interpolate(frame, [start, start + ENTER.frames], [ENTER.distance, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: enterEase })}px)`,
});
// 지금 말하는 항목 카드는 살짝 떠오른다 (h: 0~1 강조도). 위로 LIFT px 와 그림자 한 겹 (꼬리 <= 6 + 14 = 20 이지만 6px 올라가 아래 끝은 그대로 이하)
export const LIFT = 6;
export const liftShadow = (h: number) => (h > 0 ? `, 0 6px 14px rgba(16, 24, 40, ${(0.1 * h).toFixed(4)})` : "");

// 섹션 라벨 (후보 5): "02 · 사용 제한" -> 번호는 포인트 색, 나머지는 보조 글 색 (#5B6270, 배경 위 대비 5.4). 26px 굵게, 한 줄(넘치면 잘림).
// 제목 막대 자리 32px = 줄 높이 26 + 간격 6. 서버는 문서 흐름 본문 장면에만 label 을 넣는다 (pipeline/outline_to_scenes.py section_label).
export const LABEL = { size: 26, lineH: 26, gap: 6, numGap: 10 };
export const SectionLabel = ({ label, point }: { label: string; point: string }) => {
  const m = /^(\d+)\s*·\s*(.+)$/.exec(label);
  return (
    <div style={{ display: "flex", gap: LABEL.numGap, width: 1600, height: LABEL.lineH, marginBottom: LABEL.gap, fontSize: LABEL.size, lineHeight: `${LABEL.lineH}px`, fontWeight: 700, whiteSpace: "nowrap", overflow: "hidden" }}>
      {m ? (
        <>
          <span style={{ color: point }}>{m[1]}</span>
          <span style={{ color: EX.subText }}>{`· ${m[2]}`}</span>
        </>
      ) : (
        <span style={{ color: point }}>{label}</span>
      )}
    </div>
  );
};
