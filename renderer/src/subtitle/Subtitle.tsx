import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import type { SubtitleCue, SubtitleStyle } from "../types";

// 화면 아래 자막 띠. 서버(server/media/subtitles.py)가 문장을 나누고 줄바꿈까지 끝낸 lines 를 그대로 그린다(여기서는 줄을 다시 나누지 않는다).
// 위치: 서버는 자막 하나를 1줄(최대 34자)로 만든다. 1줄이면 띠 윗변이 y 968 (아래 여백 28 + 위아래 안쪽 여백 12x2 + 줄 높이 60 = 112).
// 템플릿 내용의 아래 끝(fixture 실측, 자막 없음): image_focus 를 뺀 템플릿은 y 898 이하라 1줄 띠와 70px 이상 떨어진다.
// image_focus 는 세로로 긴 그림이 평소 y 973, 강조 때(확대 + 그림자) 최대 y 1014 까지 내려와 띠와 겹칠 수 있다(평소 6px, 강조 때 최대 48px).
// 그림이 자막 없이도 안전 영역(y 940)을 넘는 레이아웃 쪽 문제라 여기서는 고치지 않는다. 2줄(직접 만든 props)이면 윗변이 y 908.
// 시각은 씬 기준 초, 프레임으로 바꿔 [start, end) 구간에 보인다.
// 잘못된 항목(숫자가 아닌 시각, end <= start, 빈 줄)은 조용히 버리고, 3줄 이상이면 앞 2줄만 그린다.
export const SUBTITLE_FONT_SIZE = 48;
export const SUBTITLE_LINE_HEIGHT = 60;
export const SUBTITLE_BOTTOM = 28;
export const SUBTITLE_PAD_Y = 12;
export const SUBTITLE_PAD_X = 32;
export const SUBTITLE_MAX_LINES = 2;

// 자막 크기 (선택 props subtitleStyle.scale, 대본 수정 화면에서 장면마다 고른다). 글자·줄 높이·안쪽 여백·모서리에 같은 배율을 곱하고 아래 여백(28)은 그대로다.
// 없거나 1 이면 위 상수 그대로라 프레임이 예전과 같다. 숫자가 아니면 1, 범위 밖이면 0.8~1.4 로 자른다 (범위·템플릿별 제한은 서버가 먼저 검사한다).
// 1줄 띠 윗변 = 1080 - 28 - (60 + 12x2) x 배율: 0.8 -> 984.8, 1.0 -> 968, 1.2 -> 951.2, 1.4 -> 934.4 (내용 아래 끝 898 과 36px 이상).
// 크기를 키우면 서버가 한 줄 글자 수를 floor(34 / 배율)로 줄여 줄 폭이 지금과 비슷하게 유지된다 (여기서는 줄을 다시 나누지 않는다).
export const SUBTITLE_SCALE_MIN = 0.8;
export const SUBTITLE_SCALE_MAX = 1.4;
export const subtitleScale = (style?: SubtitleStyle): number => {
  const s = style?.scale;
  if (typeof s !== "number" || !Number.isFinite(s)) return 1;
  return Math.min(SUBTITLE_SCALE_MAX, Math.max(SUBTITLE_SCALE_MIN, s));
};
// 자막 위치 (선택 props subtitleStyle.lift): 띠를 위로 올리는 px (1080 기준, 기본 0 이면 예전과 같다).
// 안전 범위: 띠 윗변 = 1052 - lift - 84 x 배율 >= 914 (내용 아래 끝 898 + 여유 16) -> 최대 floor(138 - 84 x 배율)를 5 단위로 내림
// (1.0 -> 50, 1.2 -> 35, 1.4 -> 20, 0.8 -> 70). 숫자가 아니거나 음수면 0, 최대를 넘으면 최대로 자른다 (서버가 먼저 검사한다).
export const SUBTITLE_LIFT_STEP = 5;
export const subtitleLiftMax = (scale: number): number =>
  Math.max(0, Math.floor((138 - (SUBTITLE_LINE_HEIGHT + SUBTITLE_PAD_Y * 2) * scale) / SUBTITLE_LIFT_STEP + 1e-9) * SUBTITLE_LIFT_STEP);
export const subtitleLift = (style?: SubtitleStyle): number => {
  const l = style?.lift;
  if (typeof l !== "number" || !Number.isFinite(l) || l <= 0) return 0;
  return Math.min(l, subtitleLiftMax(subtitleScale(style)));
};
// 1줄 띠의 윗변 y (1080 기준). 슬라이드 그림(SlideImage)은 이 위까지만 그린다 (띠를 올리면 그만큼 그림도 위에서 줄어든다)
export const subtitleTop = (style?: SubtitleStyle): number =>
  1080 - SUBTITLE_BOTTOM - subtitleLift(style) - (SUBTITLE_LINE_HEIGHT + SUBTITLE_PAD_Y * 2) * subtitleScale(style);

const valid = (c: SubtitleCue): boolean =>
  Number.isFinite(c.start) && Number.isFinite(c.end) && c.end > c.start && Array.isArray(c.lines) && c.lines.some((l) => typeof l === "string" && l.trim() !== "");

export const Subtitle = ({ cues, style }: { cues: SubtitleCue[]; style?: SubtitleStyle }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = subtitleScale(style);
  const cue = cues.find((c) => valid(c) && Math.round(c.start * fps) <= frame && frame < Math.round(c.end * fps));
  if (!cue) return null;
  const lines = cue.lines.filter((l) => typeof l === "string" && l.trim() !== "").slice(0, SUBTITLE_MAX_LINES);
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: SUBTITLE_BOTTOM + subtitleLift(style) }}>
      <div
        style={{
          backgroundColor: "rgba(0, 0, 0, 0.6)",
          color: "#FFFFFF",
          fontFamily: FONT_FAMILY,
          fontWeight: 700,
          fontSize: SUBTITLE_FONT_SIZE * s,
          lineHeight: `${SUBTITLE_LINE_HEIGHT * s}px`,
          padding: `${SUBTITLE_PAD_Y * s}px ${SUBTITLE_PAD_X * s}px`,
          borderRadius: 8 * s,
          textAlign: "center",
        }}
      >
        {lines.map((l, i) => (
          <div key={i} style={{ whiteSpace: "nowrap" }}>
            {l}
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};
