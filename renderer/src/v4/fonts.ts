import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

// 배치 버전 4 전용 글꼴 이름. 기존 "Pretendard"(theme/fonts.ts, 400·700)에 굵기를 더하면 이미 fontWeight 500 을 쓰는
// 버전 3 화면(ExplainContrast·ExplainTable·ExplainChecklist)의 모습이 바뀌므로, 이름을 따로 두고 v4 에서만 쓴다.
// 파일은 Pretendard v1.3.9 공식 릴리스(github.com/orioncactus/pretendard, OFL) web/static/woff2. Regular·Bold 는 기존 파일과 같다.
export const V4_FONT = "Pretendard V4";

// 처음 v4 장면을 그릴 때 한 번만 읽는다 (loadFont 가 delayRender 로 로드가 끝난 뒤 프레임을 찍게 한다).
// 버전 1~3 장면은 이 함수를 부르지 않아 글꼴을 읽지 않는다.
let started: Promise<unknown> | null = null;
export const ensureV4Fonts = () => {
  if (!started) {
    started = Promise.all([
      loadFont({ family: V4_FONT, url: staticFile("fonts/Pretendard-Light.woff2"), weight: "300" }),
      loadFont({ family: V4_FONT, url: staticFile("fonts/Pretendard-Regular.woff2"), weight: "400" }),
      loadFont({ family: V4_FONT, url: staticFile("fonts/Pretendard-Medium.woff2"), weight: "500" }),
      loadFont({ family: V4_FONT, url: staticFile("fonts/Pretendard-Bold.woff2"), weight: "700" }),
    ]);
  }
  return started;
};
