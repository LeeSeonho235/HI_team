import { ImageFocus } from "./layouts/ImageFocus";
import { TitleBullets } from "./layouts/TitleBullets";
import type { SceneProps } from "./types";

// template 에 따라 레이아웃을 고른다. 서버(pipeline/scene.py)가 렌더 전에 렌더러에 없는 템플릿을 거르지만,
// 여기까지 오면 조용히 빈 화면을 내지 않고 렌더를 실패시킨다.
export const Scene = (props: SceneProps) => {
  if (props.template === undefined || props.template === "title_bullets") return <TitleBullets {...props} />;
  if (props.template === "image_focus") return <ImageFocus {...props} />;
  throw new Error(`렌더러에 아직 없는 템플릿: ${props.template}`);
};
