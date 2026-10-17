// 테스트용 wav 생성 (440Hz 사인파, 16-bit mono 44.1kHz). 사용: node scripts/make-test-wav.mjs [seconds] [outPath]
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

const seconds = Number(process.argv[2] ?? 3);
const out = process.argv[3] ?? "public/audio/test.wav";
const rate = 44100;
const n = Math.round(seconds * rate);
const buf = Buffer.alloc(44 + n * 2);
buf.write("RIFF", 0);
buf.writeUInt32LE(36 + n * 2, 4);
buf.write("WAVEfmt ", 8);
buf.writeUInt32LE(16, 16);
buf.writeUInt16LE(1, 20);
buf.writeUInt16LE(1, 22);
buf.writeUInt32LE(rate, 24);
buf.writeUInt32LE(rate * 2, 28);
buf.writeUInt16LE(2, 32);
buf.writeUInt16LE(16, 34);
buf.write("data", 36);
buf.writeUInt32LE(n * 2, 40);
for (let i = 0; i < n; i++) {
  buf.writeInt16LE(Math.round(Math.sin((2 * Math.PI * 440 * i) / rate) * 0.1 * 32767), 44 + i * 2);
}
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, buf);
console.log(`wrote ${out} (${seconds}s)`);
