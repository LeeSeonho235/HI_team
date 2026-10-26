import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import type { SubtitleCue } from "../types";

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

const valid = (c: SubtitleCue): boolean =>
  Number.isFinite(c.start) && Number.isFinite(c.end) && c.end > c.start && Array.isArray(c.lines) && c.lines.some((l) => typeof l === "string" && l.trim() !== "");

export const Subtitle = ({ cues }: { cues: SubtitleCue[] }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const cue = cues.find((c) => valid(c) && Math.round(c.start * fps) <= frame && frame < Math.round(c.end * fps));
  if (!cue) return null;
  const lines = cue.lines.filter((l) => typeof l === "string" && l.trim() !== "").slice(0, SUBTITLE_MAX_LINES);
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: SUBTITLE_BOTTOM }}>
      <div
        style={{
          backgroundColor: "rgba(0, 0, 0, 0.6)",
          color: "#FFFFFF",
          fontFamily: FONT_FAMILY,
          fontWeight: 700,
          fontSize: SUBTITLE_FONT_SIZE,
          lineHeight: `${SUBTITLE_LINE_HEIGHT}px`,
          padding: `${SUBTITLE_PAD_Y}px ${SUBTITLE_PAD_X}px`,
          borderRadius: 8,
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
