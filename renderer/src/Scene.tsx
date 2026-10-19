import type { ReactElement } from "react";
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { ImageFocus } from "./layouts/ImageFocus";
import { TitleBullets } from "./layouts/TitleBullets";
import { COLORS } from "./theme/tokens";
import type { ImageFocusProps, SceneProps, TemplateName, TitleBulletsProps } from "./types";

// 템플릿 이름 -> 레이아웃과 배경색(페이드 아웃이 이 색으로 덮는다). 새 템플릿은 여기에 한 줄을 더한다.
// 서버(pipeline/scene.py)가 렌더 전에 렌더러에 없는 템플릿을 거르지만, 여기까지 오면 조용히 빈 화면을 내지 않고 렌더를 실패시킨다.
type Layout = { render: (props: SceneProps) => ReactElement; bg: string };

const LAYOUTS: Partial<Record<TemplateName, Layout>> = {
  title_bullets: { render: (p) => <TitleBullets {...(p as TitleBulletsProps)} />, bg: COLORS.bg },
  image_focus: { render: (p) => <ImageFocus {...(p as ImageFocusProps)} />, bg: COLORS.bg },
};

// 씬 끝 약 0.25초(8프레임): 마지막 프레임에서 배경색이 완전히 덮이게 한다. 영상 끝 0.8초 무음 패딩 안이라 음성은 자르지 않는다.
// 페이드가 시작되기 전 프레임에는 아무것도 그리지 않아서, 앞부분 프레임은 레이아웃만 그릴 때와 픽셀까지 같다.
export const FADE_OUT_FRAMES = 8;

const FadeOut = ({ bg }: { bg: string }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const last = durationInFrames - 1;
  const opacity = interpolate(frame, [Math.max(0, last - (FADE_OUT_FRAMES - 1)), last], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return opacity > 0 ? <AbsoluteFill style={{ backgroundColor: bg, opacity }} /> : null;
};

export const Scene = (props: SceneProps) => {
  const name: TemplateName = props.template ?? "title_bullets";
  const layout = LAYOUTS[name];
  if (!layout) throw new Error(`렌더러에 아직 없는 템플릿: ${props.template}`);
  return (
    <AbsoluteFill>
      {layout.render(props)}
      <FadeOut bg={layout.bg} />
    </AbsoluteFill>
  );
};
