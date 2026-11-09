"""자막 (media/subtitles.py) + scene·lecture·deck_to_video 연결. 가짜 렌더러와 mock TTS 만 쓴다 (실제 API·렌더 없음)."""

import json
import re
from pathlib import Path

import pytest
from pydantic import SecretStr

from media.cues import parse_markers
from media.subtitles import (
    sentence_spans,
    FADE_SEC,
    MAX_LINE_CHARS,
    MAX_LINES,
    WARN_ESTIMATED,
    WARN_NO_TIMING,
    lecture_cues,
    scene_subtitles,
    to_srt,
    to_vtt,
    wrap,
)
from pipeline import deck_to_video as d2v
from pipeline.deck_to_video import DeckParamError, DeckSettings, run_deck_to_video
from pipeline.lecture import LectureParamError, run_lecture
from pipeline.scene import run_scene
from providers.base import CharTimestamp, TTSResult
from providers.tts.mock import SEC_PER_CHAR, MockTTS

ROOT = Path(__file__).resolve().parents[2]
SCENE_SAMPLE = ROOT / "samples" / "scene_example.json"
LECTURE_SAMPLE = ROOT / "samples" / "lecture_example.json"
GOOD = ROOT / "samples" / "good_deck.pptx"
SETTINGS = DeckSettings(_env_file=None, anthropic_api_key=SecretStr("sk-ant-X"), elevenlabs_api_key=SecretStr("el-X"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


def mock_chars(text: str) -> list[list[float]]:
    return [[round(i * SEC_PER_CHAR, 3), round((i + 1) * SEC_PER_CHAR, 3)] for i in range(len(text))]


def subs(script: str, chars=None, audio=None, clip=None):
    p = parse_markers(script)
    chars = mock_chars(p.clean_text) if chars == "mock" else chars
    return scene_subtitles(p.clean_text, [m.char_index for m in p.markers], chars, audio, clip)


def texts(res) -> list[str]:
    return [" / ".join(c["lines"]) for c in res.cues]


# ---------------------------------------------------------------- 글 정리


def test_space_restored_at_marker_without_space():
    assert texts(subs("통하려면{{e3}}프로토콜이 필요해요.", "mock")) == ["통하려면 프로토콜이 필요해요."]


def test_marker_with_space_or_at_start_adds_nothing():
    assert texts(subs("{{e1}}먼저 {{e2}}물리 계층이에요.", "mock")) == ["먼저 물리 계층이에요."]


def test_marker_before_punctuation_or_after_open_paren_adds_nothing():
    assert texts(subs("규칙({{e1}}API)을 봐요{{e2}}.", "mock")) == ["규칙(API)을 봐요."]


def test_space_restored_between_sentences():
    assert texts(subs("첫 문장이에요.둘째 문장이에요?셋째예요!", "mock")) == ["첫 문장이에요.", "둘째 문장이에요?", "셋째예요!"]


def test_dot_inside_latin_word_or_number_is_not_a_boundary():
    assert texts(subs("Node.js 버전은 3.5예요.", "mock")) == ["Node.js 버전은 3.5예요."]


def test_whitespace_collapsed_and_newline_is_boundary():
    assert texts(subs("공백이   많은  문장\n다음 줄이에요.", "mock")) == ["공백이 많은 문장", "다음 줄이에요."]


def test_closing_quote_stays_with_sentence():
    assert texts(subs("그는 \"좋아요.\" 라고 했어요.", "mock")) == ["그는 \"좋아요.\"", "라고 했어요."]


# ---------------------------------------------------------------- 줄 나누기


def test_wrap_short_is_one_line_and_long_is_split_near_middle():
    assert wrap("짧은 문장이에요.") == ["짧은 문장이에요."]
    lines = wrap("지도 학습과 비지도 학습, 강화 학습으로 나뉘는데 정답을 주는 방식이 서로 달라요.")
    assert len(lines) == 2 and all(len(x) <= MAX_LINE_CHARS for x in lines)
    assert " ".join(lines) == "지도 학습과 비지도 학습, 강화 학습으로 나뉘는데 정답을 주는 방식이 서로 달라요."


def test_wrap_long_word_without_space_is_cut_at_line_limit():
    assert MAX_LINE_CHARS == 34 and MAX_LINES == 1
    assert wrap("가" * 50) == ["가" * 34, "가" * 16]
    assert wrap("가" * 40, max_line=26) == ["가" * 26, "가" * 14]
    assert wrap("가" * 30 + " 나다", max_line=26) == ["가" * 26, "가" * 4 + " 나다"]


def test_sentence_up_to_34_chars_is_one_cue_of_one_line():
    sentence = "계층을 나누면 문제가 생긴 범위를 빨리 좁혀서 찾아요."
    assert len(sentence) <= 34
    assert subs(sentence, "mock").cues[0]["lines"] == [sentence]


def test_50_char_sentence_becomes_two_one_line_cues_back_to_back():
    sentence = "지도 학습과 비지도 학습, 강화 학습으로 나뉘는데 정답을 주는 방식이 서로 달라요."
    assert 45 <= len(sentence) <= 50
    res = subs(sentence, "mock")
    assert [len(c["lines"]) for c in res.cues] == [1, 1]
    assert all(len(c["lines"][0]) <= MAX_LINE_CHARS for c in res.cues)
    assert " ".join(texts(res)) == sentence
    assert res.cues[0]["end"] == res.cues[1]["start"]  # 사이 공백 한 글자 틈은 이어 붙인다


def test_long_sentence_becomes_several_one_line_cues():
    sentence = "이 문장은 아주 길어서 한 자막에 다 들어가지 않으니까, 쉼표가 있는 곳에서 먼저 나누고 그래도 길면 공백에서 다시 나눠야 해요."
    res = subs(sentence, "mock")
    assert len(res.cues) >= 3
    for c in res.cues:
        assert len(c["lines"]) == 1 and len(c["lines"][0]) <= MAX_LINE_CHARS
    assert " ".join(texts(res)) == sentence
    assert res.cues[0]["lines"][0].endswith(",")  # 가운데 쪽 쉼표에서 먼저 나눔


def test_long_sentence_without_spaces_is_still_split():
    res = subs("가" * 120 + ".", "mock")
    assert all(len(c["lines"]) == 1 and len(c["lines"][0]) <= MAX_LINE_CHARS for c in res.cues)
    assert "".join("".join(c["lines"]) for c in res.cues) == "가" * 120 + "."


# ---------------------------------------------------------------- 시각 (mock, ElevenLabs 모양)


def test_mock_times_follow_char_positions_and_close_small_gaps():
    res = subs("안녕하세요. 반가워요.", "mock")
    # 문장 1: 글자 0~5 (0 ~ 1.08), 문장 2: 글자 7~11 (1.26 ~ 2.16). 틈 0.18 < 0.5 라 앞 자막을 1.26 까지 늘린다
    assert res.cues == [
        {"start": 0.0, "end": 1.26, "lines": ["안녕하세요."]},
        {"start": 1.26, "end": 2.16, "lines": ["반가워요."]},
    ]
    assert res.warnings == []


def test_elevenlabs_shape_with_gaps_zero_length_and_backwards_times():
    text = "첫 문장. 둘째 문장."
    chars = [[0.1, 0.2], [0.2, 0.2], [0.2, 0.3], [0.3, 0.4], [0.4, 0.6],  # "첫 문장." (공백은 길이 0)
             [0.6, 1.5],  # 문장 사이 공백 (긴 쉼)
             [1.5, 1.6], [1.55, 1.6], [1.6, 1.6], [1.6, 1.7], [1.7, 1.8], [1.8, 2.1]]  # "둘째 문장." (겹치는 시각 포함)  # fmt: skip
    assert len(chars) == len(text)
    res = scene_subtitles(text, [], chars, 2.5, None)
    assert res.warnings == []
    assert res.cues == [
        {"start": 0.1, "end": 0.6, "lines": ["첫 문장."]},  # 틈 0.9 >= 0.5 라 그대로
        {"start": 1.5, "end": 2.1, "lines": ["둘째 문장."]},
    ]
    # 시각이 거꾸로 가면(다음 문장 시작 < 앞 자막 끝) 앞 자막 끝 뒤로 민다
    back = [[0.0, 1.0]] * 5 + [[1.0, 1.0]] + [[0.8, 1.2]] * 6
    res = scene_subtitles(text, [], back, 2.0, None)
    assert res.cues[1]["start"] >= res.cues[0]["end"]


def test_fade_clamps_end_and_drops_cues_after_it():
    res = subs("하나예요. 둘이에요.", "mock", clip=1.2)
    assert all(c["end"] <= round(1.2 - FADE_SEC, 3) for c in res.cues)
    assert [c["lines"] for c in res.cues] == [["하나예요."]]


def test_no_timestamps_estimates_by_char_ratio_with_warning():
    res = subs("하나예요. 둘이에요.", None, audio=2.2)
    assert res.warnings == [WARN_ESTIMATED]
    assert res.cues[0]["start"] == 0.0 and res.cues[-1]["end"] == pytest.approx(2.2, abs=0.001)


def test_no_timestamps_and_no_audio_gives_no_subtitles():
    assert subs("하나예요.", None, audio=None).cues == [] and subs("하나예요.", None).warnings == [WARN_NO_TIMING]


def test_length_mismatch_is_treated_as_no_timestamps():
    assert subs("하나예요.", [[0.0, 0.1]], audio=1.0).warnings == [WARN_ESTIMATED]


# ---------------------------------------------------------------- 파일 형식


def test_lecture_cues_add_scene_start_in_ms_and_clamp_to_scene_end():
    a = [{"start": 0.0, "end": 1.26, "lines": ["안녕하세요."]}, {"start": 1.26, "end": 9.0, "lines": ["넘치는 자막"]}]
    b = [{"start": 0.2, "end": 1.0, "lines": ["둘째 씬", "두 줄"]}]
    cues = lecture_cues([(0.0, 3.2, a), (3.2, 5.0, b)])
    assert cues == [
        {"start_ms": 0, "end_ms": 1260, "lines": ["안녕하세요."]},
        {"start_ms": 1260, "end_ms": 3200, "lines": ["넘치는 자막"]},
        {"start_ms": 3400, "end_ms": 4200, "lines": ["둘째 씬", "두 줄"]},
    ]


def test_srt_and_vtt_format():
    cues = [{"start_ms": 0, "end_ms": 1260, "lines": ["안녕하세요."]},
            {"start_ms": 3_723_045, "end_ms": 3_725_000, "lines": ["두 줄", "자막"]}]  # fmt: skip
    assert to_srt(cues) == (
        "1\n00:00:00,000 --> 00:00:01,260\n안녕하세요.\n\n"
        "2\n01:02:03,045 --> 01:02:05,000\n두 줄\n자막\n"
    )
    assert to_vtt(cues) == (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:01.260\n안녕하세요.\n\n"
        "01:02:03.045 --> 01:02:05.000\n두 줄\n자막\n"
    )
    assert to_srt([]) == "" and to_vtt([]) == "WEBVTT\n\n"


# ---------------------------------------------------------------- scene.py


class FakeRender:
    def __init__(self):
        self.props = []

    def __call__(self, props_path, public_dir, out_mp4):
        props = json.loads(props_path.read_text(encoding="utf-8"))
        self.props.append(props)
        out_mp4.write_text(str(props["durationInSeconds"]))

    @staticmethod
    def probe(path):
        d = float(Path(path).read_text())
        return {"video": {"codec": "h264", "width": 1920, "height": 1080, "fps": "30/1", "duration": d},
                "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": d + 0.015}, "duration": d}  # fmt: skip

    @staticmethod
    def concat(clips, list_path, out_mp4, reencode):
        out_mp4.write_text(str(round(sum(d for _, d in clips), 6)))


class NoStampTTS(MockTTS):
    def synthesize(self, text, voice_id, settings):
        r = super().synthesize(text, voice_id, settings)
        return TTSResult(r.audio_bytes, r.duration_sec, None, 0.0)


class GapTTS(MockTTS):
    """ElevenLabs 처럼 문장 끝마다 0.7초 쉼이 있는 타임스탬프."""

    def synthesize(self, text, voice_id, settings):
        r = super().synthesize(text, voice_id, settings)
        stamps, t = [], 0.0
        for ch in text:
            stamps.append(CharTimestamp(ch, t, t + 0.1))
            t += 0.8 if ch == "." else 0.1
        return TTSResult(r.audio_bytes, t, stamps, 0.0)


def _scene(tmp_path, name, tts=None, **kw):
    render = FakeRender()
    run_scene(SCENE_SAMPLE, tmp_path / name, tts=tts or MockTTS(), render=render, **kw)
    return render.props[0], (tmp_path / name / "props.json").read_bytes(), (tmp_path / name / "result.json").read_bytes()


def test_scene_off_props_and_result_unchanged(tmp_path):
    props, raw, result = _scene(tmp_path, "default")
    assert "subtitles" not in props and set(props) == {"template", "title", "bullets", "audioSrc", "durationInSeconds", "cues"}
    _, raw_off, result_off = _scene(tmp_path, "off", subtitles=False)
    assert raw == raw_off and result == result_off


def test_scene_burn_adds_subtitles_as_last_key_and_nothing_else(tmp_path):
    off, _, _ = _scene(tmp_path, "off")
    on, _, _ = _scene(tmp_path, "on", subtitles=True)
    assert list(on)[-1] == "subtitles" and {k: v for k, v in on.items() if k != "subtitles"} == off
    clean = parse_markers(json.loads(SCENE_SAMPLE.read_text(encoding="utf-8"))["script"]).clean_text
    assert " ".join(" ".join(c["lines"]) for c in on["subtitles"]).replace(" ", "") == clean.replace(" ", "")
    assert on["subtitles"][0]["start"] == 0.0
    assert on["subtitles"][-1]["end"] <= round(on["durationInSeconds"] - FADE_SEC, 3)
    assert all(a["end"] <= b["start"] for a, b in zip(on["subtitles"], on["subtitles"][1:]))


def test_scene_burn_from_in_json_flag(tmp_path):
    data = json.loads(SCENE_SAMPLE.read_text(encoding="utf-8"))
    p = tmp_path / "in.json"
    p.write_text(json.dumps({**data, "burnSubtitles": True}, ensure_ascii=False), encoding="utf-8")
    render = FakeRender()
    run_scene(p, tmp_path / "o", tts=MockTTS(), render=render)
    assert render.props[0]["subtitles"]


def test_scene_burn_without_timestamps_estimates_and_warns(tmp_path):
    _scene(tmp_path, "o", tts=NoStampTTS(), subtitles=True)
    result = json.loads((tmp_path / "o" / "result.json").read_text(encoding="utf-8"))
    props = json.loads((tmp_path / "o" / "props.json").read_text(encoding="utf-8"))
    assert props["subtitles"] and f"자막: {WARN_ESTIMATED}" in result["warnings"]


def test_scene_burn_with_elevenlabs_like_pauses(tmp_path):
    props, _, _ = _scene(tmp_path, "o", tts=GapTTS(), subtitles=True)
    subs_ = props["subtitles"]
    assert len(subs_) >= 2 and all(b["start"] - a["end"] >= 0.5 for a, b in zip(subs_, subs_[1:]))  # 쉼에서는 자막이 사라진다


def test_scene_burn_with_pronunciation_replacement_keeps_original_text(tmp_path):
    data = json.loads(SCENE_SAMPLE.read_text(encoding="utf-8"))
    data["script"] = "{{e1}}GET 요청을 보내요. {{e2}}응답이 와요. {{e3}}끝이에요."
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    render = FakeRender()
    run_scene(p, tmp_path / "o", tts=MockTTS(), render=render, subtitles=True)
    assert render.props[0]["subtitles"][0]["lines"] == ["GET 요청을 보내요."]  # 음성은 "겟" 이어도 자막은 원래 글자


# ---------------------------------------------------------------- lecture.py


def _lecture(tmp_path, name, **kw):
    f = FakeRender()
    res = run_lecture(LECTURE_SAMPLE, tmp_path / name, max_seconds=40, min_seconds=15, tts=MockTTS(),
                      render=f, probe=f.probe, concat=f.concat, **kw)  # fmt: skip
    return res, f


def _vtt_cues(text: str) -> list[tuple[float, float]]:
    out = []
    for a, b in re.findall(r"(\d\d:\d\d:\d\d\.\d\d\d) --> (\d\d:\d\d:\d\d\.\d\d\d)", text):
        out.append(tuple(int(x[:2]) * 3600 + int(x[3:5]) * 60 + float(x[6:]) for x in (a, b)))
    return out


def test_lecture_off_writes_no_subtitle_files_or_keys(tmp_path):
    res, f = _lecture(tmp_path, "o")
    assert not list((tmp_path / "o").glob("*.srt")) and not list((tmp_path / "o").glob("*.vtt"))
    assert all("subtitles" not in lec for lec in res["lectures"]) and all("subtitles" not in p for p in f.props)
    assert all("burnSubtitles" not in json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "o" / "scenes").glob("*/in.json"))


def test_lecture_off_is_byte_identical_to_default(tmp_path):
    _lecture(tmp_path, "a")
    _lecture(tmp_path, "b", subtitles="off")
    for rel in ["lectures.json", *[str(p.relative_to(tmp_path / "a")) for p in (tmp_path / "a" / "scenes").glob("*/*.json")]]:
        a = (tmp_path / "a" / rel).read_text(encoding="utf-8").replace(str(tmp_path / "a"), "OUT")
        b = (tmp_path / "b" / rel).read_text(encoding="utf-8").replace(str(tmp_path / "b"), "OUT")
        assert a == b, rel


def test_lecture_file_mode_writes_srt_vtt_with_cumulative_times(tmp_path):
    res, f = _lecture(tmp_path, "o", subtitles="file")
    assert len(res["lectures"]) >= 2  # 강의가 둘 이상이어야 강의별 0초 기준을 확인할 수 있다
    assert all("subtitles" not in p for p in f.props)  # file 은 화면에 그리지 않는다
    for li, lec in enumerate(res["lectures"], 1):
        assert lec["subtitles"]["srt"] == f"lecture_{li}.srt" and lec["subtitles"]["vtt"] == f"lecture_{li}.vtt"
        vtt = (tmp_path / "o" / lec["subtitles"]["vtt"]).read_text(encoding="utf-8")
        srt = (tmp_path / "o" / lec["subtitles"]["srt"]).read_text(encoding="utf-8")
        assert vtt.startswith("WEBVTT\n\n") and srt.startswith("1\n00:00:00,000 --> ")
        cues = _vtt_cues(vtt)
        assert len(cues) == lec["subtitles"]["cue_count"] == srt.count(" --> ")
        assert all(a < b for a, b in cues) and all(p[1] <= q[0] for p, q in zip(cues, cues[1:]))
        # 씬마다 첫 자막은 그 씬의 시작 시각(경계 누적)에서 시작하고, 씬 끝을 넘지 않는다
        for b in lec["scene_boundaries"]:
            inside = [c for c in cues if b["start"] - 0.0005 <= c[0] < b["end"]]
            assert inside and inside[0][0] == pytest.approx(b["start"], abs=0.001)
            assert inside[-1][1] <= b["end"] + 0.0005


def test_lecture_burn_puts_subtitles_in_props_and_files(tmp_path):
    res, f = _lecture(tmp_path, "o", subtitles="burn")
    assert f.props and all(p.get("subtitles") for p in f.props)
    assert all((tmp_path / "o" / lec["subtitles"]["vtt"]).is_file() for lec in res["lectures"])
    # 화면 자막과 파일 자막은 같은 계산: 첫 강의 첫 씬의 자막 수와 첫 자막 시각이 같다
    first = _vtt_cues((tmp_path / "o" / "lecture_1.vtt").read_text(encoding="utf-8"))
    assert first[0] == (f.props[0]["subtitles"][0]["start"], f.props[0]["subtitles"][0]["end"])


def test_lecture_rejects_unknown_subtitle_mode_before_render(tmp_path):
    with pytest.raises(LectureParamError):
        _lecture(tmp_path, "o", subtitles="on")
    assert not (tmp_path / "o").exists()


# ---------------------------------------------------------------- deck_to_video (good_deck, mock 끝까지)

pytestmark_deck = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


def _deck(tmp_path, name, **kw):
    f = FakeRender()
    res = run_deck_to_video(GOOD, tmp_path / name, render=f, probe=f.probe, concat=f.concat, settings=SETTINGS,
                            say=lambda m: None, **kw)  # fmt: skip
    return res, f


def _norm(path: Path, out: Path) -> str:
    text = path.read_text(encoding="utf-8").replace(str(out), "OUT")
    return re.sub(r'"(elapsed_sec|started_at|finished_at)": [^,\n]+', r'"\1": X', text)


@pytestmark_deck
def test_deck_off_outputs_byte_identical_to_default(tmp_path):
    _deck(tmp_path, "a")
    _deck(tmp_path, "b", subtitles="off")
    a, b = tmp_path / "a", tmp_path / "b"
    rels = ["deck_result.json", "4_lecture/lectures.json", *[str(p.relative_to(a)) for p in (a / "4_lecture" / "scenes").glob("*/props.json")]]
    assert len(rels) > 2
    for rel in rels:
        assert _norm(a / rel, a) == _norm(b / rel, b), rel
    assert not list(b.rglob("*.srt")) and not list(b.rglob("*.vtt"))
    sa, sb = (json.loads((d / "status.json").read_text(encoding="utf-8")) for d in (a, b))
    assert sa["stages"]["lecture"]["inputs_key"] == sb["stages"]["lecture"]["inputs_key"]  # 재사용 키도 같다


@pytestmark_deck
def test_deck_good_deck_burn_end_to_end(tmp_path):
    res, f = _deck(tmp_path, "o", subtitles="burn")
    assert set(res) == set(d2v.RESULT_KEYS)  # 맨 위 키는 그대로
    assert f.props and all(p.get("subtitles") for p in f.props)
    lec_json = json.loads((tmp_path / "o" / "4_lecture" / "lectures.json").read_text(encoding="utf-8"))
    for lec, summary in zip(lec_json["lectures"], res["lectures"]):
        assert summary["subtitles"] == {k: f"4_lecture/{lec['subtitles'][k]}" for k in ("srt", "vtt")}
        vtt = (tmp_path / "o" / summary["subtitles"]["vtt"]).read_text(encoding="utf-8")
        srt = (tmp_path / "o" / summary["subtitles"]["srt"]).read_text(encoding="utf-8")
        assert vtt.startswith("WEBVTT\n\n") and re.match(r"1\n\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d\n", srt)
        cues = _vtt_cues(vtt)
        assert all(p[1] <= q[0] for p, q in zip(cues, cues[1:]))
        assert cues[-1][1] <= lec["duration_sec"] + 0.0005
        for b in lec["scene_boundaries"]:  # 씬 경계 누적: 씬마다 첫 자막 = 씬 시작
            inside = [c for c in cues if b["start"] - 0.0005 <= c[0] < b["end"]]
            assert inside and inside[0][0] == pytest.approx(b["start"], abs=0.001)


@pytestmark_deck
def test_deck_turning_subtitles_on_reruns_only_lecture_stage(tmp_path):
    _deck(tmp_path, "o")
    res, f = _deck(tmp_path, "o", subtitles="file")
    assert set(res["reused_stages"]) == {"import", "scenes", "script"}
    assert all("subtitles" in lec for lec in res["lectures"])
    res, _ = _deck(tmp_path, "o", subtitles="file")
    assert "lecture" in res["reused_stages"]


@pytestmark_deck
def test_deck_bad_subtitle_mode_and_cli_choice(tmp_path, capsys):
    with pytest.raises(DeckParamError):
        _deck(tmp_path, "o", subtitles="yes")
    assert not (tmp_path / "o").exists()
    with pytest.raises(SystemExit):
        d2v.main([str(GOOD), "--out", str(tmp_path / "c"), "--subtitles", "on"])
    assert "--subtitles" in capsys.readouterr().err


# ---------------------------------------------------------------- 문장별 음성 구간 (대본 수정 화면의 원래 음성 듣기)


def test_sentence_spans_use_char_times_per_sentence():
    text = "첫 문장이에요. 둘째 문장은 조금 길어요! 셋?"
    chars = [[i * 0.1, i * 0.1 + 0.1] for i in range(len(text))]
    spans = sentence_spans(text, [], chars, None)
    assert [s["text"] for s in spans] == ["첫 문장이에요.", "둘째 문장은 조금 길어요!", "셋?"]
    assert spans[0] == {"text": "첫 문장이에요.", "start": 0.0, "end": 0.8}
    second = text.index("둘째")
    assert spans[1]["start"] == pytest.approx(second * 0.1) and spans[1]["end"] == pytest.approx(text.index("!") * 0.1 + 0.1)
    assert spans[2]["end"] == pytest.approx(len(text) * 0.1)


def test_sentence_spans_do_not_split_long_sentences_and_keep_marker_spaces():
    parsed = parse_markers("먼저{{e1}}포장 단계예요. " + "가" * 80 + ".")
    chars = [[i, i + 1] for i in range(len(parsed.clean_text))]
    spans = sentence_spans(parsed.clean_text, [m.char_index for m in parsed.markers], chars, None)
    assert [s["text"] for s in spans] == ["먼저 포장 단계예요.", "가" * 80 + "."]  # 자막과 달리 긴 문장도 한 덩어리


def test_sentence_spans_estimate_without_char_times():
    text = "하나예요. 둘이에요."
    spans = sentence_spans(text, [], None, 2.0)
    assert len(spans) == 2 and spans[0]["start"] == 0 and spans[1]["end"] == pytest.approx(2.0)
    assert sentence_spans(text, [], [[0, 1]], 2.0)[1]["end"] == pytest.approx(2.0)  # 글자 수가 안 맞아도 어림
    assert sentence_spans(text, [], None, None) == []
    assert sentence_spans("", [], None, 2.0) == []
