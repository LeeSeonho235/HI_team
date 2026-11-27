import { AbsoluteFill } from "remotion";
import { EX } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";

// 배치 버전 3 (props.layoutVersion === 3, 문서 흐름 새 작업만): 버전 2 의 배치(BodyV2, 체크 표 폭 1600) 위에 영상미만 더한다.
// 글 폭(TEXT_W)·글자 크기 단계·한도(textBudget.ts, 서버 text_budget.py)는 그대로다. 버전 1·2 는 이 파일의 어떤 값도 쓰지 않아 프레임까지 예전과 같다.
// 모든 값은 프레임 번호와 props 로만 정한다 (무작위·시간 의존 없음).
export const isLayoutV3 = (v: unknown): boolean => v === 3;

export const V3 = {
  bg: "#F5F7FA", // 회백색 배경. 본문 #1A1A1A 대비 16.2, 보조 글 #5B6270 5.7, 경고 #C81E1E 5.35
  glowAlpha: 0.06, // 왼쪽 위 포인트 색 방사형 빛 (0 이면 단색)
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
