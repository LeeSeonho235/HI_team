import type { ReactElement } from "react";
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { BigStatement } from "./layouts/BigStatement";
import { Cards } from "./layouts/Cards";
import { Checklist } from "./layouts/Checklist";
import { Definition } from "./layouts/Definition";
import { ImageFocus } from "./layouts/ImageFocus";
import { SectionTitle } from "./layouts/SectionTitle";
import { SlideImage } from "./layouts/SlideImage";
import { Steps } from "./layouts/Steps";
import { TitleBulletsV2 } from "./layouts/TitleBulletsV2";
import { EXPLAINER_LAYOUTS } from "./explainer/layouts";
import { V4_LAYOUT, isV4Scene } from "./v4/layout";
import { Subtitle } from "./subtitle/Subtitle";
import { ThemeProvider } from "./theme/ThemeContext";
import { resolveTheme, type Theme } from "./theme/palettes";
import type {
  BigStatementProps,
  CardsProps,
  ChecklistProps,
  DefinitionProps,
  ImageFocusProps,
  SceneProps,
  SectionTitleProps,
  SlideImageProps,
  StepsProps,
  TemplateName,
  TitleBulletsProps,
} from "./types";

// 템플릿 이름 -> 레이아웃과 배경색(페이드 아웃이 이 색으로 덮는다). 새 템플릿은 여기에 한 줄을 더한다.
// 서버(pipeline/scene.py)가 렌더 전에 렌더러에 없는 템플릿을 거르지만, 여기까지 오면 조용히 빈 화면을 내지 않고 렌더를 실패시킨다.
// fadeOut(선택): false 를 돌려주면 씬 끝 페이드 아웃을 그리지 않는다(설명형이 옆으로 밀려 나갈 때). 없으면 항상 페이드.
type Layout = { render: (props: SceneProps) => ReactElement; bg: (theme: Theme, props: SceneProps) => string; fadeOut?: (props: SceneProps) => boolean };

const LAYOUTS: Partial<Record<TemplateName, Layout>> = {
  title_bullets: { render: (p) => <TitleBulletsV2 {...(p as TitleBulletsProps)} />, bg: (t) => t.bg },
  image_focus: { render: (p) => <ImageFocus {...(p as ImageFocusProps)} />, bg: (t) => t.bg },
  slide_image: { render: (p) => <SlideImage {...(p as SlideImageProps)} />, bg: (t) => t.bg },
  steps: { render: (p) => <Steps {...(p as StepsProps)} />, bg: (t) => t.bg },
  cards: { render: (p) => <Cards {...(p as CardsProps)} />, bg: (t) => t.bg },
  section_title: { render: (p) => <SectionTitle {...(p as SectionTitleProps)} />, bg: (t) => t.dark.bg },
  big_statement: { render: (p) => <BigStatement {...(p as BigStatementProps)} />, bg: (t) => t.strong.bg },
  definition: { render: (p) => <Definition {...(p as DefinitionProps)} />, bg: (t) => t.bg },
  checklist: { render: (p) => <Checklist {...(p as ChecklistProps)} />, bg: (t) => t.bg },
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
  // 배치 버전 4(layoutVersion === 4)는 v4/layout.tsx 로 간다. 서버는 설명형과 v4 표지(section_title)에만 layoutVersion 을 넣으므로
  // 그 밖의 템플릿(image_focus·slide_image 등)과 버전 1~3 장면은 아래 줄 그대로.
  const layout = isV4Scene(props) ? V4_LAYOUT : LAYOUTS[name] ?? EXPLAINER_LAYOUTS[name]; // 설명형은 임시로 별도 표 (explainer/layouts.tsx, 서버 PR 에서 LAYOUTS 로 합친다)
  if (!layout) throw new Error(`렌더러에 아직 없는 템플릿: ${props.template}`);
  const theme = resolveTheme(props.theme);
  return (
    <ThemeProvider value={theme}>
      <AbsoluteFill>
        {layout.render(props)}
        {props.subtitles?.length ? <Subtitle cues={props.subtitles} style={props.subtitleStyle} /> : null /* 자막: 레이아웃 위, 페이드 아웃 아래(설명형 전환 밖이라 움직이지 않는다) */}
        {layout.fadeOut?.(props) === false ? null : <FadeOut bg={layout.bg(theme, props)} />}
      </AbsoluteFill>
    </ThemeProvider>
  );
};
