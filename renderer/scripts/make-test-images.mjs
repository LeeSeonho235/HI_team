// 시험용 그림(우리가 생성한 단색 도형 png)을 public/images/fixture_*.png 로 만든다. 외부 이미지·저작물은 쓰지 않는다.
// 사용: pnpm make-images [출력 폴더]   (기본 public/images, 결과는 git 에서 제외: .gitignore)
//       예) pnpm make-images ../samples/media   (samples/templates_example.json 이 읽는 그림)
import { deflateSync } from "node:zlib";
import { mkdirSync, writeFileSync } from "node:fs";

const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
const crc32 = (buf) => {
  let c = 0xffffffff;
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
};
const chunk = (type, data) => {
  const body = Buffer.concat([Buffer.from(type), data]);
  const out = Buffer.alloc(8 + data.length + 4);
  out.writeUInt32BE(data.length, 0);
  body.copy(out, 4);
  out.writeUInt32BE(crc32(body), 8 + data.length);
  return out;
};
const png = (w, h, px) => {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr.set([8, 2, 0, 0, 0], 8); // 8bit RGB
  const raw = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 3 + 1)] = 0;
    for (let x = 0; x < w; x++) raw.set(px(x, y), y * (w * 3 + 1) + 1 + x * 3);
  }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
};

const BG = [232, 236, 241], BURGUNDY = [128, 0, 32], BLUE = [40, 90, 170], GREEN = [40, 140, 90], GRAY = [90, 90, 90];
const rect = (x, y, x0, y0, x1, y1) => x >= x0 && x < x1 && y >= y0 && y < y1;
const disc = (x, y, cx, cy, r) => (x - cx) ** 2 + (y - cy) ** 2 <= r * r;

const images = {
  // 일반 비율 (3:2)
  "fixture_landscape.png": [1200, 800, (x, y) => (rect(x, y, 80, 80, 520, 420) ? BURGUNDY : disc(x, y, 840, 330, 200) ? BLUE : rect(x, y, 80, 560, 1120, 700) ? GREEN : BG)],
  // 가로로 긴 다이어그램 (약 4.7:1, ch8 6번 같은 모양)
  "fixture_wide.png": [1716, 362, (x, y) => (rect(x, y, 40, 60, 360, 300) ? BURGUNDY : rect(x, y, 700, 60, 1020, 300) ? BLUE : rect(x, y, 1360, 60, 1680, 300) ? GREEN : rect(x, y, 360, 170, 700, 190) || rect(x, y, 1020, 170, 1360, 190) ? GRAY : BG)],
  // ch8 6번과 같은 크기(858x181)의 작은 가로 그림: 확대 상한(2배)에서 흐려지는지 눈으로 볼 때 쓴다
  "fixture_wide_small.png": [858, 181, (x, y) => (rect(x, y, 20, 30, 180, 150) ? BURGUNDY : rect(x, y, 350, 30, 510, 150) ? BLUE : rect(x, y, 680, 30, 840, 150) ? GREEN : rect(x, y, 180, 85, 350, 95) || rect(x, y, 510, 85, 680, 95) ? GRAY : BG)],
  // 세로로 긴 그림 (2:3)
  "fixture_portrait.png": [600, 900, (x, y) => (disc(x, y, 300, 260, 180) ? BURGUNDY : rect(x, y, 120, 520, 480, 640) ? BLUE : rect(x, y, 120, 700, 480, 820) ? GREEN : BG)],
};

const outDir = process.argv[2] ?? "public/images";
mkdirSync(outDir, { recursive: true });
for (const [name, [w, h, px]] of Object.entries(images)) {
  writeFileSync(`${outDir}/${name}`, png(w, h, px));
  console.log(`${outDir}/${name} (${w}x${h})`);
}
