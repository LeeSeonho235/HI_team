"""마무리(outro) 대본에 "다음 강의" 같은 이어짐 표현이 고정되지 않는지 본다 (단발 영상)."""
import re
from pathlib import Path

import pytest

from pipeline import script_gen as sg

SERVER = Path(__file__).resolve().parent.parent
# 시리즈가 이어진다는 뜻의 표현 (프롬프트에서는 "쓰지 않는다"는 금지 문장 안에서만 나올 수 있다)
SERIES = re.compile(r"다음 강의에서|다음 시간에|다음 영상에서|다음에 만나|또 만나")  # 구독은 프롬프트의 금지 문장에 나오므로 mock 에서만 따로 본다


def scene(role, **kw):
    base = {"section": "S", "title": "제목", "bullets": ["하나", "둘"], "source_text": "원문입니다.", "role": role, "target_chars": 200, "template": "title_bullets"}
    return sg.validate_slides({"scenes": [{**base, **kw}]})[0]


def test_outro_prompt_forbids_next_lecture_and_has_no_example_phrase():
    for guide in (None, "recap"):
        sc = scene("outro", **({"guide": guide} if guide else {}))
        system = sg.build_prompts(sc)[0]
        assert "다음 강의, 다음 영상, 다음 시간, 시리즈가 이어진다는 말" in system
        assert "후속 내용도 암시하지 않습니다" in system
        assert not SERIES.search(system), SERIES.search(system)
        assert "뵙겠습니다" not in system


@pytest.mark.parametrize("path", ["prompts/script.md", "prompts/judge.md", "prompts/scenes_from_outline.md"])
def test_prompt_files_have_no_series_phrases(path):
    assert not SERIES.search((SERVER / path).read_text(encoding="utf-8"))


@pytest.mark.parametrize("n_items", [1, 3])
@pytest.mark.parametrize("target", [90, 230])
def test_mock_outro_has_no_series_phrases(n_items, target):
    out = sg.template_script(scene("outro", target_chars=target, bullets=["가나다", "라마바", "사아자"][:n_items]))
    assert not SERIES.search(out) and "다음" not in out and "구독" not in out
