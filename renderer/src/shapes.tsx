import { useTheme } from "./theme/ThemeContext";

// 카드형 템플릿(steps, cards) 공용 도형. 외부 에셋 없이 SVG·CSS 로만 그린다 (글리프에 기대지 않으므로 폰트와 무관하게 같은 결과).
export const CARD_DIM_OPACITY = 0.6; // 강조되지 않은 카드의 불투명도 바닥

export const dimmedOpacity = (enter: number, dim: number) => enter * (1 - (1 - CARD_DIM_OPACITY) * dim);

// 강조도 h(0~1)에 따른 그림자 (ImageFocus 의 강조 그림자와 같은 꼴)
export const highlightShadow = (shadowRgb: string, h: number) =>
  `0 ${Math.round(14 * h)}px ${Math.round(36 * h)}px rgba(${shadowRgb},${(0.35 * h).toFixed(3)})`;

export const NumberCircle = ({ n, size = 88 }: { n: number; size?: number }) => {
  const theme = useTheme();
  return (
    <div
      style={{
        width: size,
        height: size,
        borderRadius: "50%",
        backgroundColor: theme.primary,
        color: theme.bg,
        fontSize: Math.round(size * 0.55),
        fontWeight: 700,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
      }}
    >
      {n}
    </div>
  );
};

export const ArrowRight = ({ size = 56 }: { size?: number }) => {
  const theme = useTheme();
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" fill="none" style={{ flexShrink: 0 }}>
      <path d="M8 24H36M26 12L38 24L26 36" stroke={theme.primary} strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};

// 아이콘 자리: 지금은 순서대로 기하 도형(원·네모·삼각형·마름모)을 채운다. 나중에 실제 아이콘으로 바꿀 자리.
export const IconSlot = ({ index, size = 72 }: { index: number; size?: number }) => {
  const theme = useTheme();
  const shapes = [
    <circle key="c" cx="24" cy="24" r="12" />,
    <rect key="r" x="12" y="12" width="24" height="24" rx="4" />,
    <path key="t" d="M24 10L38 36H10Z" />,
    <path key="d" d="M24 8L40 24L24 40L8 24Z" />,
  ];
  return (
    <div
      style={{
        width: size,
        height: size,
        borderRadius: "50%",
        backgroundColor: theme.bg,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
      }}
    >
      <svg width={size * 0.67} height={size * 0.67} viewBox="0 0 48 48" fill={theme.primary}>
        {shapes[index % shapes.length]}
      </svg>
    </div>
  );
};
