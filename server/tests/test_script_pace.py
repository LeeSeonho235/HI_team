"""설명형 대본 끊어 읽기 규칙 (script.md 끝 rules:explain_pace, script_gen.pace_violations). 위반은 soft 기록만."""

import json
from pathlib import Path

from pipeline import script_gen as sg


def test_pace_violations():
    real = ("좋은 비밀번호를 만들 때 가장 먼저 기억할 것은 {{e1}}길이예요. "
            "영문 대문자, 소문자, 숫자, 특수문자 중에서 세 가지 이상을 섞으면 훨씬 안전해요.")
    kinds = [(v.kind, v.detail) for v in sg.pace_violations(real)]
    assert kinds == [("run_too_long", {"sentence": 1, "chars": 31, "max": 30}),
                     ("comma_list", {"sentence": 2, "items": 4, "max": 3})]
    assert all(v.soft for v in sg.pace_violations(real))
    ok = "대문자와 소문자, 그리고 숫자와 특수문자를 섞어요. 하나, 둘, 셋이면 돼요."
    assert sg.pace_violations(ok) == []


def test_pace_rule_only_in_explainer_prompts():
    rule = sg._load_prompt_sections()["rules:explain_pace"].splitlines()[0].strip()
    ex = sg.validate_slides({"scenes": [json.loads((Path(sg.PROMPT_PATH).parents[2] / "samples" / "explainer_example.json")
                                                   .read_text(encoding="utf-8"))["scenes"][0]]})[0]
    assert rule in sg.build_prompts(ex)[0]
    tb = sg.validate_slides({"scenes": [{"section": "S", "title": "제목", "bullets": ["하나"], "template": "title_bullets",
                                         "source_text": "", "role": "body", "target_chars": 200}]})[0]
    assert rule not in sg.build_prompts(tb)[0]
    text = sg.PROMPT_PATH.read_text(encoding="utf-8")
    assert text.index("<!-- rules:explain_pace -->") > text.index("<!-- guide:recap -->")  # 끝에 추가
