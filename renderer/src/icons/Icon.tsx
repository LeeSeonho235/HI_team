import { createElement } from "react";
import { ICONS, type IconName } from "./lucide";

// 허용 목록(lucide.ts)에 있는 이름만 그린다. 목록 밖 이름, 빈 문자열, null 은 null (아이콘 없이 그린다).
export const isIconName = (name: unknown): name is IconName =>
  typeof name === "string" && Object.prototype.hasOwnProperty.call(ICONS, name);

// strokePx: 화면 기준 선 굵기(px). 24 격자 단위로 바꿔 넘긴다.
export const Icon = ({ name, size, color, strokePx }: { name: unknown; size: number; color: string; strokePx: number }) => {
  if (!isIconName(name)) return null;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={(strokePx * 24) / size}
      strokeLinecap="round"
      strokeLinejoin="round"
      style={{ flexShrink: 0, display: "block" }}
    >
      {ICONS[name].map(([tag, attrs], i) => createElement(tag, { key: i, ...attrs }))}
    </svg>
  );
};
