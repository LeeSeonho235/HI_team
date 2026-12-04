// v4 장면 안 움직임의 크기·속도를 한 파일에 모은다 (docs/Architecture.md 7장 "배치 버전 4" 움직임).
// 모두 프레임 번호와 큐(cue)로만 정한다 (무작위·현재 시각 없음). remotion·tsx 를 불러오지 않는 순수 함수라
// scripts/check-v4-adapter.mjs 가 node 로 바로 시험한다.
//
// 규칙 (Leadde 참고 영상과 우리 영상 비교, tmp/review/v4-plan.md):
// - 카드·행·단계 칸은 처음부터 옅은 자리표시로 보이고(skeletonStart), 글은 그 항목을 말하는 시각(자기 큐 e{i+1} 의 첫 시각)에 나타난다.
// - 큐가 없거나 틀리면 예전처럼 처음에 차례로 (fallback). 목차 미리 보기(preview)도 처음에 차례로.
// - 큐가 촘촘하면 앞 항목보다 cueMinGap 프레임 이상 늦게. 장면 끝 직전 큐는 끝나기 전에 다 보이게 당긴다.
// - 진행선·갈래선은 그 항목이 나타날 때 그 항목까지 그려진다 (lineReach).

export const V4_FPS = 30; // theme/tokens.ts FPS 와 같다
export const MOTION = {
  fallback: { base: 10, stagger: 6 }, // 큐가 없을 때 항목 i 의 등장 프레임 = base + i x stagger (예전 값 그대로)
  cueMinGap: 8, // 이웃 항목 등장 사이 최소 프레임
  exitFrames: 10, // 장면 끝 밀려 나가기 (transitions.tsx EXIT_FRAMES)
  appearFrames: 20, // 등장 곡선 길이 (v3 ENTER.frames)
  reveal: { frames: 12, placeholder: 0.4 }, // 자리표시 -> 글 나타나기 프레임, 자리표시 카드 불투명도
  lineDraw: 18, // 선 한 구간이 그려지는 프레임
} as const;

type CueLike = { t: number; target: string };

export const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
export const progress01 = (frame: number, start: number, frames: number) => clamp01((frame - start) / Math.max(frames, 1));
export const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);

// 자리표시(카드 틀)가 나타나는 프레임 = 예전 등장 프레임
export const skeletonStart = (i: number) => MOTION.fallback.base + i * MOTION.fallback.stagger;

// 항목 i 의 글이 나타나는 프레임. cues 는 validCues 로 거른 것 (e1..eN, 장면 길이 안).
export const appearStarts = (n: number, cues: readonly CueLike[], durationInSeconds: number, preview = false): number[] => {
  const latest = Math.max(0, Math.floor(durationInSeconds * V4_FPS) - MOTION.exitFrames - MOTION.appearFrames);
  const out: number[] = [];
  for (let i = 0; i < n; i += 1) {
    const fb = skeletonStart(i);
    const first = preview ? undefined : cues.find((c) => c.target === `e${i + 1}`);
    let s = first ? Math.max(Math.round(first.t * V4_FPS), fb) : fb; // 자리표시보다 먼저 나오지 않는다
    // 큐로 정한 항목만 앞 항목과 cueMinGap 이상 띄운다 (큐가 없으면 예전 간격 그대로). 순서는 항상 앞 -> 뒤
    if (i > 0) s = Math.max(s, out[i - 1] + (first ? MOTION.cueMinGap : 0));
    out.push(Math.min(s, Math.max(latest, fb)));
  }
  return out;
};

// 글이 나타나는 정도 0~1 (자리표시 -> 글)
export const revealAt = (frame: number, start: number) => easeOutCubic(progress01(frame, start, MOTION.reveal.frames));

// 진행선이 그려진 정도 0~1: 항목 i 가 나타날 때 i / (n - 1) 까지 그려진다 (첫 항목은 0, 마지막 항목이 나타나면 1)
export const lineReach = (frame: number, starts: readonly number[]) => {
  const n = starts.length;
  if (n <= 1) return 1;
  let reach = 0;
  starts.forEach((s, i) => {
    reach = Math.max(reach, (i / (n - 1)) * easeOutCubic(progress01(frame, s, MOTION.lineDraw)));
  });
  return reach;
};
