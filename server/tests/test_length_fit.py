"""length_fit: 고른 분량의 110% 를 넘으면 긴 장면만 줄여 다시 쓰고, 그래도 넘치면 멈춘다."""

import json

import pytest

from media.cues import parse_markers
from pipeline import length_fit as lf
from pipeline.deck_to_video import DeckError

GOOD = "먼저 {{e1}}빠른 배송이 고객을 기쁘게 해요. 그리고 {{e2}}쉬운 결제가 다시 오게 만들어요."
LONG = GOOD + " 두 가지가 함께 있으면 고객은 다시 찾아오고 주변에도 널리 알려요. 그래서 둘 다 놓치면 안 돼요."
TARGET = len(parse_markers(GOOD).clean_text)
SCENE = {"section": "S", "title": "두 가지 장점", "bullets": ["빠른 배송", "쉬운 결제"], "source_text": "원문.", "role": "body",
         "template": "title_bullets", "target_chars": TARGET}  # fmt: skip


class FakeLLM:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        return schema(script=self.responses.pop(0))


def setup(tmp_path, scripts):
    d = tmp_path / "3_script"
    d.mkdir()
    out = [{"section": "S", "title": SCENE["title"], "bullets": SCENE["bullets"], "template": "title_bullets", "script": s} for s in scripts]
    rows = [{"scene_index": i, "clean_chars": len(parse_markers(s).clean_text), "llm_calls": 1} for i, s in enumerate(scripts)]
    warned = [i for i, s in enumerate(scripts) if s == LONG]
    for i in warned:
        rows[i]["length_warnings"] = [{"kind": "length_out_of_range"}]
    (d / "scenes.json").write_text(json.dumps({"scenes": out}, ensure_ascii=False), encoding="utf-8")
    (d / "result.json").write_text(json.dumps({"scenes": rows, "length_warning_scenes": warned}, ensure_ascii=False), encoding="utf-8")
    return d, [dict(SCENE) for _ in scripts]


def read(d, name):
    return json.loads((d / name).read_text(encoding="utf-8"))


@pytest.fixture
def small_cap(monkeypatch):
    """1분의 20% = 12초. GOOD 한 장면(약 8초)은 들어가고 LONG 한 장면(약 14초)은 넘친다."""
    monkeypatch.setattr(lf, "OVER_RATIO", 0.2)
    assert lf.scene_seconds(GOOD) < 12 < lf.scene_seconds(LONG)


def test_within_cap_changes_nothing(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [GOOD])
    llm = FakeLLM()
    info = lf.fit_to_minutes(d, scenes_in, 1, llm, say=lambda s: None)
    assert llm.calls == 0 and info["rewritten_scenes"] == [] and not info["over"]
    assert read(d, "scenes.json")["scenes"][0]["script"] == GOOD
    assert read(d, "result.json")["length_fit"] == info


def test_over_cap_rewrites_only_the_long_scene(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    llm = FakeLLM(GOOD)
    info = lf.fit_to_minutes(d, scenes_in, 1, llm, say=lambda s: None)
    assert llm.calls == 1 and info["rewritten_scenes"] == [0] and not info["over"]
    assert parse_markers(read(d, "scenes.json")["scenes"][0]["script"]).clean_text == parse_markers(GOOD).clean_text
    res = read(d, "result.json")
    row = res["scenes"][0]
    assert row["length_rewrite"] and row["llm_calls"] == 2 and "length_warnings" not in row and res["length_warning_scenes"] == []


def test_still_over_after_rewrite_stops(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    with pytest.raises(DeckError) as e:
        lf.fit_to_minutes(d, scenes_in, 1, FakeLLM(LONG), say=lambda s: None)  # 다시 써도 길다: 검사 불합격이라 그대로
    assert e.value.code == "too_long_for_minutes"
    assert read(d, "scenes.json")["scenes"][0]["script"] == LONG and read(d, "result.json")["length_fit"]["over"]


def test_mock_only_records(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    info = lf.fit_to_minutes(d, scenes_in, 1, None, say=lambda s: None)
    assert info["over"] and info["rewritten_scenes"] == []


def test_ten_minutes_of_body_scenes_fit():
    """10분 목차: 장면 24개(도입·정리 포함), 장면마다 180자면 진짜 음성으로 10분 근처 (110% 이내)."""
    from pipeline.outline import SCENE_SECONDS, budget
    from pipeline.outline_to_scenes import TARGET_CHARS

    b = budget(10)
    secs = (b.points + 2) * (TARGET_CHARS["body"] * lf.REAL_SEC_PER_CHAR + lf.PADDING_SEC)
    assert abs(secs - (b.points + 2) * SCENE_SECONDS) < 5 and 0.95 * 600 <= secs <= 600 * lf.OVER_RATIO
