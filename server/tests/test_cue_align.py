"""강조 마커를 그 항목을 실제로 말하는 곳으로 옮기기 (media.cue_align, script_gen 연결). 실제 호출 없음."""

import json
import socket
import urllib.request

import pytest

from media.cue_align import align_markers, target_words
from media.cues import parse_markers
from pipeline import script_gen as sg


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def moved(script, targets):
    if isinstance(targets, list):  # 목록이면 e1, e2, … 순서의 항목 글
        targets = {f"e{i}": t for i, t in enumerate(targets, start=1)}
    out, moves = align_markers(script, targets)
    assert parse_markers(out).clean_text == parse_markers(script).clean_text  # 음성 글자는 그대로
    return out, [(m.marker, m.from_index, m.to_index) for m in moves]


def test_marker_moves_to_the_word_said_later_in_the_same_sentence():
    out, moves = moved("{{e1}}첫 번째로 살펴볼 것은 빠른 배송입니다.", ["빠른 배송"])
    assert out == "첫 번째로 살펴볼 것은 {{e1}}빠른 배송입니다." and moves == [("e1", 0, 13)]


def test_marker_moves_back_within_its_sentence():
    out, _ = moved("결제가 쉬워야 {{e1}}고객이 돌아옵니다.", ["쉬운 결제"])
    assert out == "{{e1}}결제가 쉬워야 고객이 돌아옵니다."


def test_marker_moves_forward_into_the_next_sentence_before_the_next_marker():
    out, _ = moved("{{e1}}먼저 하나를 볼게요. 빠른 배송이 핵심이에요. {{e2}}쉬운 결제도 있어요.", ["빠른 배송", "쉬운 결제"])
    assert out == "먼저 하나를 볼게요. {{e1}}빠른 배송이 핵심이에요. {{e2}}쉬운 결제도 있어요."


def test_marker_does_not_jump_back_to_an_earlier_sentence():
    """도입 문장의 미리 보기 나열로 강조가 몰리지 않는다."""
    script = "오늘은 배송과 결제를 봅니다. {{e1}}먼저 첫째 내용이에요. {{e2}}다음 둘째 내용이에요."
    out, moves = moved(script, ["배송", "결제"])
    assert out == script and moves == []


def test_shared_word_does_not_pull_the_next_marker_back():
    out, _ = moved("{{e1}}고객 정의부터 해요. 그다음 {{e2}}모아 둔 고객 의견을 봐요.", ["고객 정의", "고객 의견"])
    assert out == "{{e1}}고객 정의부터 해요. 그다음 모아 둔 {{e2}}고객 의견을 봐요."


def test_picture_marker_and_unknown_words_are_left_alone():
    script = "{{e1}}이 그림을 같이 볼게요. 화면 오른쪽에 {{e2}}설명이 있어요."
    out, moves = moved(script, [None, "전혀 없는 말"])
    assert out == script and moves == []


def test_words_drop_trailing_particles():
    assert target_words("배송을 빠르게, 결제는") == ["배송", "빠르게", "결제"]


def test_mismatched_marker_count_is_left_alone():
    script = "{{e1}}하나와 둘을 봐요."
    assert align_markers(script, {"e1": "하나", "e2": "둘"}) == (script, [])
    assert align_markers("{{e1}}하나와 {{e3}}둘을 봐요.", {"e1": "하나", "e2": "둘"}) == ("{{e1}}하나와 {{e3}}둘을 봐요.", [])  # 집합이 다르면 그대로


def test_reordered_markers_find_their_own_item_by_id():
    """순서를 바꾼 대본(e2 를 먼저 말함): 각 마커가 자기 항목(id)의 말로 옮겨 간다. 대본 속 마커 차례는 그대로."""
    script = "{{e2}}먼저 결제를 보면 쉬운 결제가 중요해요. {{e1}}다음은 배송인데 빠른 배송이 핵심이에요."
    out, moves = moved(script, {"e1": "빠른 배송", "e2": "쉬운 결제"})
    assert out == "먼저 결제를 보면 {{e2}}쉬운 결제가 중요해요. 다음은 배송인데 {{e1}}빠른 배송이 핵심이에요."
    assert [m[0] for m in moves] == ["e2", "e1"]
    assert [m.id for m in parse_markers(out).markers] == ["e2", "e1"]


# ---------------------------------------------------------------- script_gen 연결


class FakeLLM:
    def __init__(self, *responses):
        self.responses = list(responses)

    def generate_json(self, system, prompt, schema, images=None):
        return schema(script=self.responses.pop(0))


def run(tmp_path, scenes, *responses):
    scenes = [{**sc, "target_chars": len(parse_markers(r).clean_text)} for sc, r in zip(scenes, responses, strict=False)]  # 분량 검사 통과 (씬마다 첫 응답 기준)
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    result = sg.run_script_gen(src, tmp_path / "o", llm=FakeLLM(*responses), model_label="fake", say=lambda s: None)
    return result, json.loads((tmp_path / "o" / "scenes.json").read_text(encoding="utf-8"))["scenes"]


SCENE = {"section": "S", "title": "세 가지 장점", "bullets": ["빠른 배송", "쉬운 결제"], "source_text": "원문.", "role": "body",
         "target_chars": 60}  # fmt: skip


def test_script_gen_moves_markers_and_records_them(tmp_path):
    script = "{{e1}}첫째로 고객이 좋아하는 건 빠른 배송이에요. {{e2}}둘째는 결제 과정이 쉽다는 점이에요."
    result, scenes = run(tmp_path, [SCENE], script)
    assert scenes[0]["script"] == "첫째로 고객이 좋아하는 건 {{e1}}빠른 배송이에요. 둘째는 {{e2}}결제 과정이 쉽다는 점이에요."
    assert result["scenes"][0]["cue_moves"] == [{"marker": "e1", "from": 0, "to": 15}, {"marker": "e2", "from": 25, "to": 29}]
    assert result["scenes"][0]["clean_chars"] == len(parse_markers(script).clean_text)


def test_script_gen_without_moves_has_no_key(tmp_path):
    script = "먼저 {{e1}}빠른 배송이 고객을 기쁘게 해요. 그리고 {{e2}}쉬운 결제가 다시 오게 만들어요."
    result, scenes = run(tmp_path, [SCENE], script)
    assert scenes[0]["script"] == script and "cue_moves" not in result["scenes"][0]


def test_cue_targets_use_marks_and_skip_the_picture():
    assert sg.cue_targets({"bullets": ["가나다라", "마바"], "marks": ["다라", None]}) == ["다라", "마바"]
    assert sg.cue_targets({"bullets": ["캡션"], "image": {"path": "media/a.png"}}) == [None, "캡션"]


def test_marker_warning_fixed_by_moving_is_not_reported(tmp_path):
    """마커 뒤 낱말 빠짐(띄어쓰기만 남음)은 재요청 뒤에도 남으면 경고지만, 마커를 낱말 앞으로 옮겨 고쳐지면 경고하지 않는다."""
    script = "{{e1}}빠른 배송이 고객을 기쁘게 해요. 고객은 쉬운 결제를 {{e2}} 좋아해요."
    result, scenes = run(tmp_path, [SCENE], script, script)  # 1차, 재요청 모두 같은 대본
    assert scenes[0]["script"] == "{{e1}}빠른 배송이 고객을 기쁘게 해요. 고객은 {{e2}}쉬운 결제를  좋아해요."  # 글자는 그대로 (빈칸 두 칸 유지)
    assert "marker_warnings" not in result["scenes"][0] and result["scenes"][0]["cue_moves"]
