// 배치 버전 4 어댑터(src/v4/adapter.ts) 매핑 확인.
// 사용 (renderer 폴더에서): node scripts/check-v4-adapter.mjs (루트 npm test 에도 들어 있다)
import { readFileSync, readdirSync } from "node:fs";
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
const eqJ = (a, b) => JSON.stringify(a) === JSON.stringify(b);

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

// 5. explain_table (체크 표 / 일반 글 표) -> v4 table
const tblCheck = adaptToV4({
  ...base,
  template: "explain_table",
  title: "기능 비교",
  columns: ["무료", "기업"],
  bullets: ["동시 제작", "브랜드 색"],
  cells: [["x", "check"], ["x", "check"]],
});
check("explain_table(체크 표) -> v4 table", tblCheck?.v4 === "table" && tblCheck?.table?.cells?.length === 2);

const tblText = adaptToV4({
  ...base,
  template: "explain_table",
  title: "목소리와 자막은 이렇게 만듭니다",
  label: "02 · 화면과 목소리",
  columns: ["만드는 방법", "직접 바꾸기"],
  bullets: ["목소리", "자막"],
  texts: [["ElevenLabs AI", "읽는 법 교정"], ["자동 생성", "크기·위치 조절"]],
});
check("explain_table(일반 글 표) -> v4 table", tblText?.v4 === "table" && tblText?.table?.texts?.length === 2);

// 6. explain_lines (연도 포함) -> 숫자로 오인하지 않고 columns 유지
const yr = adaptToV4({
  ...base,
  template: "explain_lines",
  title: "일정 안내",
  bullets: ["2026년 10월 기획 완료", "2026년 11월 베타 공개", "2026년 12월 정식 발표"],
});
check("explain_lines(연도 문장) -> columns (수치 오인 없음)", yr?.v4 === "columns");

// 7. explain_lines (3항목 섹션별 분산)
check("explain_lines(3항목 01섹션) -> columns", adaptToV4({ ...base, template: "explain_lines", label: "01 · 도입", title: "셋", bullets: ["가", "나", "다"] })?.v4 === "columns");
check("explain_lines(3항목 02섹션) -> bento", adaptToV4({ ...base, template: "explain_lines", label: "02 · 기능", title: "셋", bullets: ["가", "나", "다"] })?.v4 === "bento");
check("explain_lines(3항목 03섹션) -> list_red", adaptToV4({ ...base, template: "explain_lines", label: "03 · 정리", title: "셋", bullets: ["가", "나", "다"] })?.v4 === "list_red");

// 8. explain_lines (4개/1개/2개)
check("explain_lines(4개) -> bento", adaptToV4({ ...base, template: "explain_lines", title: "넷", bullets: ["가", "나", "다", "라"] })?.v4 === "bento");
check("explain_lines(1개) -> columns", adaptToV4({ ...base, template: "explain_lines", title: "핵심", bullets: ["한 문장 설명"] })?.v4 === "columns");
check("explain_lines(2개) -> list_red", adaptToV4({ ...base, template: "explain_lines", title: "둘", bullets: ["하나", "둘"] })?.v4 === "list_red");

// 9. explain_flow 섹션별 방향 변주 + 내용별 아이콘
const flow1 = adaptToV4({ ...base, template: "explain_flow", label: "01 · 시작", title: "흐름", bullets: ["자료 올리기", "영상 만들기", "영상 받기"] });
const flow2 = adaptToV4({ ...base, template: "explain_flow", label: "02 · 고치기", title: "흐름", bullets: ["화면 배치 누르기", "끌어 옮기기", "글 두 번 눌러 고치기"] });
check("explain_flow(01섹션) -> horizontal + 아이콘 매칭", flow1?.v4 === "timeline" && flow1?.timelineVariant === "horizontal" && flow1?.steps?.[2]?.icon === "download");
check("explain_flow(02섹션) -> vertical + 아이콘 매칭", flow2?.v4 === "timeline" && flow2?.timelineVariant === "vertical" && flow2?.steps?.[1]?.icon === "move" && flow2?.steps?.[2]?.icon === "edit");

// 10. explain_fanout 도입(left) vs 본문(top) 변주 + 목록 아이콘 매칭
const fanIntro = adaptToV4({ ...base, template: "explain_fanout", title: "이 강의에서 다룰 내용", hub: "교육 영상 만들기", bullets: ["자료만 넣으면 영상", "화면과 목소리, 고치기"] });
const fanBody = adaptToV4({ ...base, template: "explain_fanout", label: "02 · 화면과 목소리", title: "슬라이드가 아닌 새 설명 화면", hub: "설명 화면", bullets: ["목록", "단계 흐름", "비교 표"] });
check("explain_fanout(도입) -> fanout left", fanIntro?.v4 === "fanout" && fanIntro?.fanout?.variant === "left");
check("explain_fanout(본문) -> fanout top + 목록 아이콘(list)", fanBody?.v4 === "fanout" && fanBody?.fanout?.variant === "top" && fanBody?.fanout?.branches?.[0]?.icon === "list");

// 11. callout / checklist
check("explain_callout -> callout", adaptToV4({ ...base, template: "explain_callout", title: "주의", badge: "중요", bullets: ["확인하세요"] })?.v4 === "callout");
check("explain_checklist -> label_rows", adaptToV4({ ...base, template: "explain_checklist", title: "체크", bullets: ["하나", "둘", "셋"] })?.v4 === "label_rows");

// 12. 좌우 비교의 모양 (PR #284 보존 확인)
const cmp = (labels) => adaptToV4({ ...base, template: "explain_contrast", title: "비교", bullets: ["왼쪽", "오른쪽"], labels })?.compare;
const cases = [
  [["도입 전", "도입 후"], "change", "BEFORE"],
  [["Before", "After"], "change", "BEFORE"],
  [["잘못된 예", "올바른 예"], "right_wrong", "BAD"],
  [undefined, "right_wrong", "BAD"],
  [["하지 말아야 할 것", "해야 할 것"], "right_wrong", "DON'T"],
  [["사용 금지", "사용 허용"], "right_wrong", "DON'T"],
  [["PPT로 만들기", "문서로 만들기"], "parallel", ""],
  [["기본", "전체 공개"], "parallel", ""],
  [["도입 후", "도입 전"], "parallel", ""],
];
for (const [labels, mode, badge] of cases) {
  const c = cmp(labels);
  check(`explain_contrast ${JSON.stringify(labels)} -> ${mode}`, c?.mode === mode && c?.left.badge === badge, `got ${c?.mode} ${c?.left.badge}`);
}

// 13. 서버 props 모양 샘플(fixtures/v4_adapter/*.json, 전/후 비교 입력)이 지금 어떤 모양으로 바뀌는지.
// 모양 규칙을 바꾸는 PR 은 이 표를 같이 고친다 (표에 없는 샘플이 생기거나 샘플이 빠져도 실패).
const SHAPE_CASES = JSON.parse(readFileSync(resolve(here, "../../shared/v4_shape_cases.json"), "utf8"));
const SHAPES = SHAPE_CASES.fixtures; // 서버 media/v4_shape.py 와 같은 표 (tests/test_v4_shape.py 가 같은 파일을 읽는다)
const variantOf = (v) => v?.fanout?.variant ?? v?.timelineVariant ?? v?.compare?.mode;
const fixDir = resolve(here, "../fixtures/v4_adapter");
const files = readdirSync(fixDir).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5)).sort();
check("v4_adapter 샘플 목록 = SHAPES 표", JSON.stringify(files) === JSON.stringify(Object.keys(SHAPES).sort()), `files ${files.join(",")}`);
for (const name of files) {
  const props = JSON.parse(readFileSync(resolve(fixDir, `${name}.json`), "utf8"));
  const v = adaptToV4(props);
  const [kind, variant] = SHAPES[name] ?? [];
  const ok = props.layoutVersion === 4 && !("v4" in props) && v?.v4 === kind && (variant === undefined || variantOf(v) === variant);
  check(`v4_adapter/${name} -> ${kind}${variant ? ` ${variant}` : ""}`, ok, `got ${v?.v4} ${variantOf(v) ?? ""}`);
}

// 16. warn: 서버 tones·tone 이 v4 컴포넌트까지 그대로 간다 (경고 표시는 컴포넌트가 그린다)
for (const name of files) {
  const props = JSON.parse(readFileSync(resolve(fixDir, `${name}.json`), "utf8"));
  if (!props.tones && !props.tone) continue;
  const v = adaptToV4(props);
  check(`v4_adapter/${name}: tones·tone 전달`, JSON.stringify(v.tones) === JSON.stringify(props.tones) && v.tone === props.tone);
}

// 15. 글 한도: 서버 계약(v3 한도)을 통과한 샘플은 모두 v4 칸에 들어가야 한다 (필요하면 글자를 줄여서, textBudget.ts 의 v4*Step).
const tb = await import(resolve(here, "../src/explainer/textBudget.ts"));
const fitOf = (v) => {
  switch (v.v4) {
    case "columns": return tb.v4ColumnsStep(v.bullets);
    case "bento": return tb.v4BentoStep(v.bullets);
    case "list_red": return tb.v4ListRedStep(v.bullets);
    case "label_rows": return tb.v4LabelRowsStep(v.bullets);
    case "fanout": return tb.v4FanoutStep(v.fanout.branches.map((b) => b.text), v.fanout.variant);
    case "timeline": return tb.v4TimelineStep(v.steps.map((s) => s.title), v.steps.map((s) => s.desc), v.timelineVariant);
    case "table": return tb.v4TableStep(v.table.rows, v.table.columns, v.table.texts);
    case "compare": return tb.v4CompareStep([v.compare.left.items[0], v.compare.right.items[0]]);
    case "callout": return tb.v4CalloutStep(v.calloutLines, Boolean(v.subtitle));
    case "cover": return tb.v4CoverStep(v.titleLines);
    default: return { ok: true }; // big_numbers·bar_chart: 캡션은 adapter 가 22자 이하만 쓴다
  }
};
for (const name of files) {
  const v = adaptToV4(JSON.parse(readFileSync(resolve(fixDir, `${name}.json`), "utf8")));
  const fit = fitOf(v);
  check(`v4_adapter/${name}: v4 칸에 들어감`, fit.ok === true, JSON.stringify(fit));
}

// 14. 원문에 없는 글을 화면에 넣지 않는다 (CLAUDE.md 규칙 8).
// (가) 컴포넌트에 박아 둔 기본 글이 다시 생기지 않는지 (주석 줄은 빼고 본다)
const srcDir = resolve(here, "../src/v4");
const BANNED = /가지 구성|가지 핵심|강의 개요|핵심 안내|EduStudio/;
for (const f of readdirSync(srcDir).filter((x) => /\.tsx?$/.test(x))) {
  const hits = readFileSync(resolve(srcDir, f), "utf8")
    .split("\n")
    .map((line, i) => [i + 1, line])
    .filter(([, line]) => BANNED.test(line) && !/^\s*(\/\/|\{\/\*|\*)/.test(line));
  check(`src/v4/${f}: 원문에 없는 기본 글 없음`, hits.length === 0, hits.map(([n, l]) => `${n}: ${l.trim()}`).join(" | "));
}
// (다) 글자 크기: fontSize 에 직접 적은 숫자와 *Font 상수의 숫자는 본문 최소(28) 이상. 라벨은 토큰(V4.labelText·V4.chipText, 24 이상)으로만.
// 값 자리(식의 처음·? 뒤·: 뒤·( 뒤)의 숫자만 본다 ("cellFont + 4", "n >= 4" 의 숫자는 보지 않는다).
const { V4 } = await import(resolve(here, "../src/v4/tokens.ts"));
const MIN_BODY = Math.max(28, V4.minBody ?? 0); // 토큰이 없어도 CLAUDE.md 의 28 로 본다
check("tokens: 라벨 토큰이 라벨 최소 이상", V4.labelText >= V4.minLabel && V4.chipText >= V4.minLabel && V4.minLabel >= 24 && V4.minBody >= 28);
for (const f of readdirSync(srcDir).filter((x) => x.endsWith(".tsx"))) {
  const small = [];
  readFileSync(resolve(srcDir, f), "utf8")
    .split("\n")
    .forEach((line, i) => {
      const exprs = [...line.matchAll(/fontSize:\s*([^,}]+)/g)].map((m) => m[1]);
      const decl = line.match(/const \w*Font\s*=\s*([^;]+)/);
      if (decl) exprs.push(decl[1]);
      for (const e of exprs) {
        // 값 자리의 숫자만 (식의 처음, ? 뒤, : 뒤, ( 뒤). 비교식(n >= 4)·덧셈(+ 4)의 숫자는 보지 않는다
        for (const m of e.matchAll(/(?:^|[?:(])\s*(\d+(?:\.\d+)?)\b/g)) {
          const n = Number(m[1]);
          if (n < MIN_BODY) small.push(`${i + 1}: ${e.trim()}`);
        }
      }
    });
  check(`src/v4/${f}: 글자 크기 본문 ${MIN_BODY}px·라벨 토큰`, small.length === 0, small.join(" | "));
}
// (라) 색: 색 값(#RRGGBB)은 tokens.ts 에만, blur 광원·전면 그라데이션(bgGradient) 금지 (mp4 x264 에서 동심원·사선 계단 무늬가 보였다, 2026-12-04)
for (const f of readdirSync(srcDir).filter((x) => /\.tsx?$/.test(x) && x !== "tokens.ts")) {
  const bad = readFileSync(resolve(srcDir, f), "utf8")
    .split("\n")
    .map((line, i) => [i + 1, line])
    .filter(([, line]) => !/^\s*(\/\/|\{\/\*|\*)/.test(line) && (/#[0-9A-Fa-f]{6}\b/.test(line) || /blur\(/.test(line) || /bgGradient\(/.test(line)));
  check(`src/v4/${f}: 색은 토큰만, blur·전면 그라데이션 없음`, bad.length === 0, bad.map(([n, l]) => `${n}: ${l.trim()}`).join(" | "));
}
// (나) adapter 가 만든 화면 글은 모두 서버 props 의 글(제목·라벨·항목·허브·배지·열·칸·칸 라벨)에서 온다.
// 번호 라벨(STEP nn, CHECK nn)과 비교 꼬리표(BEFORE/AFTER 등)는 결정에 따라 남기는 라벨이라 보지 않는다.
const CONTRAST_DEFAULTS = ["잘못된 예", "올바른 예"]; // 서버 CONTRAST_DEFAULT_LABELS (labels 가 없을 때 서버·PPT 도 쓰는 글)
const sourceText = (p) =>
  [p.title, p.label, p.hub, p.badge, ...(p.bullets ?? []), ...(p.columns ?? []), ...(p.labels ?? []), ...(p.texts ?? []).flat(), ...CONTRAST_DEFAULTS]
    .filter((s) => typeof s === "string")
    .join("\n");
const shownText = (v) => [
  v.chip,
  v.brand,
  v.subtitle,
  ...(v.titleLines ?? []),
  ...(v.calloutLines ?? []),
  ...(v.bullets ?? []),
  v.fanout?.hub,
  ...(v.fanout?.branches ?? []).map((b) => b.text),
  ...(v.steps ?? []).flatMap((s) => [s.title, s.desc]),
  ...(v.table?.columns ?? []),
  ...(v.table?.rows ?? []),
  ...(v.table?.texts ?? []).flat(),
  ...[v.compare?.left, v.compare?.right].flatMap((s) => (s ? [s.heading, ...s.items] : [])),
  ...(v.numbers ?? []).flatMap((x) => [x.caption]),
  ...(v.bars ?? []).flatMap((x) => [x.label, x.note]),
  ...(v.donuts ?? []).flatMap((x) => [x.label, x.note]),
];
for (const name of files) {
  const props = JSON.parse(readFileSync(resolve(fixDir, `${name}.json`), "utf8"));
  const src = sourceText(props);
  const extra = shownText(adaptToV4(props) ?? {}).filter((s) => typeof s === "string" && s.trim() && !src.includes(s.trim()));
  check(`v4_adapter/${name}: 화면 글이 모두 원문에 있음`, extra.length === 0, `원문에 없음: ${JSON.stringify(extra)}`);
}

// 18. 서버 모양 (shared/v4_shape_cases.json cases, server/media/v4_shape.py candidates 첫 후보와 같아야 한다)
const variantOf2 = (v) => v?.fanout?.variant ?? v?.timelineVariant;
for (const c of SHAPE_CASES.cases) {
  const v = adaptToV4({ ...base, title: "제목", ...c.scene });
  const [kind, variant] = c.expect;
  check(`v4 모양 사례 ${c.id} -> ${c.expect.join(" ")}`, v?.v4 === kind && (variant === undefined || variantOf2(v) === variant), `got ${v?.v4} ${variantOf2(v) ?? ""}`);
}
// 19. props.v4Shape (서버가 정한 모양): 그릴 수 있으면 그대로, 아니면 예전 규칙
const three = { ...base, template: "explain_lines", label: "01 · 가", title: "셋", bullets: ["가", "나", "다"] };
check("v4Shape bento -> bento", adaptToV4({ ...three, v4Shape: { kind: "bento" } })?.v4 === "bento");
check("v4Shape list_red -> list_red", adaptToV4({ ...three, v4Shape: { kind: "list_red" } })?.v4 === "list_red");
check("v4Shape bar_chart (수치 없음) -> 무시, columns", adaptToV4({ ...three, v4Shape: { kind: "bar_chart" } })?.v4 === "columns");
check("v4Shape 모르는 값 -> 무시", adaptToV4({ ...three, v4Shape: { kind: "nope" } })?.v4 === "columns" && adaptToV4({ ...three, v4Shape: "bento" })?.v4 === "columns");
const fan = { ...base, template: "explain_fanout", label: "02 · 가", title: "갈래", hub: "가", bullets: ["가", "나", "다"] };
check("v4Shape fanout left -> left", adaptToV4({ ...fan, v4Shape: { kind: "fanout", variant: "left" } })?.fanout?.variant === "left");
check("v4Shape fanout 틀린 변형 -> 규칙(top)", adaptToV4({ ...fan, v4Shape: { kind: "fanout", variant: "x" } })?.fanout?.variant === "top");
const flow = { ...base, template: "explain_flow", label: "01 · 가", title: "흐름", bullets: ["가", "나"] };
check("v4Shape timeline vertical -> vertical", adaptToV4({ ...flow, v4Shape: { kind: "timeline", variant: "vertical" } })?.timelineVariant === "vertical");
const tb2 = { ...base, template: "explain_table", label: "01 · 가", title: "표", bullets: ["가", "나"], columns: ["설명", "값"], texts: [["x", "10개"], ["y", "20개"]] };
check("v4Shape table (수치 표) -> table", adaptToV4({ ...tb2, v4Shape: { kind: "table" } })?.v4 === "table" && adaptToV4(tb2)?.v4 === "bar_chart");
// 20. 도넛 (합계 100%): v4Shape 가 없으면 도넛, 도넛 전에 저장된 모양(막대·목록·표)은 그대로
const dn = { ...base, template: "explain_lines", label: "01 · 가", title: "비율", bullets: ["대본 작성 45%", "음성 만들기 35%", "화면 다듬기 20%"] };
const dnV = adaptToV4(dn);
check("도넛: 합계 100% -> donut_chart (캡션·값·단위)", dnV?.v4 === "donut_chart" && eqJ(dnV?.donuts, [{ label: "대본 작성", value: 45, unit: "%" }, { label: "음성 만들기", value: 35, unit: "%" }, { label: "화면 다듬기", value: 20, unit: "%" }]));
check("도넛: v4Shape donut_chart -> donut_chart", adaptToV4({ ...dn, v4Shape: { kind: "donut_chart" } })?.v4 === "donut_chart");
check("도넛: 저장된 bar_chart -> 막대 그대로", adaptToV4({ ...dn, v4Shape: { kind: "bar_chart" } })?.v4 === "bar_chart" && adaptToV4({ ...dn, v4Shape: { kind: "bar_chart" } })?.bars?.length === 3);
check("도넛: 저장된 columns -> columns 그대로", adaptToV4({ ...dn, v4Shape: { kind: "columns" } })?.v4 === "columns");
const half = { ...dn, bullets: ["온라인 수업 50%", "오프라인 실습 50%"] };
check("도넛: 50/50 -> donut_chart, 저장된 list_red -> list_red", adaptToV4(half)?.v4 === "donut_chart" && adaptToV4({ ...half, v4Shape: { kind: "list_red" } })?.v4 === "list_red");
check("도넛: v4Shape donut_chart 인데 조건이 아니면 무시 (막대)", adaptToV4({ ...dn, bullets: ["만족도 개선 60%", "시간 단축 30%", "재사용률 20%"], v4Shape: { kind: "donut_chart" } })?.v4 === "bar_chart");
const tbD = { ...base, template: "explain_table", label: "01 · 가", title: "표", bullets: ["온라인 학습", "오프라인 실습"], columns: ["설명", "비중"], texts: [["집에서", "65%"], ["교실에서", "35%"]] };
const tbDV = adaptToV4(tbD);
check("도넛: 표 합계 100% -> donut_chart (설명 칸은 note)", tbDV?.v4 === "donut_chart" && tbDV?.donuts?.[0]?.note === "집에서" && tbDV?.donuts?.[1]?.value === 35);
check("도넛: 표 저장된 table·bar_chart -> 그대로", adaptToV4({ ...tbD, v4Shape: { kind: "table" } })?.v4 === "table" && adaptToV4({ ...tbD, v4Shape: { kind: "bar_chart" } })?.v4 === "bar_chart");

// 17. 움직임 (motion.ts): 글은 말하는 시각에, 큐가 없으면 예전처럼, 촘촘하면 간격, 끝 직전은 당김. 프레임·큐로만 정한다.
const mo = await import(resolve(here, "../src/v4/motion.ts"));
const cue = (t, target) => ({ t, target, action: "highlight" });
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// 도넛 가운데 숫자 (donutCenter): 큐 프레임에 주인이 바뀌고, 처음은 조각 그리기와 함께, 다시 강조되면 그 큐에서 0부터
const dc = [cue(0.8, "e1"), cue(2.0, "e2"), cue(3.2, "e3"), cue(4.0, "e1")];
const dst = [24, 60, 96];
check("donut: 첫 큐 전에는 주인 없음 (합계)", eq(mo.donutCenter(23, dc, dst), { idx: -1, from: 0 }) && eq(mo.donutCenter(200, [], dst), { idx: -1, from: 0 }));
check("donut: 큐 프레임에 바로 바뀜 (f60 -> e2, 60부터)", eq(mo.donutCenter(59, dc, dst), { idx: 0, from: dst[0] }) && eq(mo.donutCenter(60, dc, dst), { idx: 1, from: 60 }));
check("donut: 조각이 늦게 그려지면 조각 시작부터", eq(mo.donutCenter(40, [cue(1.0, "e1")], [36]), { idx: 0, from: 36 }));
check("donut: 다시 강조되면 그 큐에서 다시 (f120 -> e1, 120부터)", eq(mo.donutCenter(130, dc, dst), { idx: 0, from: 120 }));
check("motion: 큐 없으면 예전 시각 (10, 16, 22)", eq(mo.appearStarts(3, [], 6), [10, 16, 22]));
check("motion: 큐 시각에 (1.0·2.2·3.4초 -> 30·66·102)", eq(mo.appearStarts(3, [cue(1.0, "e1"), cue(2.2, "e2"), cue(3.4, "e3")], 6), [30, 66, 102]));
check("motion: 촘촘한 큐는 8프레임 간격", eq(mo.appearStarts(2, [cue(1.0, "e1"), cue(1.05, "e2")], 6), [30, 38]));
check("motion: 자리표시보다 먼저 나오지 않음 (0초 큐 -> 10)", eq(mo.appearStarts(1, [cue(0, "e1")], 6), [10]));
check("motion: preview 는 처음에 차례로", eq(mo.appearStarts(3, [cue(1.0, "e1"), cue(2.2, "e2"), cue(3.4, "e3")], 6, true), [10, 16, 22]));
check("motion: 끝 직전 큐는 끝나기 전에 다 보이게 (5초 장면, 4.9초 큐 -> 120)", eq(mo.appearStarts(1, [cue(4.9, "e1")], 5), [120]));
check("motion: 같은 항목의 큐가 여럿이면 첫 시각", eq(mo.appearStarts(1, [cue(2.0, "e1"), cue(3.0, "e1")], 6), [60]));
const st = [30, 66, 102];
check("motion: 진행선 처음 0, 마지막 항목 뒤 1", mo.lineReach(0, st) === 0 && mo.lineReach(102 + mo.MOTION.lineDraw, st) === 1);
check("motion: 진행선은 둘째 항목 때 절반까지", Math.abs(mo.lineReach(66 + mo.MOTION.lineDraw, st) - 0.5) < 1e-9);
check("motion: 글 나타나기 0 -> 1", mo.revealAt(29, 30) === 0 && mo.revealAt(30 + mo.MOTION.reveal.frames, 30) === 1);
let mono = true;
for (let f = 0; f < 200; f += 1) if (mo.lineReach(f + 1, st) < mo.lineReach(f, st)) mono = false;
check("motion: 진행선은 줄어들지 않는다", mono);

if (failed > 0) {
  console.error(`\n${failed} failed`);
  process.exit(1);
}
console.log("\nall passed");
