// 설명형 템플릿 아이콘 허용 목록(src/icons/catalog.json)의 이름만 Lucide 원본에서 뽑아 src/icons/lucide.ts 를 만든다.
// lucide.ts 는 손으로 고치지 않는다: 목록을 바꾸려면 catalog.json 을 고치고 이 스크립트를 다시 돌린다.
//
// 원본 받기 (npm 의존성으로 넣지 않는다. package.json, lockfile 은 그대로):
//   mkdir -p /tmp/lucide && cd /tmp/lucide && npm pack lucide-static@1.54.0 && tar xzf lucide-static-1.54.0.tgz
//   -> /tmp/lucide/package/{package.json, icon-nodes.json}
// 실행 (renderer 폴더에서):
//   node scripts/extract-lucide.mjs /tmp/lucide/package
//
// 다음 중 하나라도 맞지 않으면 아무것도 쓰지 않고 종료 코드 1로 끝난다:
//   원본 버전이 1.54.0 이 아님, 목록의 이름이 원본에 없음, 허용 밖 태그(path circle rect line polyline ellipse 만 허용),
//   목록 안 이름 중복, 첫 PR 의 45개 이름이 목록에서 빠짐(기존 fixture 프레임이 바뀌면 안 된다).
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const VERSION = "1.54.0";
const TAGS = new Set(["path", "circle", "rect", "line", "polyline", "ellipse"]);
const FIRST_45 = `info triangle-alert circle-check circle-x lightbulb target list-checks puzzle
book-open graduation-cap message-circle mail bell user users
smartphone monitor server database cloud globe wifi lock key shield-check
settings code terminal file-text folder search link plug
send download upload arrow-right-left refresh-cw clock calendar
map-pin credit-card cloud-sun shopping-cart chart-column`.split(/\s+/);

const here = dirname(fileURLToPath(import.meta.url));
const iconsDir = join(here, "..", "src", "icons");
const fail = (msg) => {
  console.error(`extract-lucide: ${msg}`);
  process.exit(1);
};

const pkgDir = process.argv[2];
if (!pkgDir) fail("사용: node scripts/extract-lucide.mjs <lucide-static 패키지 폴더>");
const version = JSON.parse(readFileSync(join(pkgDir, "package.json"), "utf-8")).version;
if (version !== VERSION) fail(`원본 버전 ${version} (필요: ${VERSION})`);
const nodes = JSON.parse(readFileSync(join(pkgDir, "icon-nodes.json"), "utf-8"));
const catalog = JSON.parse(readFileSync(join(iconsDir, "catalog.json"), "utf-8"));
const names = catalog.icons.map((i) => i.name);

const dups = names.filter((n, i) => names.indexOf(n) !== i);
if (dups.length) fail(`목록 안 이름 중복: ${dups.join(", ")}`);
const lost = FIRST_45.filter((n) => !names.includes(n));
if (lost.length) fail(`기존 45개 중 목록에서 빠진 이름: ${lost.join(", ")}`);
const missing = names.filter((n) => !Object.prototype.hasOwnProperty.call(nodes, n));
if (missing.length) fail(`lucide-static@${VERSION} 에 없는 이름: ${missing.join(", ")}`);
const badTags = names.flatMap((n) => nodes[n].filter(([tag]) => !TAGS.has(tag)).map(([tag]) => `${n}(${tag})`));
if (badTags.length) fail(`허용 밖 태그: ${badTags.join(", ")}`);

// 한 아이콘 = 한 줄. 속성 순서는 원본 그대로, React 용 key 속성은 뺀다.
const node = ([tag, attrs]) =>
  `[${JSON.stringify(tag)}, {${Object.entries(attrs)
    .filter(([k]) => k !== "key")
    .map(([k, v]) => `${JSON.stringify(k)}: ${JSON.stringify(v)}`)
    .join(", ")}}]`;
const lines = names.map((n) => `  ${JSON.stringify(n)}: [${nodes[n].map(node).join(", ")}],`);

const out = `// Lucide 아이콘 허용 목록 (설명형 템플릿용 ${names.length}개, 분야와 뜻은 ./catalog.json). 원본: lucide-static@${VERSION} (npm) 의 icon-nodes.json, ISC License
// (일부 아이콘은 Feather 에서 온 MIT) — 원문: ./LUCIDE-LICENSE.txt, 출처 기록: assets/LICENSES.md.
// 24x24 격자, fill none, stroke currentColor, 선 끝 둥글게. 손으로 고치지 않는다: scripts/extract-lucide.mjs 가
// catalog.json 의 이름만 같은 버전의 icon-nodes.json 에서 뽑아 다시 만든다 (태그는 path, circle, rect, line, polyline, ellipse 만 허용).
export type IconTag = "path" | "circle" | "rect" | "line" | "polyline" | "ellipse";
export type IconNode = [IconTag, Record<string, string>][];

export const ICONS = {
${lines.join("\n")}
} as const satisfies Record<string, IconNode>;

export type IconName = keyof typeof ICONS;
`;
writeFileSync(join(iconsDir, "lucide.ts"), out);
console.log(`extract-lucide: ${names.length}개 -> src/icons/lucide.ts`);
