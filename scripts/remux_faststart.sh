#!/usr/bin/env bash
# 이미 만든 영상(mp4)을 faststart 로 다시 포장해 "새 파일"로 만든다. 원본은 읽기만 하고 덮어쓰지 않는다.
#   -c copy: 화면·소리를 다시 인코딩하지 않는다 (몇 초 안에 끝나고 화질·크기는 그대로)
#   -movflags +faststart: 재생 위치 색인(moov)을 파일 앞으로 옮겨 탐색이 빨라진다
#
# 사용법 (직접 실행):
#   scripts/remux_faststart.sh <영상.mp4> [<영상2.mp4> ...]
#   예) scripts/remux_faststart.sh tmp/jobs/<작업id>/video/3_lecture/lecture_1.mp4
#   결과: 원본 옆에 lecture_1.faststart.mp4 가 생긴다 (이미 있으면 건너뛴다).
#   확인한 뒤 바꾸고 싶으면 원본을 직접 백업하고 새 파일로 교체한다 (이 스크립트는 교체하지 않는다).
#
# ffmpeg 는 PATH 의 ffmpeg, 없으면 renderer 의 `npx remotion ffmpeg` 를 쓴다.
set -euo pipefail

if [ "$#" -eq 0 ]; then
  sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
run_ffmpeg() {
  if command -v ffmpeg >/dev/null 2>&1; then
    ffmpeg "$@"
  else
    (cd "$ROOT/renderer" && npx remotion ffmpeg "$@")
  fi
}

for src in "$@"; do
  case "$src" in /*) abs="$src" ;; *) abs="$PWD/$src" ;; esac
  if [ ! -f "$abs" ]; then echo "없음: $src" >&2; continue; fi
  out="${abs%.mp4}.faststart.mp4"
  if [ -e "$out" ]; then echo "건너뜀 (이미 있음): $out"; continue; fi
  tmp="$out.part"
  if run_ffmpeg -y -loglevel error -i "$abs" -c copy -movflags +faststart -f mp4 "$tmp"; then
    mv "$tmp" "$out"
    echo "만듦: $out"
  else
    rm -f "$tmp"
    echo "실패: $src" >&2
  fi
done
