"""ElevenLabs 수동 확인용 CLI. 실행하면 실제 API를 1회 호출한다 (캐시가 있으면 호출 안 함).

사용법 (저장소 루트에서):
    server/.venv/bin/python server/scripts/try_tts.py "안녕하세요. 테스트입니다." [--voice VOICE_ID]

PROVIDER_MODE 와 상관없이 호출한다. 직접 실행하는 것 자체가 명시적 요청이기 때문이다.
API 키는 출력하지 않는다.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import REPO_ROOT, get_settings  # noqa: E402
from media.cues import CueMarkerError, compute_cues, parse_markers  # noqa: E402
from providers.tts.elevenlabs import ElevenLabsTTS, TTSError  # noqa: E402

# 공식 문서(text-to-speech convert) 예제의 voice_id. 계정에서 못 쓰면 --voice 로 바꾼다.
DEFAULT_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"


def _insert_trial_markers(text: str) -> str:
    """큐 시험용: 글자 수 1/3, 2/3 지점에 임의 마커를 넣는다."""
    n = len(text)
    a, b = n // 3, 2 * n // 3
    return f"{text[:a]}{{{{e1}}}}{text[a:b]}{{{{e2}}}}{text[b:]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("text")
    ap.add_argument("--voice", default=DEFAULT_VOICE_ID)
    args = ap.parse_args()

    settings = get_settings()
    try:
        tts = ElevenLabsTTS(
            settings.elevenlabs_api_key,
            max_chars=settings.tts_max_chars,
            model_id=settings.elevenlabs_model_id,
            output_format=settings.elevenlabs_output_format,
        )
        result = tts.synthesize(args.text, args.voice, {})
    except TTSError as e:
        print(f"실패: {e}")
        return 1

    text = args.text
    out = REPO_ROOT / "tmp" / "try_tts.mp3"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(result.audio_bytes)

    print(f"글자 수: {len(text)}")
    est = " (추정: 타임스탬프 없음, 비트레이트 기반)" if tts.last_duration_estimated else ""
    print(f"오디오 길이: {result.duration_sec:.2f}초{est}")
    print(f"캐시 여부: {'캐시 사용 (호출 안 함)' if tts.last_cached else '실제 호출'}")
    print(f"비용(추정): ${result.cost_usd:.5f}")
    print(f"오디오 저장: {out}")

    stamps = result.char_timestamps
    print(f"타임스탬프 수신: {'예' if stamps else '아니오'}")
    if stamps:
        print("형식 (처음 3개):")
        for s in stamps[:3]:
            print(f"  char={s.char!r} start={s.start:.3f} end={s.end:.3f}")
        same = len(stamps) == len(text)
        print(f"alignment 글자 수 vs 보낸 글자 수: {'같음' if same else '다름'} ({len(stamps)} / {len(text)})")
        if not same:
            sent = list(text)
            got = [s.char for s in stamps]
            i = next(
                (k for k, (x, y) in enumerate(zip(sent, got)) if x != y),
                min(len(sent), len(got)),
            )
            lo = max(0, i - 3)
            print(f"  처음 어긋나는 위치: {i}")
            print(f"  보낸 글자: {''.join(sent[lo:i + 4])!r}")
            print(f"  받은 글자: {''.join(got[lo:i + 4])!r}")

    # 큐 시험: 임의 마커를 넣어 파이프라인과 같은 방식으로 계산
    try:
        parsed = parse_markers(_insert_trial_markers(text))
        # 시험 텍스트의 clean_text 는 원문과 같다. 이 응답의 타임스탬프로 큐 계산.
        cues = compute_cues(parsed, stamps)
        if cues.cues:
            print(f"큐 시험: 생성됨 {cues.cues}")
        else:
            print(f"큐 시험: 만들어지지 않음 — {cues.reason}")
        for w in cues.warnings:
            print(f"  경고: {w}")
    except CueMarkerError as e:
        print(f"큐 시험: 마커 오류 — {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
