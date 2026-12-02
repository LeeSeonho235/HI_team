"""발음 사전 (media/speech.py, media/pronunciation_ko.json): 음성 글자만 바꾸고 대본·큐 위치는 원래 글자 기준."""

import base64
import json
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
from pydantic import SecretStr

from media.cues import compute_cues, parse_markers
from media.speech import (
    DICTIONARY_PATH,
    PronunciationError,
    build_lexicon,
    check_dictionary,
    check_glossary,
    check_phrases,
    clean_char_times,
    load_dictionary,
    load_phrases,
    timing_record,
    to_speech,
    to_speech_index,
)
from pipeline import lecture, scene
from pipeline.lecture import preflight, run_lecture, speech_plan
from pipeline.scene import RenderError, run_scene
from providers.base import TTSResult
from providers.tts.elevenlabs import ElevenLabsTTS, cache_key, is_cached, request_body
from providers.tts.mock import SEC_PER_CHAR, MockTTS

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
WORDS = {"GET": "겟", "HTTP": "에이치티티피", "HTTPS": "에이치티티피에스", "JSON": "제이슨"}


def speech(script, words=WORDS):
    return to_speech(parse_markers(script), words)


def synth(text):
    return MockTTS().synthesize(text, voice_id="v", settings={})


# ---------------------------------------------------------------- 사전 파일


def test_dictionary_file_has_the_agreed_words_and_no_api():
    words = load_dictionary()
    assert words == {"GET": "겟", "POST": "포스트", "PUT": "풋", "DELETE": "딜리트", "JSON": "제이슨",
                     "URL": "유알엘", "HTTP": "에이치티티피", "HTTPS": "에이치티티피에스"}  # fmt: skip
    assert "API" not in words  # 지금 잘 읽힘
    assert DICTIONARY_PATH.name == "pronunciation_ko.json"


@pytest.mark.parametrize(
    "bad",
    [[], {"GET": "겟"}, {"words": {"G T": "겟"}}, {"words": {"1GET": "겟"}}, {"words": {"GET": ""}},
     {"words": {"GET": "{{e1}}겟"}}, {"words": {"GET": 1}}],  # fmt: skip
)
def test_bad_dictionary_rejected(bad):
    with pytest.raises(PronunciationError):
        check_dictionary(bad)


# ---------------------------------------------------------------- 단어 경계


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("GET은 가져와요.", "겟은 가져와요."),
        ("GETTER 는 그대로", "GETTER 는 그대로"),
        ("get 은 소문자라 그대로", "get 은 소문자라 그대로"),
        ("HTTPS와 HTTP", "에이치티티피에스와 에이치티티피"),
        ("HTTP/2 와 JSON-RPC", "에이치티티피/2 와 제이슨-RPC"),
        ("HTTP2 는 숫자가 붙어 그대로", "HTTP2 는 숫자가 붙어 그대로"),
        ("API와 REST", "API와 REST"),
        ("(GET)", "(겟)"),
    ],
)
def test_word_boundaries(text, want):
    assert speech(text).text == want


def test_no_match_returns_same_parsed_object():
    p = parse_markers("먼저 {{e1}}API부터 볼게요. GETTER{{e2}}는 그대로예요.")
    s = to_speech(p, WORDS)
    assert s.parsed is p and s.text == p.clean_text and s.replacements == ()


# ---------------------------------------------------------------- 위치 대응과 큐


def test_marker_positions_move_to_speech_text():
    s = speech("{{e1}}GET은 {{e2}}데이터를 받아요. {{e3}}HTTPS도 {{e4}}써요{{e5}}")
    got = {m.id: s.text[m.char_index] if m.char_index < len(s.text) else "END" for m in s.parsed.markers}
    assert got == {"e1": "겟", "e2": "데", "e3": "에", "e4": "써", "e5": "END"}
    assert s.parsed.markers[-1].char_index == len(s.text)


def test_marker_inside_replaced_word_goes_to_word_start():
    p = parse_markers("요청은 GET이에요.")
    s = to_speech(p, WORDS)
    assert [to_speech_index(k, s.replacements) for k in range(4, 7)] == [4, 4, 4]  # G E T -> 겟
    assert to_speech_index(7, s.replacements) == 5  # 이


def test_replacements_record_both_spans():
    s = speech("GET과 HTTP")
    assert [(r.word, r.say, r.clean, r.speech) for r in s.replacements] == [
        ("GET", "겟", (0, 3), (0, 1)), ("HTTP", "에이치티티피", (5, 9), (3, 9))]  # fmt: skip
    assert s.text == "겟과 에이치티티피"


def test_cues_use_speech_char_times():
    s = speech("{{e1}}GET은 가져오고 {{e2}}HTTP로 보내요.")
    r = compute_cues(s.parsed, synth(s.text).char_timestamps)
    assert r.reason is None
    want_e2 = s.text.index("에이치") * SEC_PER_CHAR
    assert [c["t"] for c in r.cues] == [0.0, round(want_e2, 3)]


def test_clean_char_times_give_word_span_to_each_original_letter():
    s = speech("가 GET 나")
    stamps = synth(s.text).char_timestamps  # "가 겟 나"
    times, reason = clean_char_times(s, "가 GET 나", stamps)
    assert reason is None and len(times) == len("가 GET 나")
    t = SEC_PER_CHAR
    assert times[0] == [0.0, round(t, 3)]
    assert times[2] == times[3] == times[4] == [round(2 * t, 3), round(3 * t, 3)]  # G E T = 겟 구간 전체
    assert times[6] == [round(4 * t, 3), round(5 * t, 3)]  # 나


def test_clean_char_times_identity_without_replacements_and_none_on_mismatch():
    s = speech("마커 없는 글")
    stamps = synth(s.text).char_timestamps
    times, _ = clean_char_times(s, s.text, stamps)
    assert times == [[round(x.start, 3), round(x.end, 3)] for x in stamps]
    assert clean_char_times(s, s.text, None) == (None, "타임스탬프 없음")
    assert clean_char_times(s, s.text, stamps[:-1])[0] is None


# ---------------------------------------------------------------- 한국어 구절 (phrases)

PHRASES = {"넣으면": "너으면", "파쇄함 B": "파쇄함 비", "7700": "칠칠공공"}


def test_dictionary_file_phrases():
    got = load_phrases()
    assert PHRASES.items() <= got.items()  # 합의된 핵심 항목이 모두 들어 있다 (항목을 더 넣어도 이 테스트는 그대로)
    assert check_phrases({"phrases": got}) == got  # 모든 항목이 검사를 통과한다


@pytest.mark.parametrize(
    "bad",
    [{"words": {}, "phrases": []}, {"words": {}, "phrases": {"GET": "겟"}}, {"words": {}, "phrases": {" 넣으면": "너"}},
     {"words": {}, "phrases": {"파쇄함  B": "비"}}, {"words": {}, "phrases": {"파쇄함\nB": "비"}},
     {"words": {}, "phrases": {"넣으면": ""}}, {"words": {}, "phrases": {"넣으면": "{{e1}}너"}},
     {"words": {}, "phrases": {"{{e1}}넣으면": "너"}}, {"words": {}, "phrases": {"넣으면": 1}}],  # fmt: skip
)
def test_bad_phrases_rejected(bad):
    with pytest.raises(PronunciationError):
        check_phrases(bad)


def test_phrases_key_is_optional():
    assert check_phrases({"words": {}}) == {}


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("넣으면 안 돼요.", "너으면 안 돼요."),
        ("A에 넣으면서", "A에 너으면서"),  # 뒤에 어미가 붙어도 바꾼다
        ("(넣으면)", "(너으면)"),
        ("집어넣으면 돼요.", "집어넣으면 돼요."),  # 더 긴 낱말 안쪽은 그대로
        ("파쇄함 B에 넣어요.", "파쇄함 비에 넣어요."),
        ("파쇄함 BC", "파쇄함 BC"),  # 영어로 끝나는 구절 뒤에 영어·숫자가 이어지면 그대로
        ("파쇄함 B2", "파쇄함 B2"),
        ("파쇄함  B", "파쇄함  B"),  # 띄어쓰기가 다르면 그대로
        ("파쇄함B", "파쇄함B"),
        ("새파쇄함 B", "새파쇄함 B"),
        ("GET은 파쇄함 B에 넣으면 돼요", "겟은 파쇄함 비에 너으면 돼요"),
    ],
)
def test_phrase_boundaries(text, want):
    assert to_speech(parse_markers(text), WORDS, PHRASES).text == want


def test_longest_entry_first_across_words_and_phrases():
    s = to_speech(parse_markers("넣으면 돼요. 넣으면 안 돼요."), {}, {"넣으면": "너으면", "넣으면 돼요": "너으면 되요"})
    assert s.text == "너으면 되요. 너으면 안 돼요."
    s = to_speech(parse_markers("GET 요청과 GET"), WORDS, {"GET 요청": "겟 리퀘스트"})
    assert [r.word for r in s.replacements] == ["GET 요청", "GET"] and s.text == "겟 리퀘스트과 겟"


def test_empty_phrases_is_same_as_before():
    p = parse_markers("{{e1}}넣으면 {{e2}}파쇄함 B에 GET")
    s = to_speech(p, WORDS, {})
    assert s.text == "넣으면 파쇄함 B에 겟" and [r.word for r in s.replacements] == ["GET"]
    q = parse_markers("{{e1}}조회와 {{e2}}생성")
    assert to_speech(q, WORDS, {}).parsed is q


def test_phrase_markers_cues_and_timing():
    clean = "파쇄함 B에 넣으면 돼요"
    s = to_speech(parse_markers("{{e1}}파쇄함 {{e2}}B에 {{e3}}넣으면 {{e4}}돼요"), {}, PHRASES)
    assert s.text == "파쇄함 비에 너으면 돼요"
    assert [(r.word, r.clean, r.speech) for r in s.replacements] == [
        ("파쇄함 B", (0, 5), (0, 5)), ("넣으면", (7, 10), (7, 10))]  # fmt: skip
    got = {m.id: m.char_index for m in s.parsed.markers}
    assert got == {"e1": 0, "e2": 0, "e3": 7, "e4": 11}  # 구절 안쪽 마커(e2)는 구절 음성 시작
    stamps = synth(s.text).char_timestamps
    r = compute_cues(s.parsed, stamps)
    assert [c["t"] for c in r.cues] == [0.0, 0.0, round(7 * SEC_PER_CHAR, 3), round(11 * SEC_PER_CHAR, 3)]
    rec = timing_record(s, clean, stamps, "mock")
    t = SEC_PER_CHAR
    assert len(rec["chars"]) == len(clean) and rec["clean_text"] == clean
    assert rec["chars"][0] == rec["chars"][4] == [0.0, round(5 * t, 3)]  # 파쇄함 B = 음성 0~5 전체
    assert rec["chars"][5] == [round(5 * t, 3), round(6 * t, 3)]  # 에
    assert rec["chars"][7] == rec["chars"][9] == [round(7 * t, 3), round(10 * t, 3)]
    assert rec["replacements"][0] == {"word": "파쇄함 B", "say": "파쇄함 비", "clean": [0, 5], "speech": [0, 5]}


def test_phrase_with_different_length_shifts_positions():
    s = to_speech(parse_markers("가 넣으면 {{e1}}나"), {}, {"넣으면": "넣-으면"})
    assert s.text == "가 넣-으면 나" and s.parsed.markers[0].char_index == s.text.index("나")
    times, _ = clean_char_times(s, "가 넣으면 나", synth(s.text).char_timestamps)
    assert times[-1] == [round(7 * SEC_PER_CHAR, 3), round(8 * SEC_PER_CHAR, 3)]


def test_scene_sends_phrase_and_keeps_original_in_timing(tmp_path):
    tts = SpyTTS()
    res = run_scene(_scene_input(tmp_path, "{{e1}}파쇄함 B에 {{e2}}넣으면 돼요."), tmp_path / "o", tts=tts,
                    render=lambda *a: None)  # fmt: skip
    assert tts.texts == ["파쇄함 비에 너으면 돼요."]
    assert res["clean_text"] == "파쇄함 B에 넣으면 돼요."
    timing = json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))
    assert timing["clean_text"] == res["clean_text"] and timing["speech_text"] == tts.texts[0]
    assert [r["word"] for r in timing["replacements"]] == ["파쇄함 B", "넣으면"]


# ---------------------------------------------------------------- 숫자만으로 된 낱말 (7700)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("내선 7700으로 전화해요.", "내선 칠칠공공으로 전화해요."),
        ("7700번으로 걸어요", "칠칠공공번으로 걸어요"),
        ("내선 7700.", "내선 칠칠공공."),
        ("(7700)", "(칠칠공공)"),
        ("7700 또는 7700", "칠칠공공 또는 칠칠공공"),
        ("17700", "17700"),  # 앞에 다른 숫자가 붙으면 그대로
        ("77001", "77001"),  # 뒤에 다른 숫자가 이어지면 그대로
        ("7700.5", "7700.5"),  # 소수
        ("3.7700", "3.7700"),  # 소수의 소수부
        ("77007700", "77007700"),
    ],
)
def test_digit_phrase_boundaries(text, want):
    assert to_speech(parse_markers(text), WORDS, PHRASES).text == want


def test_digit_phrase_rules_and_existing_entries_unchanged():
    assert check_phrases({"phrases": {"7700": "칠칠공공"}}) == {"7700": "칠칠공공"}
    for bad in ("77a", "7700 7700", "7.7", "A7700"):
        with pytest.raises(PronunciationError):
            check_phrases({"phrases": {bad: "x"}})
    old = {"넣으면": "너으면", "파쇄함 B": "파쇄함 비"}
    text = "GET은 파쇄함 B에 넣으면 돼요. 파쇄함 BC 1234 77001"
    assert to_speech(parse_markers(text), WORDS, PHRASES).text == to_speech(parse_markers(text), WORDS, old).text


def test_digit_phrase_markers_cues_and_timing():
    clean = "내선 7700으로 알려요"
    s = to_speech(parse_markers("{{e1}}내선 {{e2}}7700으로 {{e3}}알려요"), {}, PHRASES)
    assert s.text == "내선 칠칠공공으로 알려요"
    assert [(r.word, r.say, r.clean, r.speech) for r in s.replacements] == [("7700", "칠칠공공", (3, 7), (3, 7))]
    assert {m.id: m.char_index for m in s.parsed.markers} == {"e1": 0, "e2": 3, "e3": 10}
    stamps = synth(s.text).char_timestamps
    r = compute_cues(s.parsed, stamps)
    assert [c["t"] for c in r.cues] == [0.0, round(3 * SEC_PER_CHAR, 3), round(10 * SEC_PER_CHAR, 3)]
    rec = timing_record(s, clean, stamps, "mock")
    t = SEC_PER_CHAR
    assert rec["clean_text"] == clean and len(rec["chars"]) == len(clean)
    assert rec["chars"][3:7] == [[round(3 * t, 3), round(7 * t, 3)]] * 4  # 7700 네 글자 = 음성 3~7 전체
    assert rec["chars"][7] == [round(7 * t, 3), round(8 * t, 3)]  # 으
    assert rec["replacements"] == [{"word": "7700", "say": "칠칠공공", "clean": [3, 7], "speech": [3, 7]}]


def test_scene_sends_7700_as_spoken_and_keeps_original_in_timing(tmp_path):
    tts = SpyTTS()
    res = run_scene(_scene_input(tmp_path, "{{e1}}30분 안에 내선 7700으로 알려 주세요."), tmp_path / "o", tts=tts,
                    render=lambda *a: None)  # fmt: skip
    assert tts.texts == ["30분 안에 내선 칠칠공공으로 알려 주세요."]
    assert res["clean_text"] == "30분 안에 내선 7700으로 알려 주세요."
    timing = json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))
    assert timing["clean_text"] == res["clean_text"] and timing["speech_text"] == tts.texts[0]
    assert [r["word"] for r in timing["replacements"]] == ["7700"]


# ---------------------------------------------------------------- "넣" 활용형 (ㅎ 탈락)

NEO = {"넣었": "너었", "넣어": "너어", "넣은": "너은", "넣을": "너을", "넣는": "넌는", "넣고": "너코"}


def test_dictionary_file_has_neo_forms():
    assert NEO.items() <= load_phrases().items() and load_phrases()["넣으면"] == "너으면"


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("넣었습니다.", "너었습니다."),
        ("넣었어요", "너었어요"),
        ("서랍에 넣는다", "서랍에 넌는다"),
        ("넣어서 보내요", "너어서 보내요"),
        ("넣어야 해요", "너어야 해요"),
        ("넣고는 닫아요", "너코는 닫아요"),
        ("파일을 넣은 뒤 넣을지 정해요", "파일을 너은 뒤 너을지 정해요"),
        ("(넣어)", "(너어)"),
        ("집어넣었습니다", "집어넣었습니다"),  # 낱말 안쪽은 그대로
        ("새넣어", "새넣어"),
        ("집어넣고", "집어넣고"),
        ("넣지 마세요", "넣지 마세요"),  # 목록에 없는 활용형은 그대로
        ("넣으면 안 돼요", "너으면 안 돼요"),  # 기존 항목은 그대로
    ],
)
def test_neo_forms_only_at_word_start(text, want):
    assert to_speech(parse_markers(text), WORDS, {**PHRASES, **NEO}).text == want


def test_neo_forms_markers_cues_and_timing():
    clean = "서류를 넣었습니다"
    s = to_speech(parse_markers("{{e1}}서류를 {{e2}}넣었습니다"), {}, NEO)
    assert s.text == "서류를 너었습니다"  # 글자 수가 같아 위치가 밀리지 않는다
    assert {m.id: m.char_index for m in s.parsed.markers} == {"e1": 0, "e2": 4}
    stamps = synth(s.text).char_timestamps
    rec = timing_record(s, clean, stamps, "mock")
    t = SEC_PER_CHAR
    assert rec["chars"][4:6] == [[round(4 * t, 3), round(6 * t, 3)]] * 2  # 넣었 = 음성 4~6 전체
    assert rec["chars"][6] == [round(6 * t, 3), round(7 * t, 3)]
    assert rec["replacements"] == [{"word": "넣었", "say": "너었", "clean": [4, 6], "speech": [4, 6]}]
    assert all(len(v) == len(k) for k, v in NEO.items())


# ---------------------------------------------------------------- 씬: 음성 요청, result, timing.json


class SpyTTS(MockTTS):
    def __init__(self):
        self.texts = []

    def synthesize(self, text, voice_id, settings):
        self.texts.append(text)
        return super().synthesize(text, voice_id, settings)


def _scene_input(tmp_path, script):
    data = {"title": "HTTP 메서드", "bullets": ["조회", "생성"], "script": script}
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


SCRIPT = "{{e1}}GET은 데이터를 조회해요. {{e2}}POST는 새로 만들어요."


def test_scene_sends_speech_text_and_keeps_clean_text(tmp_path):
    tts = SpyTTS()
    res = run_scene(_scene_input(tmp_path, SCRIPT), tmp_path / "o", tts=tts, render=lambda *a: None)
    assert tts.texts == ["겟은 데이터를 조회해요. 포스트는 새로 만들어요."]
    assert res["clean_text"] == "GET은 데이터를 조회해요. POST는 새로 만들어요."
    assert res["char_count"] == len(tts.texts[0])  # ElevenLabs 가 세는 글자
    assert [c["t"] for c in res["cues"]] == [0.0, round(tts.texts[0].index("포") * SEC_PER_CHAR, 3)]
    timing = json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))
    assert timing["clean_text"] == res["clean_text"] and timing["speech_text"] == tts.texts[0]
    assert len(timing["chars"]) == len(res["clean_text"]) and timing["source"] == "mock"
    assert timing["replacements"][0] == {"word": "GET", "say": "겟", "clean": [0, 3], "speech": [0, 1]}
    assert set(timing) == {"version", "clean_text", "speech_text", "source", "chars", "reason", "replacements"}


def test_scene_without_dictionary_words_still_writes_timing(tmp_path):
    res = run_scene(_scene_input(tmp_path, "{{e1}}조회와 {{e2}}생성이에요."), tmp_path / "o", tts=MockTTS(),
                    render=lambda *a: None)  # fmt: skip
    timing = json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))
    assert timing["speech_text"] == timing["clean_text"] == res["clean_text"] and timing["replacements"] == []


def test_timing_record_without_stamps_has_reason():
    s = speech("GET")
    rec = timing_record(s, "GET", None, "estimated")
    assert rec["chars"] is None and rec["reason"]


# ---------------------------------------------------------------- ElevenLabs: 요청 글자와 캐시 키


FAKE_KEY = "sk-FAKE-SECRET-KEY-11111"


@pytest.fixture
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)


class FakeHttp:
    def __init__(self):
        self.texts = []

    def __call__(self, url, headers, body):
        text = json.loads(body)["text"]
        self.texts.append(text)
        n = len(text)
        al = {"characters": list(text), "character_start_times_seconds": [i * 0.1 for i in range(n)],
              "character_end_times_seconds": [(i + 1) * 0.1 for i in range(n)]}  # fmt: skip
        data = {"audio_base64": base64.b64encode(b"ID3" + b"\x00" * 200).decode(), "alignment": al}
        return 200, json.dumps(data).encode()


def test_elevenlabs_gets_speech_text_and_cache_key_follows_it(tmp_path, no_network):
    http = FakeHttp()
    tts = ElevenLabsTTS(SecretStr(FAKE_KEY), cache_dir=tmp_path / "c", cost_log_path=tmp_path / "cost.jsonl",
                        http_post=http)  # fmt: skip
    inp = _scene_input(tmp_path, SCRIPT)
    res = run_scene(inp, tmp_path / "o", tts=tts, render=lambda *a: None, tts_mode="real", voice_id="v1")
    assert http.texts == ["겟은 데이터를 조회해요. 포스트는 새로 만들어요."]
    assert res["warnings"] == [] and len(res["cues"]) == 2
    assert is_cached(http.texts[0], "v1", cache_dir=tmp_path / "c")
    assert not is_cached(res["clean_text"], "v1", cache_dir=tmp_path / "c")
    run_scene(inp, tmp_path / "o2", tts=tts, render=lambda *a: None, tts_mode="real", voice_id="v1")
    assert len(http.texts) == 1  # 두 번째는 캐시
    log = [json.loads(x) for x in (tmp_path / "cost.jsonl").read_text().splitlines()]
    assert [x["chars"] for x in log] == [len(http.texts[0])] * 2


def test_cache_key_functions_match_provider_method():
    tts = ElevenLabsTTS("k", cache_dir=Path("/nonexistent"))
    body = tts._body("가나다", {"speed": 1.1})
    assert body == request_body("가나다", {"speed": 1.1}, tts.model_id)
    assert tts._cache_key("v", body) == cache_key("v", body, tts.output_format)


# ---------------------------------------------------------------- lecture --dry-run, real 안전장치


def test_lecture_default_max_chars_matches_deck_to_video():
    from pipeline import deck_to_video

    assert lecture.DEFAULT_MAX_CHARS == deck_to_video.DEFAULT_MAX_CHARS


def test_speech_plan_counts_speech_chars_for_templates_example():
    data = json.loads((SAMPLES / "templates_example.json").read_text(encoding="utf-8"))
    plan = speech_plan(data["scenes"], "mock", None)
    hit = [r for r in plan["scenes"] if r["words"]]
    assert [(r["scene"], r["words"]) for r in hit] == [(4, ["HTTP"])]
    assert hit[0]["speech_chars"] == hit[0]["clean_chars"] + 2
    assert all(r["cached"] is None for r in plan["scenes"])


def _lec_input(tmp_path, scripts, voice_id=None):
    scenes = [{"section": "s", "title": f"t{i}", "bullets": ["a"], "script": sc,
               **({"voice_id": voice_id} if voice_id else {})} for i, sc in enumerate(scripts)]  # fmt: skip
    p = tmp_path / "scenes.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return p


def test_dry_run_writes_nothing_and_calls_nothing(tmp_path, capsys, no_network):
    inp = _lec_input(tmp_path, ["{{e1}}GET은 가져와요.", "{{e1}}그대로예요."])
    rc = lecture.main([str(inp), "--out", str(tmp_path / "o"), "--tts", "real", "--voice", "v1", "--dry-run"])
    assert rc == 0 and not (tmp_path / "o").exists()
    out = capsys.readouterr().out
    assert "[dry-run]" in out and "GET" in out and "새로 부를 글자 14자" in out  # "겟은 가져와요." 8 + "그대로예요." 6


def test_real_refuses_over_max_chars_before_any_call(tmp_path, capsys, no_network):
    inp = _lec_input(tmp_path, ["{{e1}}" + "가" * 40])
    rc = lecture.main([str(inp), "--out", str(tmp_path / "o"), "--tts", "real", "--voice", "v1", "--max-chars", "30",
                       "--yes"])  # fmt: skip
    assert rc == 2 and not (tmp_path / "o").exists()
    assert "--max-chars" in capsys.readouterr().err


def test_real_non_interactive_without_yes_exits_2(tmp_path, monkeypatch, capsys, no_network):
    monkeypatch.setattr(sys, "stdin", None)
    inp = _lec_input(tmp_path, ["{{e1}}가나다"])
    rc = lecture.main([str(inp), "--out", str(tmp_path / "o"), "--tts", "real", "--voice", "v1"])
    assert rc == 2 and "--yes" in capsys.readouterr().err and not (tmp_path / "o").exists()


def test_real_without_voice_is_error_before_confirm(tmp_path, capsys, no_network):
    inp = _lec_input(tmp_path, ["{{e1}}가나다"])
    rc = lecture.main([str(inp), "--out", str(tmp_path / "o"), "--tts", "real", "--yes"])
    assert rc == 1 and "--voice" in capsys.readouterr().err


def test_preflight_confirm_and_cache_hits(tmp_path, monkeypatch, no_network):
    cache = tmp_path / "cache"
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    inp = _lec_input(tmp_path, ["{{e1}}GET은 가져와요.", "{{e1}}그대로예요."])
    cache.mkdir()
    key = cache_key("v1", request_body("그대로예요.", {}, "eleven_multilingual_v2"), "mp3_44100_128")
    (cache / f"{key}.json").write_text("{}")
    (cache / f"{key}.mp3").write_bytes(b"")
    lines = []
    plan = preflight(inp, "real", "v1", 2500, False, False, confirm=lambda: True, say=lines.append)
    assert [r["cached"] for r in plan["scenes"]] == [False, True]
    assert plan["new_chars"] == len("겟은 가져와요.")
    with pytest.raises(lecture.LectureAborted, match="중단"):
        preflight(inp, "real", "v1", 2500, False, False, confirm=lambda: False, say=lines.append)
    assert preflight(inp, "mock", None, 2500, False, False, confirm=lambda: 1 / 0, say=lines.append)["new_chars"] > 0


def test_mock_cli_prints_no_plan(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lecture, "run_lecture", lambda *a, **k: {"lectures": [], "rules": [], "warnings": []})
    inp = _lec_input(tmp_path, ["{{e1}}가나다"])
    assert lecture.main([str(inp), "--out", str(tmp_path / "o")]) == 0
    assert "음성 글자" not in capsys.readouterr().out


# ---------------------------------------------------------------- 렌더 동시 작업 수


def _capture_render(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(scene.subprocess, "run",
                        lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))  # fmt: skip
    scene.remotion_render(tmp_path / "p.json", tmp_path / "pub", tmp_path / "o.mp4")
    return seen[0]


def test_cpu_limit_is_between_1_and_affinity():
    assert 1 <= scene.cpu_limit() <= len(os.sched_getaffinity(0))


def test_render_concurrency_default_2_and_env_override(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "cpu_limit", lambda: 3)
    monkeypatch.delenv("RENDER_CONCURRENCY", raising=False)
    assert "--concurrency=2" in _capture_render(monkeypatch, tmp_path)
    monkeypatch.setenv("RENDER_CONCURRENCY", "1")
    assert "--concurrency=1" in _capture_render(monkeypatch, tmp_path)
    monkeypatch.setenv("RENDER_CONCURRENCY", "3")
    assert "--concurrency=3" in _capture_render(monkeypatch, tmp_path)
    monkeypatch.delenv("RENDER_CONCURRENCY")
    monkeypatch.setattr(scene, "cpu_limit", lambda: 1)
    assert "--concurrency=1" in _capture_render(monkeypatch, tmp_path)  # 코어 1개면 기본값도 1


@pytest.mark.parametrize("bad", ["0", str(scene.cpu_limit() + 1)])
def test_bad_render_concurrency_stops_before_tts(tmp_path, monkeypatch, bad):
    monkeypatch.setenv("RENDER_CONCURRENCY", bad)
    tts = SpyTTS()
    with pytest.raises(RenderError, match="RENDER_CONCURRENCY"):
        run_scene(_scene_input(tmp_path, SCRIPT), tmp_path / "o", tts=tts, render=lambda *a: None)
    assert tts.texts == []


def test_lecture_with_dictionary_word_runs_end_to_end_in_mock(tmp_path):
    rendered = []

    def render(props_path, public_dir, out_mp4):
        out_mp4.write_text(str(json.loads(props_path.read_text())["durationInSeconds"]))
        rendered.append(out_mp4)

    def probe(p):
        d = float(Path(p).read_text())
        return {"video": {"codec": "h264", "width": 1920, "height": 1080, "fps": "30/1", "duration": d},
                "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": d}, "duration": d}  # fmt: skip

    res = run_lecture(SAMPLES / "lecture_example.json", tmp_path / "o", tts=MockTTS(), render=render, probe=probe,
                      concat=lambda clips, lp, out, re: out.write_text(str(sum(d for _, d in clips))))  # fmt: skip
    t6 = json.loads((tmp_path / "o" / "scenes" / "06" / "timing.json").read_text(encoding="utf-8"))
    assert [r["word"] for r in t6["replacements"]] == ["HTTP", "HTTPS"]
    assert "HTTP" in t6["clean_text"] and "HTTP" not in t6["speech_text"]
    assert len(res["lectures"]) == 1 and len(rendered) == 6


def test_no_stamp_tts_still_ok(tmp_path):
    class NoStamp(MockTTS):
        def synthesize(self, text, voice_id, settings):
            r = super().synthesize(text, voice_id, settings)
            return TTSResult(r.audio_bytes, r.duration_sec, None, 0.0)

    res = run_scene(_scene_input(tmp_path, SCRIPT), tmp_path / "o", tts=NoStamp(), render=lambda *a: None)
    assert res["cues"] == [] and res["reason"]
    assert json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))["chars"] is None


# ---------------------------------------------------------------- 용어집 낱말: 숫자 바로 뒤(10MB)에서도 바꾸기


def glossary_speech(script, words):
    return to_speech(parse_markers(script), lexicon=build_lexicon(check_glossary({"words": words}))).text


@pytest.mark.parametrize("script, want", [
    ("10MB", "10메가바이트"),
    ("1.5MB", "1.5메가바이트"),
    ("500MB/s", "500메가바이트/s"),
    ("10mb", "10메가바이트"),
])  # fmt: skip
def test_glossary_word_glued_to_number_is_replaced(script, want):
    assert glossary_speech(script, {"mb": "메가바이트"}) == want


def test_glossary_word_glued_to_number_replaces_only_the_word():
    sp = to_speech(parse_markers("용량 10MB"), lexicon=build_lexicon(check_glossary({"words": {"mb": "메가바이트"}})))
    assert [(r.word, r.clean) for r in sp.replacements] == [("MB", (5, 7))]


@pytest.mark.parametrize("script", ["mbti", "MBps", "xMB", "A4MB", "v1.5MB", "B2B"])
def test_glossary_word_inside_other_words_is_kept(script):
    assert glossary_speech(script, {"mb": "메가바이트", "b": "비"}) == script


@pytest.mark.parametrize("words, script", [({"x": "엑스"}, "3x"), ({"B": "비"}, "2B")])
def test_one_letter_glossary_word_is_not_replaced_after_number(words, script):
    assert glossary_speech(script, words) == script


def test_common_dictionary_word_keeps_number_boundary_with_glossary():
    assert glossary_speech("10GET", {"mb": "메가바이트"}) == "10GET"
    assert glossary_speech("10 GET", {"mb": "메가바이트"}) == "10 겟"


# ---------------------------------------------------------------- 고유어 숫자 (12장면 -> 열두 장면, 2026-11-26)


def test_native_units_read_in_native_numbers_only_in_speech():
    from media.speech import to_speech as ts

    sp = ts(parse_markers("영상 한 편은 최대 12장면, 수정은 5번까지, 계정당 하루 3편까지예요."), {}, {})
    assert sp.text == "영상 한 편은 최대 열두 장면, 수정은 5번까지, 계정당 하루 세 편까지예요."  # '번'은 애매해서 그대로
    assert [(r.word, r.say, r.native) for r in sp.replacements] == [("12", "열두 ", True), ("3", "세 ", True)]
    lex_sp = ts(parse_markers("ElevenLabs 로 12장면"), {"ElevenLabs": "일레븐랩스"}, {})
    assert [(r.word, r.native) for r in lex_sp.replacements] == [("ElevenLabs", False), ("12", True)]


def test_native_number_forms():
    from media.speech import native_number

    assert [native_number(n) for n in (1, 2, 3, 4, 10, 11, 20, 21, 35, 99)] == [
        "한", "두", "세", "네", "열", "열한", "스무", "스물한", "서른다섯", "아흔아홉"]  # fmt: skip
    assert native_number(1, "번째") == "첫" and native_number(2, "번째") == "두"


def test_native_numbers_leave_sino_units_ranges_decimals_and_big_numbers():
    from media.speech import to_speech as ts

    same = "5개월, 3개국, 10개년, 30분, 100개, 1.5개, 2,000개, 10~20명, A12장면, 3시, 5번 문제, 60장"
    assert ts(parse_markers(same), {}, {}).text == same
    assert ts(parse_markers("2시간 동안 3 곳, 4가지와 1번째"), {}, {}).text == "두 시간 동안 세 곳, 네 가지와 첫 번째"


def test_native_numbers_leave_words_that_only_start_with_a_unit():
    from media.speech import to_speech as ts

    # 단위 글자로 시작하는 다른 낱말(개발·개요·명령어·편집·권한·살펴)은 숫자를 그대로 둔다
    same = "Windows 10 개발 환경, 1 개요, 3개발, Python 3 개발, 3 명령어, 10 편집, 2 권한, Step 2 살펴보기"
    assert ts(parse_markers(same), {}, {}).text == same
    # 단위 뒤에 조사·붙는 말이 오면 그대로 고유어
    said = ts(parse_markers("3개씩, 5명이, 3개예요, 3개입니다, 2가지로, 3곳. 20살이에요"), {}, {}).text
    assert said == "세 개씩, 다섯 명이, 세 개예요, 세 개입니다, 두 가지로, 세 곳. 스무 살이에요"


def test_native_numbers_leave_sino_ordinals():
    from media.speech import to_speech as ts

    same = "제1편을 보고 제3권에서, 제 3편까지"  # 제일 편·제삼 권 (한자어 서수)
    assert ts(parse_markers(same), {}, {}).text == same
    assert ts(parse_markers("문제3개"), {}, {}).text == "문제세 개"  # "제"가 낱말 끝 글자면 서수가 아니다


def test_native_numbers_keep_markers_and_glossary_wins():
    from media.speech import build_lexicon, check_glossary
    from media.speech import to_speech as ts

    sp = ts(parse_markers("{{e1}}12장면을 만들고 {{e2}}3편을 봐요."), {}, {})
    assert sp.text == "열두 장면을 만들고 세 편을 봐요."
    assert [(m.id, sp.text[m.char_index:m.char_index + 2]) for m in sp.parsed.markers] == [("e1", "열두"), ("e2", "세 ")]
    lex = build_lexicon(check_glossary({"phrases": {"12장면": "십이 장면"}}))  # 사람이 등록한 읽는 법이 우선
    assert ts(parse_markers("12장면과 3편"), lexicon=lex).text == "십이 장면과 세 편"


# ---------------------------------------------------------------- 숫자 + 단위 (30MB -> 삼십 메가바이트, 2026-12-02)
# 진짜 음성으로 들어 보니 약어(API, OSI, LG CNS)는 잘 읽고 숫자+단위만 어색했다 (30MB 의 메가, 3ms 의 3 을 영어로). 음성 글자만 바꾼다.


def common_speech(script):
    return to_speech(parse_markers(script)).text


@pytest.mark.parametrize("script, want", [
    ("30MB", "삼십 메가바이트"),
    ("30 MB", "삼십 메가바이트"),
    ("3ms", "삼 밀리초"),
    ("2GHz", "이 기가헤르츠"),
    ("100Mbps", "백 메가비피에스"),
    ("1Gbps", "일 기가비피에스"),
    ("1.5GB", "일 점 오 기가바이트"),
    ("3.2GHz", "삼 점 이 기가헤르츠"),
    ("1,024MB", "천이십사 메가바이트"),
    ("512KB", "오백십이 킬로바이트"),
    ("2TB", "이 테라바이트"),
    ("0.5GB", "영 점 오 기가바이트"),
    ("10000MB", "만 메가바이트"),
])  # fmt: skip
def test_number_and_unit_read_in_korean(script, want):
    assert common_speech(script) == want


@pytest.mark.parametrize("script, want", [
    ("2GHz입니다", "이 기가헤르츠입니다"),
    ("2GHz로", "이 기가헤르츠로"),
    ("30MB를", "삼십 메가바이트를"),
    ("1TB가", "일 테라바이트가"),
    ("3ms의", "삼 밀리초의"),
    ("용량은 30 MB예요.", "용량은 삼십 메가바이트예요."),
])  # fmt: skip
def test_number_and_unit_followed_by_korean(script, want):
    assert common_speech(script) == want


@pytest.mark.parametrize("script", [
    "30Mb", "30mb", "30MS", "30Ms",  # 대소문자 구분 (MB 와 Mb 는 다르다)
    "MS Office", "KB국민은행", "MB 단위", "GB를",  # 숫자 뒤가 아니면 그대로
    "B2B", "A4MB", "v1.5MB", "3x", "3.5X",  # #215 glued_to_word 예외
    "30MBps", "MBTI", "2GB2", "30MB_x",  # 단위 뒤에 영어·숫자·밑줄
    "1~3GB", "10-20ms", "3GB~5GB", "1 ~ 3GB", "3GB - 5GB", "1:2GB", "1/2GB",  # 범위·비율은 판단을 미룬다
    "1,02MB",  # 쉼표가 세 자리씩이 아닌 숫자
])  # fmt: skip
def test_number_and_unit_left_alone(script):
    assert common_speech(script) == script


def test_number_and_unit_keeps_clean_text_and_moves_markers():
    sp = to_speech(parse_markers("{{e1}}용량은 {{e2}}30MB예요. {{e3}}3ms면 충분해요."))
    assert sp.text == "용량은 삼십 메가바이트예요. 삼 밀리초면 충분해요."
    assert [(m.id, sp.text[m.char_index:m.char_index + 2]) for m in sp.parsed.markers] == [("e1", "용량"), ("e2", "삼십"), ("e3", "삼 ")]
    assert [(r.word, r.say, r.native) for r in sp.replacements] == [("30MB", "삼십 메가바이트", True), ("3ms", "삼 밀리초", True)]
    r = compute_cues(sp.parsed, synth(sp.text).char_timestamps)  # 가짜 음성 글자 시각으로 큐 계산
    assert r.reason is None and [c["t"] for c in r.cues] == [0.0, round(sp.text.index("삼십") * SEC_PER_CHAR, 3),
                                                             round(sp.text.index("삼 밀") * SEC_PER_CHAR, 3)]  # fmt: skip


def test_number_and_unit_with_other_rules():
    assert common_speech("12장면과 30MB") == "열두 장면과 삼십 메가바이트"  # 고유어 숫자와 함께
    assert common_speech("GET으로 30MB를") == "겟으로 삼십 메가바이트를"  # 공통 낱말과 함께
    assert common_speech("7700MB") == "칠칠공공MB"  # 등록된 구절(7700)이 먼저 걸리면 그쪽이 우선


@pytest.mark.parametrize("words, script, want", [
    ({"MB": "엠비"}, "30MB와 2GB", "30엠비와 이 기가바이트"),  # 같은 단위를 등록하면 사용자 것, 다른 단위는 공통
    ({"MB": "엠비"}, "30 MB", "30 엠비"),
    ({"mb": "메가"}, "30MB", "30메가"),  # 대소문자 변형도 사용자 것 (#215 묶기)
    ({"ms": "밀리세컨드"}, "3ms", "3밀리세컨드"),
])  # fmt: skip
def test_user_glossary_unit_wins_over_common_unit(words, script, want):
    assert glossary_speech(script, words) == want


def test_user_phrase_number_wins_over_common_unit():
    lex = build_lexicon(check_glossary({"phrases": {"1024": "천 이십사"}}))  # 사람이 등록한 숫자 읽기가 걸리면 단위는 그대로
    assert to_speech(parse_markers("1024MB"), lexicon=lex).text == "천 이십사MB"


def test_dictionary_units_section():
    from media.speech import check_units, load_units

    assert load_units() == {"KB": "킬로바이트", "MB": "메가바이트", "GB": "기가바이트", "TB": "테라바이트", "ms": "밀리초",
                            "Mbps": "메가비피에스", "Gbps": "기가비피에스", "GHz": "기가헤르츠"}  # fmt: skip
    assert check_units({}) == {}
    for bad in ({"units": []}, {"units": {"3MB": "x"}}, {"units": {"MB": ""}}, {"units": {"MB": "{x}"}}):
        with pytest.raises(PronunciationError):
            check_units(bad)


def test_sino_number_reading():
    from media.speech import sino_number

    got = [sino_number(t) for t in ("0", "1", "10", "11", "30", "100", "512", "1000", "1,024", "10000", "12345", "100000000", "1.5", "0.25")]
    assert got == ["영", "일", "십", "십일", "삼십", "백", "오백십이", "천", "천이십사", "만", "만이천삼백사십오", "일억", "일 점 오", "영 점 이 오"]


def test_scene_with_unit_keeps_subtitles_and_clean_text(tmp_path):
    tts = SpyTTS()
    props = {}

    def render(props_path, public, out):
        props.update(json.loads(Path(props_path).read_text(encoding="utf-8")))

    res = run_scene(_scene_input(tmp_path, "{{e1}}파일은 {{e2}}30MB까지 올려요."), tmp_path / "o", tts=tts, render=render, subtitles=True)
    assert tts.texts == ["파일은 삼십 메가바이트까지 올려요."]  # 음성에 보내는 글자만 바뀐다
    assert res["clean_text"] == "파일은 30MB까지 올려요."
    assert "30MB" in json.dumps(props["subtitles"], ensure_ascii=False) and "메가바이트" not in json.dumps(props, ensure_ascii=False)
    timing = json.loads((tmp_path / "o" / "timing.json").read_text(encoding="utf-8"))
    assert timing["clean_text"] == res["clean_text"] and timing["speech_text"] == tts.texts[0]
    assert len(timing["chars"]) == len(res["clean_text"])
    assert [c["t"] for c in res["cues"]] == [0.0, round(tts.texts[0].index("삼십") * SEC_PER_CHAR, 3)]
