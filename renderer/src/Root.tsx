import { Composition } from "remotion";
import { TitleBullets, TitleBulletsProps } from "./layouts/TitleBullets";
import { FPS, HEIGHT, WIDTH } from "./theme/tokens";
import "./theme/fonts";

const defaultProps: TitleBulletsProps = {
  title: "제목",
  bullets: ["첫째 항목", "둘째 항목", "셋째 항목"],
  audioSrc: "audio/test.wav",
  durationInSeconds: 3,
};

export const Root = () => (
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
);
