import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

export const FONT_FAMILY = "Pretendard";

// public/fonts 의 로컬 파일만 사용한다 (시스템 폰트 의존 금지).
// loadFont 는 내부에서 delayRender 를 처리해 폰트 로드가 끝난 뒤 프레임을 캡처한다.
export const fontsReady = Promise.all([
  loadFont({ family: FONT_FAMILY, url: staticFile("fonts/Pretendard-Regular.woff2"), weight: "400" }),
  loadFont({ family: FONT_FAMILY, url: staticFile("fonts/Pretendard-Bold.woff2"), weight: "700" }),
]);
