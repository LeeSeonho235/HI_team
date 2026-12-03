"""배치 버전 4 (v4 벤토 어댑터) 서버 계약 허용 검증. 기본값 LAYOUT_VERSION_DOC 은 3 그대로 유지하며 실제 API 호출 없음."""

import pytest

from media.templates import LAYOUT_VERSIONS, LAYOUT_VERSION_DOC
from pipeline.scene import validate_input
from pipeline.script_gen import build_prompts, validate_slides


def test_layout_version_4_is_registered_without_changing_default():
    assert 4 in LAYOUT_VERSIONS
    assert LAYOUT_VERSION_DOC == 3


@pytest.mark.parametrize(
    ("template", "extra", "bullets", "script"),
    [
        ("explain_lines", {}, ["첫째 문장이에요", "둘째 문장이에요", "셋째 문장이에요"], "{{e1}}첫째. {{e2}}둘째. {{e3}}셋째."),
        ("explain_flow", {}, ["자료 올리기", "대본 확인", "영상 생성"], "{{e1}}하나. {{e2}}둘. {{e3}}셋."),
        ("explain_contrast", {"labels": ["전", "후"]}, ["수작업으로 오래 걸려요", "자동으로 빨리 만들어요"], "{{e1}}전이에요. {{e2}}후예요."),
        ("explain_callout", {"badge": "핵심"}, ["바꾼 장면만 다시 그려요"], "{{e1}}바꾼 장면만 그려요."),
        ("explain_checklist", {}, ["항목 하나", "항목 둘", "항목 셋"], "{{e1}}하나. {{e2}}둘. {{e3}}셋."),
    ],
)
def test_validate_input_accepts_layout_version_4(template, extra, bullets, script):
    data = {"title": "제목", "template": template, "bullets": bullets, "script": script, "layout_version": 4, **extra}
    validate_input(data)


def test_script_gen_accepts_layout_version_4_and_keeps_prompt_identical():
    raw = {"section": "섹션", "title": "제목", "template": "explain_lines", "bullets": ["가나다", "라마바"], "role": "body", "target_chars": 120}
    base = validate_slides({"scenes": [raw]})[0]
    v4 = validate_slides({"scenes": [{**raw, "layout_version": 4}]})[0]
    assert v4["layout_version"] == 4
    assert build_prompts(base) == build_prompts(v4)
