import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import type { SubtitleCue } from "../types";

// 화면 아래 자막 띠. 서버(server/media/subtitles.py)가 문장을 나누고 줄바꿈까지 끝낸 lines 를 그대로 그린다(여기서는 줄을 다시 나누지 않는다).
// 위치: 안전 영역(y 140~940) 아래 여백 안. 2줄이면 띠 윗변이 y 940 (아래 여백 36 + 위아래 안쪽 여백 8x2 + 줄 높이 44x2 = 140).
// 모든 템플릿이 y 940 아래에 내용을 두지 않으므로 레이아웃과 겹치지 않는다. 시각은 씬 기준 초, 프레임으로 바꿔 [start, end) 구간에 보인다.
// 잘못된 항목(숫자가 아닌 시각, end <= start, 빈 줄)은 조용히 버리고, 3줄 이상이면 앞 2줄만 그린다.
export const SUBTITLE_FONT_SIZE = 36;
export const SUBTITLE_LINE_HEIGHT = 44;
export const SUBTITLE_BOTTOM = 36;
export const SUBTITLE_PAD_Y = 8;
export const SUBTITLE_PAD_X = 28;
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
