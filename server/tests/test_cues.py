import pytest

from media.cues import CueMarkerError, compute_cues, parse_markers, script_hash
from providers.tts.mock import SEC_PER_CHAR, MockTTS

SCRIPT = "먼저 {{e1}}물리 계층부터 볼게요. {{e2}}데이터 링크는 {{e3}}그다음이에요."


def synth(text):
    return MockTTS().synthesize(text, voice_id="v", settings={})


def test_clean_text_has_no_markers():
    p = parse_markers(SCRIPT)
    assert "{{" not in p.clean_text and "}}" not in p.clean_text
    assert p.clean_text == "먼저 물리 계층부터 볼게요. 데이터 링크는 그다음이에요."


def test_char_index_matches_actual_position_korean():
    p = parse_markers(SCRIPT)
    got = {m.id: p.clean_text[m.char_index] for m in p.markers}
    assert got == {"e1": "물", "e2": "데", "e3": "그"}
    assert p.markers[0].char_index == len("먼저 ")


def test_whitespace_around_marker_is_preserved_and_indexed_after_removal():
    p = parse_markers("가나 {{e1}} 다라")
    assert p.clean_text == "가나  다라"
    assert p.markers[0].char_index == 3
    assert p.clean_text[3] == " "


def test_mock_tts_cues_monotonic():
    p = parse_markers(SCRIPT)
    r = compute_cues(p, synth(p.clean_text).char_timestamps)
    assert r.reason is None
    ts = [c["t"] for c in r.cues]
    assert ts == sorted(ts) and len(set(ts)) == len(ts) == 3
    expected = [round(m.char_index * SEC_PER_CHAR, 3) for m in p.markers]
    assert ts == expected
    assert r.cues[0] == {"t": ts[0], "target": "e1", "action": "highlight"}


def test_hash_same_when_only_marker_positions_differ():
    a = script_hash("먼저 {{e1}}물리 계층부터 {{e2}}볼게요.")
    b = script_hash("{{e1}}먼저 물리 계층부터 볼게요.{{e2}}")
    c = script_hash("먼저 물리 계층부터 볼게요.")
    assert a == b == c


def test_hash_differs_when_text_differs():
    assert script_hash("먼저 {{e1}}물리 계층") != script_hash("먼저 {{e1}}물리 계층도")


def test_duplicate_id_first_wins_with_warning():
    p = parse_markers("가{{e1}}나다{{e1}}라")
    assert [(m.id, m.char_index) for m in p.markers] == [("e1", 1)]
    assert p.clean_text == "가나다라"
    assert len(p.warnings) == 1 and "e1" in p.warnings[0]
    r = compute_cues(p, synth(p.clean_text).char_timestamps)
    assert len(r.cues) == 1 and r.warnings == p.warnings


@pytest.mark.parametrize(
    "bad",
    ["가{{x}}나", "가{{e}}나", "가{{ e1 }}나", "가{{E1}}나", "가{{}}나", "가{{e1나", "가e1}}나", "가{{e1}}나}}"],
)
def test_invalid_marker_raises(bad):
    with pytest.raises(CueMarkerError):
        parse_markers(bad)


def test_marker_at_end_uses_last_char_end():
    p = parse_markers("안녕하세요{{e1}}")
    assert p.markers[0].char_index == len(p.clean_text)
    ts = synth(p.clean_text).char_timestamps
    r = compute_cues(p, ts)
    assert r.cues == [{"t": round(ts[-1].end, 3), "target": "e1", "action": "highlight"}]


def test_none_timestamps_gives_empty_cues_with_reason():
    p = parse_markers(SCRIPT)
    r = compute_cues(p, None)
    assert r.cues == [] and r.reason


def test_no_markers_gives_empty_cues():
    p = parse_markers("마커 없는 글")
    r = compute_cues(p, synth(p.clean_text).char_timestamps)
    assert r.cues == [] and r.reason is None


def test_length_mismatch_gives_empty_cues():
    p = parse_markers(SCRIPT)
    r = compute_cues(p, synth("짧은글").char_timestamps)
    assert r.cues == [] and r.reason and r.warnings


def test_markers_up_to_e4_and_e10_work_with_any_count():
    p = parse_markers("{{e1}}가 {{e2}}나 {{e3}}다 {{e4}}라")
    assert [m.id for m in p.markers] == ["e1", "e2", "e3", "e4"]
    r = compute_cues(p, synth(p.clean_text).char_timestamps)
    assert [c["target"] for c in r.cues] == ["e1", "e2", "e3", "e4"] and r.reason is None
    assert [m.id for m in parse_markers("{{e10}}가").markers] == ["e10"]  # 형식은 e숫자 하나면 된다
    assert parse_markers("마커 없는 대본이에요.").markers == []
    assert compute_cues(parse_markers("마커 없는 대본이에요."), synth("마커 없는 대본이에요.").char_timestamps).cues == []
