import { createContext, useContext, type ReactNode } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { EX } from "../theme/explainer";

// 설명형 장면 사이 전환: 씬 시작에 내용 전체가 오른쪽에서 밀려 들어오고, 씬 끝에 왼쪽으로 밀려 나간다(배경은 흰색 고정).
// 씬은 따로 렌더해 -c copy 로 이어 붙이므로 두 씬을 겹칠 수 없다. 대신 나가기(Easing.in(sin))와 들어오기(Easing.out(sin))를
// 같은 거리·같은 프레임 수의 거울 곡선으로 만들어, 이어 붙이면 한 캔버스가 Easing.inOut(sin) 으로 계속 왼쪽으로 움직이는 것처럼 보인다.
// 프레임 위치: 나가기는 마지막 프레임이 완전히 빠진 빈 화면, 들어오기는 첫 프레임에서 이미 한 칸 들어와 있다
// (이음매에서 같은 위치가 두 번 찍히지 않게). 이동 거리 0 인 프레임에는 transform 을 넣지 않아 이동 구간 밖은 전환 전과 픽셀까지 같다.
// slideIn=false 면 들어오지 않고(기존처럼 제자리), slideOut=false 면 나가지 않는다(Scene 의 기존 페이드 아웃이 대신 덮는다).

// 들어오기가 켜졌는지. ExTitle 이 읽어서 들어오는 동안 제목을 처음부터 보이게 한다.
const SlideInContext = createContext(false);
export const useSlideIn = () => useContext(SlideInContext);

const clampOpts = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

// 전환 프레임 수. 아주 짧은 씬에서는 들어오기와 나가기가 겹치지 않게 줄인다.
export const slideFrames = (durationInFrames: number) => Math.max(0, Math.min(EX.slideFrames, Math.floor((durationInFrames - 1) / 2)));

// 프레임의 가로 이동량(px). 들어오기: 프레임 0..E-2 가 +D 쪽에서 0 으로, E-1 부터 0. 나가기: N-E..N-1 이 0 에서 -D 로.
export const slideShift = (frame: number, durationInFrames: number, slideIn: boolean, slideOut: boolean) => {
  const e = slideFrames(durationInFrames);
  const last = durationInFrames - 1;
  if (e > 0 && slideIn && frame < e - 1) {
    return interpolate(frame, [-1, e - 1], [EX.slideDistance, 0], { ...clampOpts, easing: Easing.out(Easing.sin) });
  }
  if (e > 0 && slideOut && frame > last - e) {
    return interpolate(frame, [last - e, last], [0, -EX.slideDistance], { ...clampOpts, easing: Easing.in(Easing.sin) });
  }
  return 0;
};

// background(선택, 배치 버전 3): 움직이지 않는 배경 층. 없으면 예전처럼 흰색 바탕만.
export const SlideTransition = ({ slideIn, slideOut, background, children }: { slideIn: boolean; slideOut: boolean; background?: ReactNode; children: ReactNode }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const shift = slideShift(frame, durationInFrames, slideIn, slideOut);
  return (
    <AbsoluteFill style={{ backgroundColor: EX.bg }}>
      {background}
      <AbsoluteFill style={shift !== 0 ? { transform: `translateX(${shift.toFixed(3)}px)` } : undefined}>
        <SlideInContext.Provider value={slideIn}>{children}</SlideInContext.Provider>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
