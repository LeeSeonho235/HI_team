// 숫자 카운트업 값 계산 (배치 버전 3). remotion·JSX 를 쓰지 않아 node 로 바로 확인할 수 있다 (scripts/check-count-up.mjs). 그리는 부분은 v3.tsx 의 CountNumber.
// 숫자가 나타날 때 0 -> 목표값으로 COUNT.frames 프레임 동안 올린다. 곡선 easeOutCubic 은 0~1 에서 단조 증가하고 1 을 넘지 않는다(overshoot 없음).
// 세는 동안의 표시값은 정수만(목표값 x 곡선을 내림)이라 목표값을 넘지 않고 프레임에 따라 줄어들지 않는다. 목표값 그대로(소수·쉼표 포함)는 다 센 프레임(p >= 1)부터.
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
// 세는 중의 값: 정수로 내림, 목표값이 쉼표 묶음("1,000")이면 쉼표도 붙인다.
export const countValue = (c: NonNullable<Count>, p: number) => Math.min(Math.floor(c.target), Math.floor(c.target * easeOutCubic(Math.min(1, Math.max(0, p)))));
export const formatCount = (c: NonNullable<Count>, v: number) => {
  const s = String(v);
  return c.grouped ? s.replace(/\B(?=(\d{3})+(?!\d))/g, ",") : s;
};
export const easeOutCubic = (t: number) => 1 - (1 - t) ** 3;
// p: 0~1 진행도 (나타난 프레임부터 COUNT.frames). 1 이면 원문 그대로.
export const countText = (num: string, p: number) => {
  const c = countOf(num);
  if (!c || p >= 1) return num;
  return formatCount(c, countValue(c, p));
};
