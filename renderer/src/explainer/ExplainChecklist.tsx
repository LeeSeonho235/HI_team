import { AbsoluteFill, Audio, useCurrentFrame } from "remotion";
import { FONT_FAMILY } from "../theme/fonts";
import { EX, EX_BODY_TOP } from "../theme/explainer";
import { useTheme } from "../theme/ThemeContext";
import { Icon } from "../icons/Icon";
import { cueState, fadeUp, resolveAudio, validCues } from "../layouts/TitleBullets";
import { BodyV2, EX_CONTENT_BOTTOM, ExTitle, appearFrame, dimmed, isLayoutV2, progress } from "./common";
import { Placed } from "../placement";
import { TEXT_W, checklistStep } from "./textBudget";

import { COUNT, ListCard, ListRowBack, V3Text, exRootBg, isLayoutV3, listCardGeometry, enterV3 } from "./v3";
import type { ExplainChecklistProps } from "../types";

export type { ExplainChecklistProps };

// 설명형: 점검 목록. 제목 아래에 확인 항목 3~5개가 말하는 순서대로(자기 큐 e{i+1} 시각에) 위에서 아래로 하나씩 나타나고,
// 나타난 뒤 CHECK_DELAY 프레임에 항목 앞의 빈 동그라미가 체크(circle-check, 포인트 색)로 켜진다. 흰 배경, 포인트 색 하나.
// 글자 크기는 textBudget.ts 의 checklistStep (48 -> 44px, 항목당 2줄, 합계 7줄). 넘는 입력(계약 위반)은 40px 로 줄여 덜 넘치게만 한다.
// 빈 동그라미는 circle-check 와 같은 원(24 격자 반지름 10)이라 체크가 켜질 때 모양이 어긋나지 않는다.
const ROW_GAP = 28; // server/pipeline/scenes_to_pptx.py CHECKLIST_ROW_GAP 과 같다
const ENTER_STAGGER = 15; // 큐가 없을 때 예비 등장 간격
const CHECK_DELAY = 8;
const CHECK_FRAMES = 10;
const OFF_COLOR = "#B8BEC9"; // 켜지기 전 동그라미 (글자가 아닌 도형이라 대비 기준 없음)

export const ExplainChecklist = ({ title, label, bullets, audioSrc, durationInSeconds, cues, layoutVersion, placement }: ExplainChecklistProps) => {
  const theme = useTheme();
  const v3 = isLayoutV3(layoutVersion);
  const enterAt = v3 ? enterV3 : fadeUp; // 버전 3 등장 곡선 (explainer/v3.tsx ENTER)
  const frame = useCurrentFrame();
  const n = bullets.length;
  const valid = validCues(cues, n, durationInSeconds);
  const state = cueState(frame, n, valid);
  const { size: fontSize, lineH, lines: lineCounts } = checklistStep(bullets);
  // 버전 3 목록 카드: 위아래 안쪽 여백·항목 간격 (지금 간격 ROW_GAP 이 최소)
  const card = v3 ? listCardGeometry(lineCounts, lineH, ROW_GAP, EX_CONTENT_BOTTOM - EX_BODY_TOP) : null;
  const ring = EX.iconBox / 2;
  const rows = (
    <>
      {bullets.map((text, i) => {
        const start = appearFrame(valid, i, 20 + i * ENTER_STAGGER);
        const enter = enterAt(frame, start);
        const on = progress(frame, start + CHECK_DELAY, CHECK_FRAMES);
        return (
          <div
            key={i}
            style={{ display: "flex", alignItems: "flex-start", gap: EX.iconGap, opacity: enter.opacity * dimmed(state.dim[i]), transform: enter.transform, ...(card ? { position: "relative", isolation: "isolate" } : {}) }}
          >
            {card ? <ListRowBack i={i} n={n} pad={card.pad} gap={card.gap} h={state.highlight[i]} color={theme.primary} /> : null}
            <div style={{ position: "relative", width: EX.iconBox, height: lineH, flexShrink: 0 }}>
              <svg width={EX.iconBox} height={EX.iconBox} style={{ position: "absolute", left: 0, top: (lineH - EX.iconBox) / 2 }} fill="none">
                <circle cx={ring} cy={ring} r={(ring * 10) / 12} stroke={OFF_COLOR} strokeWidth={EX.iconStrokePx} />
              </svg>
              <div style={{ position: "absolute", left: 0, top: (lineH - EX.iconBox) / 2, opacity: on, transform: `scale(${(0.8 + 0.2 * on).toFixed(3)})` }}>
                <Icon name="circle-check" size={EX.iconBox} color={theme.primary} strokePx={EX.iconStrokePx} />
              </div>
            </div>
            <div data-slot={`bullets.${i}`}
              style={{
                width: TEXT_W.checklist,
                fontSize,
                lineHeight: `${lineH}px`,
                fontWeight: 500,
                color: EX.text,
                wordBreak: "keep-all",
                overflowWrap: "anywhere",
              }}
            >
              {v3 ? <V3Text text={text} mark={null} markP={0} color={theme.primary} numberColor={theme.primary} countP={progress(frame, start, COUNT.frames)} /> : text}
            </div>
          </div>
        );
      })}
    </>
  );
  return (
    <AbsoluteFill style={{ backgroundColor: exRootBg(layoutVersion), fontFamily: FONT_FAMILY, padding: `${EX.safeTop}px ${EX.padX}px 0` }}>
      <Audio src={resolveAudio(audioSrc)} />
      <ExTitle title={title} frame={frame} point={theme.primary} v3={v3} label={label} placement={placement} />
      {/* 글상자: 제목 아래 본문 묶음 전체를 화면 전체 틀로 감싼다 (안쪽 좌표 그대로, 기준점은 묶음 왼쪽 위) */}
      <Placed id="body" placement={placement} fill origin={[EX.padX, EX_BODY_TOP]}>
      {card ? (
        <ListCard pad={card.pad} gap={card.gap}>{rows}</ListCard>
      ) : isLayoutV2(layoutVersion) ? (
        <BodyV2 style={{ display: "flex", flexDirection: "column", gap: ROW_GAP }}>{rows}</BodyV2>
      ) : (
        <div style={{ position: "absolute", top: EX_BODY_TOP, left: EX.padX, display: "flex", flexDirection: "column", gap: ROW_GAP }}>{rows}</div>
      )}
      </Placed>
    </AbsoluteFill>
  );
};
