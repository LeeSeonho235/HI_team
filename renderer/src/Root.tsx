import { Composition } from "remotion";
import { Scene } from "./Scene";
import { TitleBullets, TitleBulletsProps } from "./layouts/TitleBullets";
import { FPS, HEIGHT, WIDTH } from "./theme/tokens";
import type { SceneProps } from "./types";
import "./theme/fonts";

const defaultProps: TitleBulletsProps = {
  title: "제목",
  bullets: ["첫째 항목", "둘째 항목", "셋째 항목"],
  audioSrc: "audio/test.wav",
  durationInSeconds: 3,
};

export const Root = () => (
  <>
    {/* 기존 컴포지션: ID 와 설정을 그대로 유지한다 (서버는 Scene 을 쓰고, 이 ID 는 Studio·기존 스크립트용) */}
    <Composition
      id="TitleBullets"
      component={TitleBullets}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FPS * 3}
      defaultProps={defaultProps}
      calculateMetadata={({ props }) => ({ durationInFrames: Math.ceil(props.durationInSeconds * FPS) })}
    />
    {/* template 으로 레이아웃을 고르는 컴포지션 (pipeline/scene.py 의 COMPOSITION_ID) */}
    <Composition
      id="Scene"
      component={Scene}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FPS * 3}
      defaultProps={defaultProps as SceneProps}
      calculateMetadata={({ props }) => ({ durationInFrames: Math.ceil(props.durationInSeconds * FPS) })}
    />
  </>
);
