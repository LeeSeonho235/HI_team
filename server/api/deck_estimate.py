"""PPT 화면의 예상 영상 길이 (POST /api/deck-estimate). 외부 호출 0회, 파이프라인 코드는 고치지 않고 불러 쓰기만 한다.

영상 만들기의 앞 두 단계를 임시 폴더에서 미리 돌려 장면별 목표 글자 수(target_chars)를 얻는다:
  1) pipeline.import_.import_pptx (slide_images=False: LibreOffice 로 슬라이드 그림을 그리지 않는다)
  2) pipeline.slides_to_scenes.convert_deck (Chooser(dry=True): AI 없이 규칙만)
대본은 장면마다 이 글자 수에 맞춰 쓰이므로(±10%), 슬라이드에 글이 많고 적음보다 장면 구성(표지·그림만·구분·나뉘는 슬라이드·건너뜀)이
길이를 정한다. 초 = 글자 x 글자당 음성 시간(진짜 0.135초, 가짜 0.18초) + 장면 여백 0.8초. deck_to_video.build_estimate 와 같은 셈법.
슬라이드 그림을 그리지 않으므로 표·도형 슬라이드의 장면 구성이 실제 실행과 조금 다를 수 있다 (어림값).
"""

import json
import math
from pathlib import Path

from pipeline.deck_to_video import MOCK_SEC_PER_CHAR, REAL_SEC_PER_CHAR
from pipeline.import_ import import_pptx
from pipeline.scene import PADDING_SEC
from pipeline.slides_to_scenes import Chooser, convert_deck


def scene_targets(pptx: Path, work_dir: Path, style: str) -> list[int]:
    """장면별 목표 글자 수 (영상 만들기와 같은 규칙, AI·그림 없이)."""
    slides_json = import_pptx(pptx, work_dir, slide_images=False, say=lambda *_: None)
    data = json.loads(Path(slides_json).read_text(encoding="utf-8"))
    _, scenes = convert_deck(data, Chooser(dry=True), Path(slides_json).parent, style)
    return [int(sc["target_chars"]) for sc in scenes]


def seconds_of(targets: list[int], tts_mode: str) -> float:
    per_char = REAL_SEC_PER_CHAR if tts_mode == "real" else MOCK_SEC_PER_CHAR
    return sum(c * per_char + PADDING_SEC for c in targets)


def to_minutes(seconds: float) -> int:
    """반올림, 최소 1분."""
    return max(1, math.floor(seconds / 60 + 0.5))


def estimate_minutes(pptx: Path, work_dir: Path, *, tts_mode: str, style: str) -> int:
    return to_minutes(seconds_of(scene_targets(pptx, work_dir, style), tts_mode))
