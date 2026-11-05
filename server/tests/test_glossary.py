"""용어집(사람이 등록한 읽는 법): 공통 발음 사전 위에 겹쳐 음성 글자만 바꾼다. 실제 API 호출 없음 (mock, 가짜 렌더러)."""

import json
from pathlib import Path

import pytest

from media.cues import parse_markers
from media.speech import (
    GLOSSARY_FILE,
    Lexicon,
    PronunciationError,
    build_lexicon,
    check_glossary,
    job_lexicon,
    load_dictionary,
    to_speech,
)
from pipeline.deck_to_video import DeckParamError
from tests.test_deck_to_video import GOOD, run

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

ELEVEN = {"words": {"ElevenLabs": "일레븐랩스"}}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


def write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- 형식과 겹치기


def test_glossary_words_and_phrases_are_both_optional():
    assert check_glossary({}) == Lexicon({}, {})
    assert check_glossary(ELEVEN).words == {"ElevenLabs": "일레븐랩스"}
    assert check_glossary({"phrases": {"넣을지": "너을지"}}).phrases == {"넣을지": "너을지"}


@pytest.mark.parametrize(
    "bad",
    [
        [],  # 목록
        {"word": {"ElevenLabs": "일레븐랩스"}},  # 키 오타 (words) -> 조용히 빠지지 않게 거절
        {"words": {"일레븐": "일레븐랩스"}},  # words 는 영어로 시작
        {"words": {"ElevenLabs": ""}},  # 빈 발음
        {"words": {"ElevenLabs": "{{e1}}"}},  # 마커 글자
        {"phrases": {"ElevenLabs": "일레븐랩스"}},  # 구절은 한글이나 숫자만
    ],
)
def test_bad_glossary_rejected(bad):
    with pytest.raises(PronunciationError):
        check_glossary(bad)


def test_no_glossary_means_common_dictionary_only():
    assert build_lexicon() is None and build_lexicon(None, None) is None


def test_later_glossary_wins_over_earlier_and_common_dictionary():
    common_word = next(iter(load_dictionary()))  # 공통 사전의 아무 단어 (예: GET)
    user = check_glossary({"words": {common_word: "계정발음", "ElevenLabs": "일레븐 랩스"}})
    job = check_glossary(ELEVEN)
    lex = build_lexicon(user, job)
    assert lex.words[common_word] == "계정발음"  # 계정 용어집 > 공통 사전
    assert lex.words["ElevenLabs"] == "일레븐랩스"  # 이 영상 용어집 > 계정 용어집
    assert set(load_dictionary()) <= set(lex.words)  # 공통 사전의 나머지는 그대로


def test_digest_follows_content():
    a, b = build_lexicon(check_glossary(ELEVEN)), build_lexicon(check_glossary({"words": {"ElevenLabs": "일레븐 랩스"}}))
    assert a.digest() == build_lexicon(check_glossary(ELEVEN)).digest() and a.digest() != b.digest()


# ---------------------------------------------------------------- 음성 글자


def test_glossary_changes_only_speech_text_not_the_script():
    """ElevenLabs 를 '십일랩스'로 읽던 문제: 음성 글자만 '일레븐랩스', 대본(자막) 글자는 그대로."""
    parsed = parse_markers("{{e1}}ElevenLabs로 음성을 만들어요.")
    sp = to_speech(parsed, lexicon=build_lexicon(check_glossary(ELEVEN)))
    assert sp.text == "일레븐랩스로 음성을 만들어요."
    assert parsed.clean_text == "ElevenLabs로 음성을 만들어요."
    assert [(r.word, r.say) for r in sp.replacements] == [("ElevenLabs", "일레븐랩스")]
    assert sp.parsed.markers[0].char_index == 0  # 마커는 바꾼 단어의 음성 시작 위치


def test_without_glossary_word_is_left_for_the_voice_engine():
    sp = to_speech(parse_markers("ElevenLabs로 만들어요."))
    assert sp.text == "ElevenLabs로 만들어요." and sp.replacements == ()


def test_job_lexicon_reads_glossary_file_in_result_folder(tmp_path):
    assert job_lexicon(tmp_path) is None
    write(tmp_path / GLOSSARY_FILE, ELEVEN)
    assert job_lexicon(tmp_path).words["ElevenLabs"] == "일레븐랩스"


# ---------------------------------------------------------------- deck_to_video (mock, 가짜 렌더러)


def speech_texts(out: Path) -> list[str]:
    files = sorted((out / "4_lecture" / "scenes").glob("*/timing.json"))
    return [json.loads(f.read_text(encoding="utf-8"))["speech_text"] for f in files]


def clean_texts(out: Path) -> list[str]:
    files = sorted((out / "4_lecture" / "scenes").glob("*/timing.json"))
    return [json.loads(f.read_text(encoding="utf-8"))["clean_text"] for f in files]


def test_deck_glossary_is_kept_in_result_folder_and_changes_only_speech(tmp_path):
    base, _ = run(tmp_path, out="plain")
    plain_speech = speech_texts(tmp_path / "plain")
    word = "OSI"  # good_deck 의 mock 대본(표지 씬)에 나오는 영어 낱말
    assert any(word in t for t in plain_speech)

    res, _ = run(tmp_path, out="g", glossary=write(tmp_path / "g.json", {"words": {word: "오에스아이"}}))
    out = tmp_path / "g"
    assert json.loads((out / GLOSSARY_FILE).read_text(encoding="utf-8")) == {"words": {word: "오에스아이"}, "phrases": {}}
    speech = speech_texts(out)
    assert not any(word in t for t in speech) and any("오에스아이" in t for t in speech)
    assert clean_texts(out) == clean_texts(tmp_path / "plain")  # 대본·자막 글자는 그대로
    changed = [i for i, (a, b) in enumerate(zip(plain_speech, speech, strict=True)) if a != b]
    assert changed and all(word in plain_speech[i] for i in changed)  # 그 낱말이 든 씬만 바뀐다


def test_changing_glossary_redoes_lecture_stage_and_keeping_it_reuses(tmp_path):
    g = write(tmp_path / "g.json", {"words": {"OSI": "오에스아이"}})
    run(tmp_path, glossary=g)
    res, _ = run(tmp_path)  # --glossary 없이 다시: 결과 폴더의 용어집을 그대로 써서 전부 재사용
    assert "lecture" in res["reused_stages"]
    res, _ = run(tmp_path, glossary=write(tmp_path / "g2.json", {"words": {"OSI": "오 에스 아이"}}))
    assert "lecture" not in res["reused_stages"] and "script" in res["reused_stages"]  # 읽는 법만 바뀌면 대본은 그대로
    assert any("오 에스 아이" in t for t in speech_texts(tmp_path / "out"))


def test_bad_glossary_stops_before_any_stage(tmp_path):
    with pytest.raises(DeckParamError) as e:
        run(tmp_path, glossary=write(tmp_path / "bad.json", {"word": {"OSI": "오에스아이"}}))
    assert e.value.code == "bad_glossary" and not (tmp_path / "out").exists()


def test_no_glossary_keeps_previous_behaviour(tmp_path):
    """용어집이 없으면 결과 폴더에 glossary.json 이 생기지 않고 공통 사전만 쓴다."""
    run(tmp_path)
    assert not (tmp_path / "out" / GLOSSARY_FILE).exists()


# ---------------------------------------------------------------- 장면 수정도 같은 읽는 법


def test_scene_edit_uses_the_glossary_kept_in_result_folder(tmp_path):
    from pipeline.edit_scene import apply_scene_edit
    from tests.test_deck_to_video import FakeRender

    run(tmp_path, glossary=write(tmp_path / "g.json", {"words": {"OSI": "오에스아이"}}))
    out = tmp_path / "out"
    first = json.loads((out / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]
    assert "OSI" in first
    r = FakeRender()
    res = apply_scene_edit(out, 1, {"script": first + " 천천히 함께 볼게요."}, render=r, probe=r.probe, concat=r.concat,
                           say=lambda m: None)  # fmt: skip
    assert res["changed"]
    t1 = json.loads((out / "4_lecture" / "scenes" / "01" / "timing.json").read_text(encoding="utf-8"))
    assert "천천히" in t1["clean_text"] and "OSI" in t1["clean_text"]
    assert "오에스아이" in t1["speech_text"] and "OSI" not in t1["speech_text"]
