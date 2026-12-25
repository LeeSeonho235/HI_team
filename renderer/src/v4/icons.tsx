import type { CSSProperties } from "react";

export type V4IconName =
  | "upload"
  | "download"
  | "edit"
  | "play"
  | "refresh"
  | "check"
  | "x"
  | "minus"
  | "arrow-right"
  | "sparkles"
  | "layers"
  | "clock"
  | "mic"
  | "file"
  | "move"
  | "sliders"
  | "list";

// v4 전용 단색 선형 아이콘 (외부 의존성 없음, 24x24 기준 2px 선)
export const V4Icon = ({
  name,
  size = 28,
  color = "currentColor",
  strokeWidth = 2,
  draw,
  style,
}: {
  name: V4IconName;
  size?: number;
  color?: string;
  strokeWidth?: number;
  draw?: number; // check·x·minus 만: 0~1 그려진 정도 (선이 시작점부터 그려진다, motion.ts checkDrawAt). 없으면 다 그려진 모습
  style?: CSSProperties;
}) => {
  // 선 하나가 d(0~1)만큼 그려진 모습: pathLength 1 기준 점선 한 마디. 0 이면 숨기고(둥근 끝 점이 남지 않게), 1 이면 점선 없이
  const seg = (d: number | undefined) =>
    d === undefined || d >= 1 ? {} : d <= 0 ? { opacity: 0 } : { pathLength: 1, strokeDasharray: "1 1", strokeDashoffset: Number((1 - d).toFixed(4)) };
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: color,
    strokeWidth,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    style: { flexShrink: 0, display: "block", ...style },
  };

  switch (name) {
    case "upload":
      return (
        <svg {...common}>
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
          <polyline points="17 8 12 3 7 8" />
          <line x1="12" y1="3" x2="12" y2="15" />
        </svg>
      );
    case "download":
      return (
        <svg {...common}>
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
          <polyline points="7 10 12 15 17 10" />
          <line x1="12" y1="15" x2="12" y2="3" />
        </svg>
      );
    case "edit":
      return (
        <svg {...common}>
          <path d="M12 20h9" />
          <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
        </svg>
      );
    case "play":
      return (
        <svg {...common}>
          <rect x="2" y="4" width="20" height="16" rx="3" />
          <polygon points="10 9 16 12 10 15 10 9" fill={color} stroke="none" />
        </svg>
      );
    case "refresh":
      return (
        <svg {...common}>
          <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
          <path d="M3 3v5h5" />
          <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
          <path d="M16 16h5v5" />
        </svg>
      );
    case "check":
      return (
        <svg {...common}>
          {/* 짧은 획(왼쪽)부터 긴 획 쪽으로 그려지게 점 순서를 왼쪽부터 (모양은 같다) */}
          <polyline points="4 12 9 17 20 6" {...seg(draw)} />
        </svg>
      );
    case "x":
      return (
        <svg {...common}>
          {/* 왼쪽 위 -> 오른쪽 아래 획을 먼저, 그다음 오른쪽 위 -> 왼쪽 아래 (draw 의 앞 절반·뒤 절반) */}
          <line x1="6" y1="6" x2="18" y2="18" {...seg(draw === undefined ? undefined : Math.min(1, draw * 2))} />
          <line x1="18" y1="6" x2="6" y2="18" {...seg(draw === undefined ? undefined : Math.max(0, draw * 2 - 1))} />
        </svg>
      );
    case "minus":
      return (
        <svg {...common}>
          <line x1="5" y1="12" x2="19" y2="12" {...seg(draw)} />
        </svg>
      );
    case "arrow-right":
      return (
        <svg {...common}>
          <line x1="5" y1="12" x2="19" y2="12" />
          <polyline points="12 5 19 12 12 19" />
        </svg>
      );
    case "sparkles":
      return (
        <svg {...common}>
          <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
        </svg>
      );
    case "layers":
      return (
        <svg {...common}>
          <polygon points="12 2 2 7 12 12 22 7 12 2" />
          <polyline points="2 12 12 17 22 12" />
          <polyline points="2 17 12 22 22 17" />
        </svg>
      );
    case "clock":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <polyline points="12 7 12 12 15 14" />
        </svg>
      );
    case "mic":
      return (
        <svg {...common}>
          <rect x="9" y="2" width="6" height="12" rx="3" />
          <path d="M5 10a7 7 0 0 0 14 0" />
          <line x1="12" y1="17" x2="12" y2="21" />
          <line x1="8" y1="21" x2="16" y2="21" />
        </svg>
      );
    case "file":
      return (
        <svg {...common}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <line x1="8" y1="13" x2="16" y2="13" />
          <line x1="8" y1="17" x2="13" y2="17" />
        </svg>
      );
    case "move":
      return (
        <svg {...common}>
          <polyline points="5 9 2 12 5 15" />
          <polyline points="9 5 12 2 15 5" />
          <polyline points="15 19 12 22 9 19" />
          <polyline points="19 9 22 12 19 15" />
          <line x1="2" y1="12" x2="22" y2="12" />
          <line x1="12" y1="2" x2="12" y2="22" />
        </svg>
      );
    case "sliders":
      return (
        <svg {...common}>
          <line x1="4" y1="21" x2="4" y2="14" />
          <line x1="4" y1="10" x2="4" y2="3" />
          <line x1="12" y1="21" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12" y2="3" />
          <line x1="20" y1="21" x2="20" y2="16" />
          <line x1="20" y1="12" x2="20" y2="3" />
          <line x1="2" y1="14" x2="6" y2="14" />
          <line x1="10" y1="8" x2="14" y2="8" />
          <line x1="18" y1="16" x2="22" y2="16" />
        </svg>
      );
    case "list":
      return (
        <svg {...common}>
          <line x1="9" y1="6" x2="20" y2="6" />
          <line x1="9" y1="12" x2="20" y2="12" />
          <line x1="9" y1="18" x2="20" y2="18" />
          <circle cx="4.5" cy="6" r="1.2" fill={color} stroke="none" />
          <circle cx="4.5" cy="12" r="1.2" fill={color} stroke="none" />
          <circle cx="4.5" cy="18" r="1.2" fill={color} stroke="none" />
        </svg>
      );
  }
};
