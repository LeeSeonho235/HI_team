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
const lineMod = await import(resolve(here, "../src/v4/lineLayout.ts"));
const { boldEm } = await import(resolve(here, "../src/v4/fit.ts"));
const lineFit = (points, subject) => {
  const problems = lineMod.lineLayoutProblems(lineMod.lineLayout(points, { subject, em: boldEm }));
  return problems.length === 0 ? { ok: true } : { ok: false, problems };
};
const fitOf = (v) => {
  switch (v.v4) {
    case "line_chart": return lineFit(v.points, Boolean(v.lineSubject));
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
// (라) 색: 색 값(#RRGGBB)은 tokens.ts 에만, blur 광원·그라데이션 금지 (mp4 x264 에서 동심원·사선 계단 무늬가 보였다, 2026-12-04. 강조 카드도 단색, 2026-12-22)
for (const f of readdirSync(srcDir).filter((x) => /\.tsx?$/.test(x) && x !== "tokens.ts")) {
  const bad = readFileSync(resolve(srcDir, f), "utf8")
    .split("\n")
    .map((line, i) => [i + 1, line])
    .filter(([, line]) => !/^\s*(\/\/|\{\/\*|\*)/.test(line) && (/#[0-9A-Fa-f]{6}\b/.test(line) || /blur\(/.test(line) || /bgGradient\(|cardGradient\(|linear-gradient/.test(line)));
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
  ...(v.points ?? []).flatMap((x) => [x.label, x.num, x.unit]), // 꺾은선: 화면 숫자는 lineNum 으로 천 단위 쉼표만 더한다 (23번)
  v.lineSubject,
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


// 21. 머리글·색·큰 숫자 (2026-12-22 디자인 개선)
const { V4_ACCENTS } = await import(resolve(here, "../src/v4/tokens.ts"));
const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => p - q); return (y + 0.05) / (x + 0.05); };
for (const [id, a] of Object.entries(V4_ACCENTS)) {
  check(`색 ${id}: 강조 칸 흰 글자 4.5:1 이상`, contrast(V4.white, a.main) >= 4.5, contrast(V4.white, a.main).toFixed(2));
  check(`색 ${id}: 회색 바탕 라벨(강조색) 4.5:1 이상`, contrast(a.main, V4.bg) >= 4.5, contrast(a.main, V4.bg).toFixed(2));
  check(`색 ${id}: tint 위 보조 글(subOnBg) 4.5:1 이상`, contrast(V4.subOnBg, a.tint) >= 4.5, contrast(V4.subOnBg, a.tint).toFixed(2));
}
check("색: 흰 판 위 보조 글(sub) 4.5:1 이상", contrast(V4.sub, V4.white) >= 4.5);
check("색: 회색 바탕 위 보조 글(subOnBg) 4.5:1 이상", contrast(V4.subOnBg, V4.bg) >= 4.5);
// 갈래 위 묶음 이름 알약: 회색 바탕 위에 accent.end 를 HUB_FILL_OPACITY 만큼 겹친 바탕, 글자는 V4.text
const fanSrc = readFileSync(resolve(srcDir, "FanoutV4.tsx"), "utf8");
const hubOp = Number(fanSrc.match(/HUB_FILL_OPACITY = ([\d.]+)/)?.[1]);
const over = (top, under, a) => "#" + [1, 3, 5].map((i) => Math.round(parseInt(top.slice(i, i + 2), 16) * a + parseInt(under.slice(i, i + 2), 16) * (1 - a)).toString(16).padStart(2, "0")).join("");
check("갈래 알약: 바탕 세기 값을 읽음", hubOp > 0 && hubOp < 1, String(hubOp));
for (const [id, a] of Object.entries(V4_ACCENTS)) {
  const fill = over(a.end, V4.bg, hubOp);
  check(`색 ${id}: 갈래 알약 글자(V4.text) 4.5:1 이상`, contrast(V4.text, fill) >= 4.5, contrast(V4.text, fill).toFixed(2));
}
// 머리글: 라벨 32 Bold(본문 최소 이상) + 간격 16 뒤 제목. 두 줄 제목도 본문 시작(contentTop)과 24px 이상 떨어진다.
const titleTop = V4.headerTop + V4.headerLabelLineH + V4.headerGap;
check("머리글: 라벨 글자 본문 최소 이상", V4.headerLabel >= V4.minBody);
check("머리글: 한 줄 제목 92/112", tb.V4_TITLE.one.size === 92 && tb.V4_TITLE.one.lineH === 112 && titleTop + 112 + 24 <= V4.contentTop);
check("머리글: 두 줄 제목과 본문 사이 24px 이상", tb.V4_TITLE.two.every((s) => titleTop + 2 * s.lineH + 24 <= V4.contentTop), `제목 시작 ${titleTop}`);
check("머리글: 짧은 제목 92, 긴 제목 두 줄 80", tb.v4TitleStep("한도는 세 가지예요").size === 92 && eqJ(tb.v4TitleStep("기업 도입 후 팀 단위로 늘어나는 제작 한도와 조정 방법"), { size: 80, lineH: 96, lines: 2, ok: true }));
// 서버 계약을 통과한 제목(60px·1600px 한 줄)은 모두 머리글 두 줄 안에 들어간다 (샘플 전부)
for (const name of files) {
  const props = JSON.parse(readFileSync(resolve(fixDir, `${name}.json`), "utf8"));
  if (typeof props.title === "string" && tb.titleFits(props.title)) check(`v4_adapter/${name}: 제목이 머리글에 들어감`, tb.v4TitleStep(props.title).ok === true);
}
// 큰 숫자 (fit.ts): 추정 폭은 Pretendard Bold 실측 이상, 큰 수는 칸에 맞춰 줄어든다
const fit = await import(resolve(here, "../src/v4/fit.ts"));
const MEASURED_BOLD = { "0": 0.66, "1": 0.469, "4": 0.657, ",": 0.287, ".": 0.282, "%": 0.96, W: 0.999, 가: 0.864 };
check("fit: 숫자·쉼표·마침표·% 밖은 textBudget charEm 과 같음", Array.from("가힣 AW!:;'\"()[]-/·\u00a0℃㎞Zz").every((ch) => fit.boldEm(ch) === tb.charEm(ch)));
check("fit: 추정 폭이 Bold 실측 이상", Object.entries(MEASURED_BOLD).every(([ch, w]) => fit.boldEm(ch) >= w));
const unitOf = (s) => Math.max(36, Math.min(64, Math.round(s * 0.27)));
const f12 = fit.fitNumber("12", "장면", 664, { max: 240, min: 96, unitOf, gap: 16 });
const fBig = fit.fitNumber("1,250,000", "원", 664, { max: 240, min: 96, unitOf, gap: 16 });
check("fit: 짧은 수는 최대 크기 (12장면 240)", f12.size === 240 && f12.ok);
check("fit: 큰 수는 칸에 맞춰 줄임 (1,250,000원)", fBig.ok && fBig.size < 240 && fBig.width <= 664, JSON.stringify(fBig));
check("fit: 가장 작은 크기에서도 넘치면 ok false", fit.fitNumber("1,250,000,000,000", "원", 300, { max: 120, min: 96, unitOf, gap: 16 }).ok === false);
const same = fit.fitNumbersSame([{ num: "180", unit: "분" }, { num: "1,250,000", unit: "분" }], 360, { max: 84, min: 48, unitOf: () => 36, gap: 6 });
check("fit: 여러 수는 같은 크기, 가장 긴 수가 들어가는 크기", same.ok && same.width <= 360 && same.size < 84, JSON.stringify(same));

// 22. 생동감·색 (2026-12-22): 줄 형태 강조 띠, 카드 커지기, 체크 그리기, 아이콘, 표지 점, 보조색. 프레임·큐로만 정한다.
const { iconBgOf, mixHex } = await import(resolve(here, "../src/v4/tokens.ts"));
const M = mo.MOTION;
const R = (i) => ({ x: 8, y: 20 + i * 120, w: 1664, h: 112 }); // 한 줄 120px 간격의 줄들
const near = (a, b, e = 1e-6) => a && b && ["x", "y", "w", "h"].every((k) => Math.abs(a[k] - b[k]) < e);
const bc = [cue(1.0, "e1"), cue(2.0, "e2"), cue(3.0, "e4"), cue(3.2, "e1"), cue(4.0, "e1"), cue(4.5, "e9")];
check("띠: 첫 큐 전에는 없음, 큐가 없으면 없음", mo.bandAt(29, bc, 4, R) === null && mo.bandAt(300, [], 4, R) === null);
check("띠: 첫 항목은 제자리에서 왼쪽부터 펼쳐짐", (() => { const a = mo.bandAt(30, bc, 4, R), b = mo.bandAt(34, bc, 4, R), c = mo.bandAt(30 + M.band.wipe, bc, 4, R); return a.w === 0 && b.x === 8 && b.y === 20 && b.h === 112 && b.w > 0 && b.w < 1664 && near(c, R(0)); })());
check("띠: 큐 프레임에 움직이기 시작 (강조 시작 시각 그대로)", near(mo.bandAt(60, bc, 4, R), R(0)) && mo.bandAt(61, bc, 4, R).y > R(0).y);
check("띠: 이웃 줄 이동은 10~14프레임 안에 끝남", (() => { const f = mo.bandSlideFrames(R(0), R(1)); return f >= M.band.slideMin && f <= M.band.slideMax && near(mo.bandAt(60 + f, bc, 4, R), R(1)) && !near(mo.bandAt(60 + f - 1, bc, 4, R), R(1)); })());
check("띠: 먼 거리(건너뛰기)는 더 길게, 최대 14", mo.bandSlideFrames(R(1), R(3)) > mo.bandSlideFrames(R(0), R(1)) && mo.bandSlideFrames(R(0), { x: 900, y: 600, w: 300, h: 100 }) === M.band.slideMax);
check("띠: 이동 중 다음 큐가 오면 지금 자리에서 이어서 (끊김 없음)", (() => { const at = 96; const before = mo.bandAt(at, bc.slice(0, 3), 4, R); return near(mo.bandAt(at, bc, 4, R), before) && mo.bandAt(at + 1, bc, 4, R).y < before.y; })());
check("띠: 뒤로 가기(e4 -> e1)도 같은 식으로 도착", near(mo.bandAt(119, bc, 4, R), R(0)));
check("띠: 같은 항목이 다시 오면 그 자리, 모르는 항목은 무시", near(mo.bandAt(125, bc, 4, R), R(0)) && near(mo.bandAt(200, bc, 4, R), R(0)));
let smooth = true;
for (let f = 30; f < 200; f += 1) { const a = mo.bandAt(f, bc, 4, R), b = mo.bandAt(f + 1, bc, 4, R); if (a && b && Math.abs(a.y - b.y) > 0.31 * 360) smooth = false; }
check("띠: 한 프레임에 크게 건너뛰지 않음", smooth);
check("띠: 시작 전·끝난 뒤 같은 입력이면 같은 값 (결정적)", eq(mo.bandAt(77, bc, 4, R), mo.bandAt(77, bc, 4, R)));
// 카드: 1.02배까지, 한쪽으로 커지는 폭 10px 이하 -> 가장 좁은 카드 사이(갈래 왼쪽 세로 22px)에서도 떠오르기 6px 를 더해 겹치지 않는다
check("카드: 보통 카드는 1.02배", Math.abs(mo.cardScale(1, 818) - 1.02) < 1e-9 && mo.cardScale(0, 818) === 1);
check("카드: 넓은 카드는 한쪽 10px 까지만", Math.abs((mo.cardScale(1, 1560) - 1) * 1560 / 2 - M.card.maxGrowPx) < 1e-9);
check("카드: 옆 카드와 겹치지 않음 (커지기 + 떠오르기 < 가장 좁은 간격 22)", M.card.maxGrowPx + M.card.lift < 22 && 2 * M.card.maxGrowPx < V4.gap);
// 체크 표: 왼쪽 칸부터 차례로, 한 줄 20프레임 안
const rowDone = (cols) => { for (let f = 0; f <= 40; f += 1) if (Array.from({ length: cols }, (_, j) => mo.checkDrawAt(100 + f, 100, j, cols)).every((d) => d === 1)) return f; return 99; };
check("체크: 줄이 나타나는 프레임에 0에서 시작", mo.checkDrawAt(100, 100, 0, 4) === 0 && mo.checkDrawAt(99, 100, 0, 4) === 0);
check("체크: 왼쪽 칸이 먼저", mo.checkDrawAt(104, 100, 0, 4) > mo.checkDrawAt(104, 100, 1, 4) && mo.checkDrawAt(104, 100, 1, 4) >= mo.checkDrawAt(104, 100, 2, 4));
check("체크: 한 줄 전체 20프레임 이내 (2~6열)", [2, 3, 4, 5, 6].every((c) => rowDone(c) <= M.checkDraw.rowMax), [2, 3, 4, 5, 6].map(rowDone).join(","));
check("아이콘: 0.9배에서 1배로", mo.iconInScale(50, 50) === M.iconIn.from && mo.iconInScale(50 + M.iconIn.frames, 50) === 1 && M.iconIn.from === 0.9);
// 표지 점: 초당 2~3도, 장면 내내 천천히 (최대 maxDeg), 줄어들지 않는다
let orbitOk = true;
for (let f = 0; f < 30 * 120; f += 1) { const d = mo.orbitSweep(f + 30) - mo.orbitSweep(f); if (d < 0 || d > 3 + 1e-9 || mo.orbitSweep(f) > M.orbit.maxDeg) orbitOk = false; }
check("표지 점: 0에서 시작, 초당 2~3도, 최대값을 넘지 않음", mo.orbitSweep(0) === 0 && Math.abs(mo.orbitSweep(30) - 2.5) < 1e-9 && orbitOk);
// 표지 점이 제목·자막 쪽으로 가지 않음: 점의 왼쪽 끝이 큰 원 왼쪽 끝(글 오른쪽 + 48 이상, decoScale) 보다 오른쪽, 아래 끝은 자막 띠(968) 위, 화면 안
const coverSrc = readFileSync(resolve(srcDir, "Cover.tsx"), "utf8");
const num = (k) => Number(coverSrc.match(new RegExp(`${k}: (-?[\\d.]+)`))?.[1]);
const D = { right: num("right"), cy: num("cy"), orbitR: num("orbitR"), discR: num("discR"), minScale: num("minScale") };
const dots = [...coverSrc.matchAll(/\{ angle: (-?\d+), r: (\d+), tone/g)].map((m) => ({ angle: Number(m[1]), r: Number(m[2]) }));
check("표지 점: 장식 값을 읽음", dots.length === 2 && Object.values(D).every((v) => Number.isFinite(v)), JSON.stringify({ D, dots }));
const coverBad = [];
for (const sc of [D.minScale, 0.85, 1]) {
  const cx = D.right - D.orbitR * sc;
  for (let deg = 0; deg <= M.orbit.maxDeg; deg += 1) for (const d of dots) {
    const a = ((d.angle - deg) * Math.PI) / 180, r = d.r * sc;
    const x = cx + D.orbitR * sc * Math.cos(a), y = D.cy + D.orbitR * sc * Math.sin(a);
    if (x - r < cx - D.discR * sc - 1e-6 || y + r > 914 || y - r < 0 || x + r > 1920) coverBad.push(`s${sc} ${d.angle}-${deg}`);
  }
}
check("표지 점: 큰 원 왼쪽 끝보다 오른쪽, 자막 띠 위, 화면 안 (돌아가는 내내)", coverBad.length === 0, coverBad.slice(0, 6).join(" "));
// 보조색·명암비 (다섯 테마)
for (const [id, a] of Object.entries(V4_ACCENTS)) {
  const onA = (rgba) => mixHex("#FFFFFF", a.main, Number(rgba.match(/,\s*([\d.]+)\)$/)[1]));
  check(`색 ${id}: 강조 안 보조 글(onAccentSub) 4.5:1 이상`, contrast(onA(V4.onAccentSub), a.main) >= 4.5, contrast(onA(V4.onAccentSub), a.main).toFixed(2));
  check(`색 ${id}: 강조 안 엑스·줄표(onAccentMark) 3:1 이상`, contrast(onA(V4.onAccentMark), a.main) >= 3, contrast(onA(V4.onAccentMark), a.main).toFixed(2));
  check(`색 ${id}: 큰 숫자·카드 번호(강조색) 흰 판 4.5:1 이상`, contrast(a.main, V4.white) >= 4.5, contrast(a.main, V4.white).toFixed(2));
  check(`색 ${id}: 아이콘 바탕(end 20%) 위 아이콘 선 3:1 이상`, contrast(a.main, iconBgOf(a)) >= 3, `${iconBgOf(a)} ${contrast(a.main, iconBgOf(a)).toFixed(2)}`);
  check(`색 ${id}: 아이콘 바탕이 tint 보다 색이 진함`, lum(iconBgOf(a)) < lum(a.tint), `${iconBgOf(a)} vs ${a.tint}`);
}

// 22-2. 큰 숫자 띠: 왼쪽 큰 칸 <-> 오른쪽 칸은 가로질러 날지 않는다 (앞 띠는 제자리에서 오른쪽으로 접히고, 새 띠는 제자리에서 왼쪽부터 펼쳐짐)
const BR = (i) => (i === 0 ? { x: 8, y: 8, w: 760, h: 484 } : { x: 776, y: 8 + (i - 1) * 246, w: 896, h: 238 });
const BG = (i) => (i === 0 ? 0 : 1);
const bnc = [cue(1.0, "e1"), cue(2.0, "e2"), cue(3.0, "e3"), cue(4.0, "e1")];
const crossOk = (() => {
  for (let f = 60; f <= 60 + M.band.cross; f += 1) {
    const ps = mo.bandsAt(f, bnc, 3, BR, BG);
    const inL = ps.every((r) => (r.x >= 8 - 1e-6 && r.x + r.w <= 768 + 1e-6) || (r.x >= 776 - 1e-6 && r.x + r.w <= 1672 + 1e-6));
    const outP = ps.find((r) => r.x + r.w > 767 && r.x + r.w < 769 && r.y === 8 && r.h === 484); // 왼쪽 칸 오른쪽 끝에 붙은 채 줄어듦
    const inP = ps[ps.length - 1];
    if (!inL || (f < 60 + M.band.cross && f > 60 && !outP) || inP.x !== 776 || inP.y !== 8) return false;
  }
  return true;
})();
check("큰 숫자 띠: 왼쪽 -> 오른쪽은 제자리에서 접히고 펼쳐짐 (가로지르지 않음)", crossOk);
check("큰 숫자 띠: 바뀐 뒤에는 새 칸 띠 하나", (() => { const ps = mo.bandsAt(60 + M.band.cross, bnc, 3, BR, BG); return ps.length === 1 && near(ps[0], BR(1)); })());
check("큰 숫자 띠: 오른쪽 칸끼리는 미끄러짐", (() => { const ps = mo.bandsAt(92, bnc, 3, BR, BG); return ps.length === 1 && ps[0].x === 776 && ps[0].y > BR(1).y && ps[0].y < BR(2).y; })());
check("큰 숫자 띠: 오른쪽 -> 왼쪽도 같은 식 (새 띠는 왼쪽 칸 왼쪽 끝부터)", (() => { const ps = mo.bandsAt(125, bnc, 3, BR, BG); const inP = ps[ps.length - 1]; return ps.length === 2 && inP.x === 8 && inP.w > 0 && inP.w < 760 && ps[0].x > 776; })());
check("큰 숫자 띠: 묶음이 하나면 예전 띠와 같음", eq(mo.bandsAt(77, bc, 4, R), [mo.bandAt(77, bc, 4, R)]) && mo.bandsAt(10, bc, 4, R).length === 0);
// 카드 채우기: 큐 프레임에 왼쪽부터 채워지기 시작, 앞 카드는 같은 프레임에 왼쪽부터 빠짐, 10~12프레임
const fc = [cue(1.0, "e1"), cue(2.0, "e2"), cue(2.0 + 5 / 30, "e3"), cue(4.0, "e3")];
const fa = (f) => mo.fillAt(f, fc, 3);
check("카드 채우기: 첫 큐 전·큐 없음은 빈 칸", eq(fa(29), [{ l: 0, r: 0 }, { l: 0, r: 0 }, { l: 0, r: 0 }]) && eq(mo.fillAt(200, [], 2), [{ l: 0, r: 0 }, { l: 0, r: 0 }]));
check("카드 채우기: 10~12프레임에 왼쪽부터 다 채워짐", M.card.fill >= 10 && M.card.fill <= 12 && fa(30 + 4)[0].l === 0 && fa(34)[0].r > 0 && fa(34)[0].r < 1 && eq(fa(30 + M.card.fill)[0], { l: 0, r: 1 }));
check("카드 채우기: 다음 큐 프레임에 앞 카드가 왼쪽부터 빠지기 시작", eq(fa(60)[0], { l: 0, r: 1 }) && fa(63)[0].l > 0 && fa(63)[0].r === 1 && fa(63)[1].l === 0 && fa(63)[1].r > 0);
check("카드 채우기: 채우는 중에 다음 큐가 오면 그 자리에서 빠짐 (건너뜀 없음)", (() => { const a = fa(65)[1]; const b = fa(66)[1]; return a.r > 0 && a.r < 1 && b.r === a.r && b.l > 0; })());
check("카드 채우기: 같은 항목이 다시 오면 그대로", eq(fa(125), [{ l: 0, r: 0 }, { l: 0, r: 0 }, { l: 0, r: 1 }]));
const { barSoftOf } = await import(resolve(here, "../src/v4/tokens.ts"));
for (const [id, a] of Object.entries(V4_ACCENTS)) {
  check(`색 ${id}: 강조되지 않은 막대(end 40%)는 end 보다 옅음`, lum(barSoftOf(a)) > lum(a.end) && contrast(barSoftOf(a), V4.white) < contrast(a.end, V4.white), `${barSoftOf(a)} ${contrast(barSoftOf(a), V4.white).toFixed(2)}`);
}

// 23. 꺾은선 그래프 (line_chart): 시기별 수치 (server/media/v4_shape.py 와 같은 규칙, 모양 사례는 18번 shared 표)
const LP = (labels, nums, unit) => labels.map((label, i) => ({ label, value: Number(nums[i].replace(/,/g, "")), num: nums[i], unit }));
const Q4 = ["1분기", "2분기", "3분기", "4분기"];
const ln = { ...base, template: "explain_lines", label: "02 · 분기별", title: "추이", bullets: ["1분기 문의 12건", "2분기 문의 18건", "3분기 문의 15건", "4분기 문의 31건"] };
const lnV = adaptToV4(ln);
check("꺾은선: 시기별 수치 -> line_chart (시기·값·원문 숫자·단위)", lnV?.v4 === "line_chart" && eqJ(lnV?.points, LP(Q4, ["12", "18", "15", "31"], "건")), JSON.stringify(lnV?.points));
check("꺾은선: 공통 대상 글(문의)이 제목·라벨에 없으면 판에 표시", lnV?.lineSubject === "문의");
check("꺾은선: 대상 글이 제목이나 라벨에 있으면 표시하지 않음 (띄어쓰기 무시)", adaptToV4({ ...ln, title: "문의가 늘었어요" })?.lineSubject === undefined && adaptToV4({ ...ln, label: "02 · 분기별 문의" })?.lineSubject === undefined && adaptToV4({ ...ln, bullets: ln.bullets.map((b) => b.replace("문의", "고객 문의")), title: "고객문의 추이" })?.lineSubject === undefined);
check("꺾은선: 대상 글이 없으면 표시 없음", (() => { const v = adaptToV4({ ...ln, bullets: ["1분기 12건", "2분기 18건", "3분기 15건"] }); return v?.v4 === "line_chart" && v?.lineSubject === undefined; })());
check("꺾은선: 1,250,000·소수는 원문 숫자 그대로", (() => {
  const a = adaptToV4({ ...ln, bullets: ["2022년 매출 1,250,000원", "2023년 매출 1,480,000원", "2024년 매출 1,320,000원"] });
  const b = adaptToV4({ ...ln, bullets: ["1주차 2.5시간", "2주차 3.8시간", "3주차 3.1시간"] });
  return a?.v4 === "line_chart" && eqJ(a.points.map((p) => [p.num, p.value]), [["1,250,000", 1250000], ["1,480,000", 1480000], ["1,320,000", 1320000]]) && a.lineSubject === "매출"
    && b?.v4 === "line_chart" && eqJ(b.points.map((p) => [p.num, p.value, p.unit]), [["2.5", 2.5, "시간"], ["3.8", 3.8, "시간"], ["3.1", 3.1, "시간"]]);
})());
check("꺾은선: 띄어 쓴 '1분기 12건'은 꺾은선, 붙여 쓴 '1분기12건'은 아님", lnV?.v4 === "line_chart" && adaptToV4({ ...ln, bullets: ["1분기12건", "2분기18건", "3분기15건"] })?.v4 !== "line_chart");
check("꺾은선: 날짜(1월 10일·2월 12일·3월 15일)는 아님", adaptToV4({ ...ln, bullets: ["1월 10일", "2월 12일", "3월 15일"] })?.v4 !== "line_chart" && adaptToV4({ ...ln, bullets: ["1월 2주", "2월 3주", "3월 1주"] })?.v4 !== "line_chart");
check("꺾은선: 단위가 단계면 아님 (1주차 3단계)", adaptToV4({ ...ln, bullets: ["1주차 3단계", "2주차 4단계", "3주차 5단계"] })?.v4 !== "line_chart");
check("꺾은선: 2개짜리·5개짜리는 아님", adaptToV4({ ...ln, bullets: ["1분기 12건", "2분기 18건"] })?.v4 === "list_red" && adaptToV4({ ...ln, bullets: ["1월 1건", "2월 2건", "3월 3건", "4월 4건", "5월 5건"] })?.v4 !== "line_chart");
// (예전 수치 읽기가 "1분기 30%"는 수치로 읽지 않아 도넛 조건이 아니다 -> 꺾은선. "1월 30%"는 도넛 조건)
check("꺾은선: 합계 100%면 도넛 먼저 (v4Shape line_chart 여도)", adaptToV4({ ...ln, bullets: ["1월 30%", "2월 30%", "3월 40%"] })?.v4 === "donut_chart" && adaptToV4({ ...ln, bullets: ["1월 30%", "2월 30%", "3월 40%"], v4Shape: { kind: "line_chart" } })?.v4 === "donut_chart");
check("꺾은선: v4Shape line_chart -> line_chart", adaptToV4({ ...ln, v4Shape: { kind: "line_chart" } })?.v4 === "line_chart");
// 분기("1분기 12건")는 예전 수치 읽기로 막대가 안 되고(그래서 bento·columns), 월("1월 120명")은 막대였다
const lnMonth = { ...ln, bullets: ["1월 120명", "2월 150명", "3월 180명"] };
check("꺾은선: 꺾은선 전에 저장된 bar_chart·bento·columns·list_red 는 그대로", ["bento", "columns", "list_red"].every((k) => adaptToV4({ ...ln, v4Shape: { kind: k } })?.v4 === k && adaptToV4({ ...lnMonth, v4Shape: { kind: k } })?.v4 === k) && adaptToV4(lnMonth)?.v4 === "line_chart" && adaptToV4({ ...lnMonth, v4Shape: { kind: "bar_chart" } })?.v4 === "bar_chart" && adaptToV4({ ...lnMonth, v4Shape: { kind: "bar_chart" } })?.bars?.length === 3);
const noLine = [three, { ...ln, bullets: ["가 12건", "나 18건", "다 15건"] }, { ...ln, bullets: ["1월 10일", "2월 12일", "3월 15일"] }, { ...ln, bullets: ["1주차 3단계", "2주차 4단계", "3주차 5단계"] }];
check("꺾은선: v4Shape line_chart 인데 그릴 수 없으면 무시 (예전 규칙과 같음)", adaptToV4({ ...three, v4Shape: { kind: "line_chart" } })?.v4 === "columns" && noLine.every((x) => { const v = adaptToV4({ ...x, v4Shape: { kind: "line_chart" } })?.v4; return v !== "line_chart" && v === adaptToV4(x)?.v4; }));
const tl = { ...base, template: "explain_table", label: "03 · 가입", title: "추이", bullets: ["1월", "2월", "3월"], columns: ["구분", "인원"], texts: [["신규 가입", "120명"], ["신규 가입", "150명"], ["신규 가입", "180명"]] };
const tlV = adaptToV4(tl);
check("꺾은선 표: 행 이름이 시기 + 같은 설명 칸 -> line_chart (대상 글 = 설명 칸)", tlV?.v4 === "line_chart" && eqJ(tlV?.points, LP(["1월", "2월", "3월"], ["120", "150", "180"], "명")) && tlV?.lineSubject === "신규 가입", JSON.stringify(tlV));
check("꺾은선 표: 값 칸만 있으면 대상 글 = 값 열 이름", adaptToV4({ ...tl, columns: ["월", "신규 가입"], texts: [["120명"], ["150명"], ["180명"]] })?.lineSubject === "신규 가입");
check("꺾은선 표: 저장된 table·bar_chart 는 그대로", adaptToV4({ ...tl, v4Shape: { kind: "table" } })?.v4 === "table" && adaptToV4({ ...tl, v4Shape: { kind: "bar_chart" } })?.v4 === "bar_chart");
check("꺾은선 표: 설명 칸이 행마다 다르면 예전 규칙 (막대)", adaptToV4({ ...tl, texts: [["신규", "120명"], ["재가입", "150명"], ["신규", "180명"]] })?.v4 === "bar_chart");
check("꺾은선 표: 날짜 값(10일)은 아님", adaptToV4({ ...tl, columns: ["구분", "날짜"], texts: [["마감", "10일"], ["마감", "12일"], ["마감", "15일"]] })?.v4 !== "line_chart");

// 배치 (lineLayout.ts): 여러 모양의 값에서 숫자끼리·숫자와 선·점·판 가장자리가 겹치지 않는다 (같이 보일 수 있는 상태마다)
const SHAPES_N = {
  up: [10, 20, 30, 40], down: [40, 30, 20, 10], zig: [10, 40, 10, 40], zag: [40, 10, 40, 10], valley: [40, 10, 12, 40], peak: [10, 40, 38, 10],
  steep: [1, 1000, 2, 999], flat: [100, 101, 102, 103], zero: [0, 5, 0, 10], tiny: [1, 2, 3, 4],
};
const NUMS = {
  "건": (v) => String(v),
  "원(긴 숫자)": (v) => (1250000 + v * 1000).toLocaleString("en-US"),
  "원(쉼표 없는 긴 숫자)": (v) => String(1250000 + v * 1000),
  "시간(소수)": (v) => (v / 10).toFixed(1),
  "%": (v) => String(v),
  "만원": (v) => String(v * 100),
};
const UNIT_OF = { "건": "건", "원(긴 숫자)": "원", "원(쉼표 없는 긴 숫자)": "원", "시간(소수)": "시간", "%": "%", "만원": "만원" };
const LABELS = { 4: [["1분기", "2분기", "3분기", "4분기"], ["2021년", "2022년", "2023년", "2024년"], ["10주차", "11주차", "12주차", "13주차"]], 3: [["1월", "2월", "3월"], ["2022년도", "2023년도", "2024년도"], ["98일차", "99일차", "100일차"]] };
const layoutBad = [];
let layoutRuns = 0;
for (const [shape, vals4] of Object.entries(SHAPES_N)) for (const n of [3, 4]) for (const labels of LABELS[n]) for (const [kind, numOf] of Object.entries(NUMS)) for (const subject of [false, true]) {
  const vals = n === 3 ? vals4.slice(0, 3) : vals4;
  if (new Set(vals).size < 2) continue;
  const pts = vals.map((v, i) => { const num = numOf(v); return { label: labels[i], value: Number(num.replace(/,/g, "")), num, unit: UNIT_OF[kind] }; });
  const probs = lineMod.lineLayoutProblems(lineMod.lineLayout(pts, { subject, em: boldEm }));
  layoutRuns += 1;
  if (probs.length) layoutBad.push(`${shape} n${n} ${labels[0]} ${kind} ${subject ? "대상글" : ""}: ${probs[0]}`);
}
check(`꺾은선 배치: ${layoutRuns}가지 (오르내림·꺾임·급경사·0·긴 숫자·소수·대상 글) 겹침·판 밖 없음`, layoutBad.length === 0, layoutBad.slice(0, 5).join(" | "));
const Lsub = lineMod.lineLayout(LP(Q4, ["12", "18", "15", "31"], "건"), { subject: true, em: boldEm });
const Lnone = lineMod.lineLayout(LP(Q4, ["12", "18", "15", "31"], "건"), { subject: false, em: boldEm });
check("꺾은선 배치: 대상 글이 있으면 그래프 높이를 줄이고 숫자는 대상 글 아래", Lsub.topY > Lnone.topY && Lsub.topLimit >= lineMod.LINE.subject.top + lineMod.LINE.subject.lineH && Math.min(...Lsub.labels.map((l) => l.big.bottom - l.big.size)) >= Lsub.topLimit);
check("꺾은선 배치: 세로축 0부터 (값 0 = 바닥선, 가장 큰 값 = topY)", (() => { const L = lineMod.lineLayout(LP(["1월", "2월", "3월"], ["0", "5", "10"], "건"), { subject: false, em: boldEm }); return L.ys[0] === lineMod.LINE.baseY && L.ys[2] === L.topY && Math.abs(L.ys[1] - (L.topY + lineMod.LINE.baseY) / 2) < 1e-9; })());
check("꺾은선 배치: 숫자 크기는 본문 최소 이상", (() => { const { num } = lineMod.LINE; return num.small.min >= MIN_BODY && num.big.min >= MIN_BODY && lineMod.smallUnitOf(num.small.min) >= MIN_BODY && lineMod.bigUnitOf(num.big.min) >= MIN_BODY && lineMod.LINE.pill.font >= MIN_BODY && lineMod.LINE.subject.size >= MIN_BODY; })());
check("꺾은선 숫자: 4자리 이상만 천 단위 쉼표, 원문 쉼표·소수는 그대로", ["1250000", "1,250,000", "1250.5", "999", "12", "3.5", "10000"].map(lineMod.lineNum).join(" ") === "1,250,000 1,250,000 1,250.5 999 12 3.5 10,000");

// 움직임 (motion.ts lineTimes): 선 -> 점과 숫자 함께 -> 숫자 세기, 항목 시작부터 20프레임 안. 장면 끝 직전 항목도 끝나기 전에 다 보인다.
const LM = M.line;
check("꺾은선 움직임: 선 + 숫자 세기 20프레임 이하", LM.draw + LM.count <= 20 && LM.dot <= LM.count);
const lineTimingBad = [];
const timingCases = [
  { n: 4, cues: [cue(0.8, "e1"), cue(2.0, "e2"), cue(3.2, "e3"), cue(4.4, "e4")], dur: 6 },
  { n: 4, cues: [cue(1.0, "e1"), cue(1.0, "e2"), cue(1.05, "e3"), cue(1.1, "e4")], dur: 6 }, // 촘촘한 큐
  { n: 4, cues: [cue(4.5, "e1"), cue(4.6, "e2"), cue(4.7, "e3"), cue(4.9, "e4")], dur: 5 }, // 장면 끝 직전
  { n: 3, cues: [cue(0.5, "e1"), cue(2.9, "e2"), cue(2.95, "e3")], dur: 3 },
  { n: 3, cues: [], dur: 5 }, // 큐 없음 (자리표시 10·16·22)
  { n: 4, cues: [], dur: 4 },
  { n: 4, cues: [cue(0.8, "e1"), cue(2.0, "e2"), cue(3.2, "e3"), cue(4.0, "e1")], dur: 6 }, // e4 큐 없음
];
for (const tc of timingCases) {
  const starts = mo.appearStarts(tc.n, tc.cues, tc.dur);
  const ts = mo.lineTimes(starts, tc.dur);
  const end = Math.floor(tc.dur * 30) - M.exitFrames;
  ts.forEach((t, i) => {
    const tag = `${tc.n}개 ${tc.dur}초 [${tc.cues.map((c) => c.t).join(",")}] ${i + 1}번`;
    if (t.at + LM.count > end) lineTimingBad.push(`${tag}: 숫자 세기가 퇴장 전에 안 끝남 (at ${t.at}, end ${end})`);
    if (i > 0 && t.from !== Math.max(starts[i], ts[i - 1].at)) lineTimingBad.push(`${tag}: 앞 점에 닿기 전에 시작 (from ${t.from})`);
    if (i === 0 && (t.from !== starts[0] || t.at !== starts[0])) lineTimingBad.push(`${tag}: 첫 점은 시작 시각에 바로`);
    if (t.at - t.from > LM.draw) lineTimingBad.push(`${tag}: 선이 ${LM.draw}프레임보다 김`);
    if (mo.lineDrawAt(t.at, t) !== 1 || mo.lineDotAt(t.at - 1, t) !== 0 || mo.lineDotAt(t.at + LM.dot, t) !== 1 || mo.lineCountAt(t.at - 1, t) !== 0 || mo.lineCountAt(t.at + LM.count, t) !== 1) lineTimingBad.push(`${tag}: 선이 닿을 때 점·숫자가 함께 시작하지 않음`);
    if (i > 0 && t.from === starts[i] && t.at + LM.count - starts[i] > 20) lineTimingBad.push(`${tag}: 시작부터 20프레임 넘음`);
  });
}
check("꺾은선 움직임: 선이 앞 점에서 이어지고, 닿을 때 점·숫자가 함께, 퇴장 전에 다 보임", lineTimingBad.length === 0, lineTimingBad.slice(0, 4).join(" | "));
check("꺾은선 움직임: 큐 간격이 8프레임 이상이면 모든 항목이 시작부터 20프레임 안", (() => {
  const ts = mo.lineTimes([24, 60, 96, 132], 6);
  return ts.every((t, i) => t.at + LM.count - [24, 60, 96, 132][i] <= 20) && eq(mo.lineTimes([30, 38, 46, 54], 6).map((t) => t.at + LM.count - t.from), [12, 20, 20, 20]);
})());
let lineMono = true;
for (const t of mo.lineTimes([24, 60, 96, 132], 6)) for (let f = 0; f < 200; f += 1) if (mo.lineDrawAt(f + 1, t) < mo.lineDrawAt(f, t) || mo.lineDotAt(f + 1, t) < mo.lineDotAt(f, t) || mo.lineCountAt(f + 1, t) < mo.lineCountAt(f, t)) lineMono = false;
check("꺾은선 움직임: 선·점·숫자는 되돌아가지 않음 (튕김 없음)", lineMono);

// 색 (tokens.ts V4_LINE): 선은 흰 판·아래 면(tint) 위에서 3:1 이상 (그래픽 요소 기준)
const { V4_LINE, resolveV4Line } = await import(resolve(here, "../src/v4/tokens.ts"));
for (const [id, a] of Object.entries(V4_ACCENTS)) {
  const c = V4_LINE[id];
  check(`색 ${id}: 꺾은선 선 흰 판·tint 위 3:1 이상`, Boolean(c) && contrast(c, V4.white) >= 3 && contrast(c, a.tint) >= 3, c ? `${c} ${contrast(c, V4.white).toFixed(2)} / ${contrast(c, a.tint).toFixed(2)}` : "없음");
}
check("색: 모르는 테마의 꺾은선 색은 lg_red", resolveV4Line("nope") === V4_LINE.lg_red && resolveV4Line(undefined) === V4_LINE.lg_red);

if (failed > 0) {
  console.error(`\n${failed} failed`);
  process.exit(1);
}
console.log("\nall passed");
