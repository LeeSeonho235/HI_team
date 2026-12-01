import type { CSSProperties, ReactNode } from "react";

// 화면 배치 (선택 props placement, 대본 수정 화면의 [화면 배치]에서 장면마다 정한다).
// {"title"|"body"|"image": {dx, dy, s}}: 1920x1080 기준으로 상자를 옮긴 거리(px)와 배율. 기준점(transform-origin)은 상자의 왼쪽 위.
// 템플릿마다 제목·본문 묶음·사진을 <Placed> 로 감싸 translate + scale 만 더한다. 레이아웃 계산은 바꾸지 않는다.
// props 에 placement 가 없으면 감싸개를 그리지 않아 DOM·프레임이 예전과 같다 (서버는 기본값이면 키를 넣지 않는다).
// placement 가 있으면(웹 편집 화면은 0 이라도 넘긴다) 모든 상자를 감싸고 data-place 로 이름을 붙인다 (웹이 위치를 잰다).
// 숫자가 아니면 기본값, 범위 밖이면 자른다 (범위는 서버 server/media/placement.py 가 먼저 검사한다). 랜덤·시각 없음.
export type PlaceId = "title" | "body" | "image";
export type PlaceValue = { dx: number; dy: number; s: number };
export type Placement = Partial<Record<PlaceId, PlaceValue>>;

export const PLACE_SCALE_MIN = 0.4;
export const PLACE_SCALE_MAX = 1.6;
export const PLACE_MAX_DX = 1920;
export const PLACE_MAX_DY = 1080;

const num = (v: unknown, fallback: number, lo: number, hi: number): number =>
  typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : fallback;

// placement 가 객체가 아니면 null (감싸개 없음). 객체면 그 상자의 값 (없는 상자는 0, 0, 1)
export const placeOf = (placement: unknown, id: PlaceId): PlaceValue | null => {
  if (!placement || typeof placement !== "object" || Array.isArray(placement)) return null;
  const v = (placement as Record<string, unknown>)[id];
  const o = v && typeof v === "object" ? (v as Record<string, unknown>) : {};
  return {
    dx: num(o.dx, 0, -PLACE_MAX_DX, PLACE_MAX_DX),
    dy: num(o.dy, 0, -PLACE_MAX_DY, PLACE_MAX_DY),
    s: num(o.s, 1, PLACE_SCALE_MIN, PLACE_SCALE_MAX),
  };
};

// fill: 화면 전체(1920x1080) 틀. 절대 위치로 놓인 요소 여러 개(갈래·표·흐름·비교의 본문)를 한 덩어리로 감쌀 때 쓴다.
//   틀이 (0,0)에 같은 크기라 안쪽 요소의 좌표는 그대로다. origin 은 그 덩어리의 왼쪽 위 (템플릿이 이미 계산한 좌표).
// fill 이 아니면 흐름 안의 div 하나로 감싼다 (기준점은 감싸개 자기 왼쪽 위).
export const Placed = ({
  id,
  placement,
  fill,
  origin,
  style,
  children,
}: {
  id: PlaceId;
  placement: unknown;
  fill?: boolean;
  origin?: readonly [number, number];
  style?: CSSProperties;
  children: ReactNode;
}) => {
  const v = placeOf(placement, id);
  if (!v) return <>{children}</>;
  const box: CSSProperties = {
    ...(fill ? { position: "absolute", left: 0, top: 0, width: 1920, height: 1080 } : {}),
    ...style,
    transform: `translate(${v.dx}px, ${v.dy}px) scale(${v.s})`,
    transformOrigin: origin ? `${origin[0]}px ${origin[1]}px` : "0 0",
  };
  return (
    <div data-place={id} style={box}>
      {children}
    </div>
  );
};
