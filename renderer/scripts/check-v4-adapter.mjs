// 배치 버전 4 어댑터(src/v4/adapter.ts) 매핑 확인.
// 사용 (renderer 폴더에서): node scripts/check-v4-adapter.mjs
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { adaptToV4 } = await import(resolve(here, "../src/v4/adapter.ts"));

let failed = 0;
const check = (name, ok, detail = "") => {
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? "  " + detail : ""}`);
};

const base = { audioSrc: "audio/test.wav", durationInSeconds: 5, layoutVersion: 4, theme: "navy" };

// 1. section_title -> cover
const cover = adaptToV4({ ...base, template: "section_title", title: "교육용 영상 스튜디오 사용 제한 안내", label: "01 · 도입", bullets: [] });
check("section_title -> cover", cover?.v4 === "cover" && cover?.titleLines?.length === 2 && cover?.subtitle === "01 · 도입");

// 2. explain_lines (다른 단위 3개 수치) -> big_numbers
const big = adaptToV4({
  ...base,
  template: "explain_lines",
  title: "제작 한도는 세 가지예요",
  bullets: ["영상 한 편 최대 12장면", "한 영상 수정 5번", "하루 제작 3편"],
});
check(
  "explain_lines(다른 단위 수치 3개) -> big_numbers",
  big?.v4 === "big_numbers" && big?.numbers?.length === 3 && big.numbers[0].num === "12" && big.numbers[0].unit === "장면",
);

// 3. explain_lines (같은 단위 수치 비교) -> bar_chart
const bars1 = adaptToV4({
  ...base,
  template: "explain_lines",
  title: "제작 시간 비교",
  bullets: ["기존 수작업: 180분", "일반 영상 편집: 60분", "EduStudio: 8분"],
});
check(
  "explain_lines(같은 단위 수치 비교) -> bar_chart",
  bars1?.v4 === "bar_chart" && bars1?.bars?.length === 3 && bars1.bars[0].value === 180 && bars1.bars[2].value === 8,
);

// 4. explain_table (2열 수치 표) -> bar_chart
const bars2 = adaptToV4({
  ...base,
  template: "explain_table",
  title: "방식별 소요 시간",
  columns: ["방식", "소요 시간"],
  bullets: ["직접 제작", "도구 편집", "EduStudio"],
  texts: [["180분"], ["60분"], ["8분"]],
});
check("explain_table(수치 표) -> bar_chart", bars2?.v4 === "bar_chart" && bars2?.bars?.length === 3 && bars2.bars[1].value === 60);

// 5. explain_table (체크 표) -> null (v3 폴백)
const tbl = adaptToV4({
  ...base,
  template: "explain_table",
  title: "기능 비교",
  columns: ["무료", "기업"],
  bullets: ["동시 제작", "브랜드 색"],
  cells: [["x", "check"], ["x", "check"]],
});
check("explain_table(체크 표) -> v3 fallback(null)", tbl === null);

// 6. explain_lines (연도 포함) -> 숫자로 오인하지 않고 columns 유지
const yr = adaptToV4({
  ...base,
  template: "explain_lines",
  title: "일정 안내",
  bullets: ["2026년 10월 기획 완료", "2026년 11월 베타 공개", "2026년 12월 정식 발표"],
});
check("explain_lines(연도 문장) -> columns (수치 오인 없음)", yr?.v4 === "columns");

// 7. explain_lines (4개) -> bento, (1개) -> columns(밝은 단일 카드, explain_callout 다크와 대비), (2개) -> list_red
check("explain_lines(4개) -> bento", adaptToV4({ ...base, template: "explain_lines", title: "넷", bullets: ["가", "나", "다", "라"] })?.v4 === "bento");
check("explain_lines(1개) -> columns", adaptToV4({ ...base, template: "explain_lines", title: "핵심", bullets: ["한 문장 설명"] })?.v4 === "columns");
check("explain_lines(2개) -> list_red", adaptToV4({ ...base, template: "explain_lines", title: "둘", bullets: ["하나", "둘"] })?.v4 === "list_red");

// 8. flow / contrast / callout / checklist / fanout
check("explain_flow -> timeline", adaptToV4({ ...base, template: "explain_flow", title: "흐름", bullets: ["1단계", "2단계", "3단계"] })?.v4 === "timeline");
check("explain_contrast -> compare", adaptToV4({ ...base, template: "explain_contrast", title: "비교", bullets: ["전", "후"] })?.v4 === "compare");
check("explain_callout -> callout", adaptToV4({ ...base, template: "explain_callout", title: "주의", badge: "중요", bullets: ["확인하세요"] })?.v4 === "callout");
check("explain_checklist -> label_rows", adaptToV4({ ...base, template: "explain_checklist", title: "체크", bullets: ["하나", "둘", "셋"] })?.v4 === "label_rows");
check("explain_fanout -> v3 fallback(null)", adaptToV4({ ...base, template: "explain_fanout", title: "구조", hub: "중심", bullets: ["가", "나"] }) === null);

// 9. 좌우 비교의 모양: 짝 라벨(전/후, 나쁜 예/좋은 예 …)일 때만 꼬리표·화살표, 나란한 두 가지는 같은 모양
const cmp = (labels) => adaptToV4({ ...base, template: "explain_contrast", title: "비교", bullets: ["왼쪽", "오른쪽"], labels })?.compare;
const cases = [
  [["도입 전", "도입 후"], "change", "BEFORE"],
  [["Before", "After"], "change", "BEFORE"],
  [["잘못된 예", "올바른 예"], "right_wrong", "BAD"],
  [undefined, "right_wrong", "BAD"], // 라벨 없음 -> 서버 기본 라벨(잘못된 예/올바른 예)
  [["하지 말아야 할 것", "해야 할 것"], "right_wrong", "DON'T"],
  [["사용 금지", "사용 허용"], "right_wrong", "DON'T"],
  [["PPT로 만들기", "문서로 만들기"], "parallel", ""],
  [["기본", "전체 공개"], "parallel", ""],
  [["도입 후", "도입 전"], "parallel", ""], // 거꾸로 놓인 짝은 방향을 단정하지 않는다
];
for (const [labels, mode, badge] of cases) {
  const c = cmp(labels);
  check(`explain_contrast ${JSON.stringify(labels)} -> ${mode}`, c?.mode === mode && c?.left.badge === badge, `got ${c?.mode} ${c?.left.badge}`);
}

if (failed > 0) {
  console.error(`\n${failed} failed`);
  process.exit(1);
}
console.log("\nall passed");
