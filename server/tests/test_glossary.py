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


# ---------------------------------------------------------------- 읽는 법만 고치기 (apply_glossary_edit)


def built(tmp_path) -> Path:
    run(tmp_path)
    return tmp_path / "out"


def glossary_edit(out, entries, render=None, **kw):
    from pipeline.edit_scene import apply_glossary_edit
    from tests.test_edit_scene import CountingRender

    r = render or CountingRender()
    res = apply_glossary_edit(out, entries, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)
    return res, r


def timing(out, n):
    return json.loads((out / "4_lecture" / "scenes" / f"{n:02d}" / "timing.json").read_text(encoding="utf-8"))


def test_reading_only_change_rerenders_only_scenes_with_the_word(tmp_path):
    out = built(tmp_path)
    before = timing(out, 1)["clean_text"]
    res, r = glossary_edit(out, {"OSI": "오에스아이"})
    assert res["changed"] and res["kind"] == "glossary" and res["scenes"] == [1]
    assert r.scenes == [1] and res["rendered_scenes"] == [1]  # 나머지 씬은 캐시
    assert timing(out, 1)["clean_text"] == before  # 대본·자막 글자는 그대로
    assert "오에스아이" in timing(out, 1)["speech_text"]
    assert json.loads((out / GLOSSARY_FILE).read_text(encoding="utf-8")) == {"words": {"OSI": "오에스아이"}, "phrases": {}}
    hist = (out / "edits" / "history.json").read_text(encoding="utf-8")
    assert "OSI" not in hist and "오에스아이" not in hist  # 기록에는 숫자와 씬 번호만
    assert json.loads((out / "edits" / "glossary" / "0001.json").read_text(encoding="utf-8"))["entries"] == {"OSI": "오에스아이"}
    result = json.loads((out / "deck_result.json").read_text(encoding="utf-8"))
    assert result["edits"]["edited_scenes"] == [1]


def test_removing_a_reading_goes_back_and_word_not_in_script_is_only_saved(tmp_path):
    out = built(tmp_path)
    res, r = glossary_edit(out, {"ElevenLabs": "일레븐랩스"})  # 지금 대본에는 없는 낱말: 저장만
    assert res["changed"] is False and r.scenes == [] and res["scenes"] == []
    assert not (out / "edits" / "history.json").exists()
    assert job_lexicon(out).words["ElevenLabs"] == "일레븐랩스"
    glossary_edit(out, {"OSI": "오에스아이"})
    res, r = glossary_edit(out, {"OSI": None})
    assert res["scenes"] == [1] and r.scenes == [1] and "OSI" in timing(out, 1)["speech_text"]
    assert json.loads((out / GLOSSARY_FILE).read_text(encoding="utf-8"))["words"] == {"ElevenLabs": "일레븐랩스"}


def test_dry_run_writes_nothing(tmp_path):
    from tests.test_edit_scene import snapshot

    out = built(tmp_path)
    snap = snapshot(out)
    res, r = glossary_edit(out, {"OSI": "오에스아이"}, dry_run=True)
    assert res["dry_run"] and res["scenes"] == [1] and r.scenes == [] and snapshot(out) == snap


def test_bad_reading_is_rejected_before_any_change(tmp_path):
    from pipeline.edit_scene import EditError

    out = built(tmp_path)
    with pytest.raises(EditError) as e:
        glossary_edit(out, {"OSI": "{{e1}}"})
    assert e.value.code == "glossary_invalid" and not (out / GLOSSARY_FILE).exists()
    with pytest.raises(EditError) as e:
        glossary_edit(out, {})
    assert e.value.code == "glossary_empty"


def test_failed_rerender_restores_the_glossary(tmp_path):
    from pipeline.edit_scene import EditError
    from tests.test_edit_scene import CountingRender

    out = built(tmp_path)
    with pytest.raises(EditError) as e:
        glossary_edit(out, {"OSI": "오에스아이"}, render=CountingRender(fail_on=1))
    assert e.value.code == "render_failed" and not (out / GLOSSARY_FILE).exists()
    hist = json.loads((out / "edits" / "history.json").read_text(encoding="utf-8"))
    assert hist["edits"][-1]["state"] == "failed" and hist["edits"][-1]["kind"] == "glossary"


def test_script_edit_still_works_after_a_glossary_edit(tmp_path):
    from pipeline.edit_scene import apply_scene_edit
    from tests.test_edit_scene import CountingRender

    out = built(tmp_path)
    glossary_edit(out, {"OSI": "오에스아이"})
    first = json.loads((out / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]
    r = CountingRender()
    res = apply_scene_edit(out, 1, {"script": first + " 천천히 볼게요."}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None)
    assert res["changed"] and "오에스아이" in timing(out, 1)["speech_text"]
    result = json.loads((out / "deck_result.json").read_text(encoding="utf-8"))
    assert result["edits"]["count"] == 2 and result["edits"]["edited_scenes"] == [1]


def test_cli_word_option(tmp_path, monkeypatch, capsys):
    from pipeline import edit_scene as es
    from tests.test_edit_scene import CountingRender

    out = built(tmp_path)
    r = CountingRender()
    real = es.apply_glossary_edit
    monkeypatch.setattr(es, "apply_glossary_edit", lambda o, e, **kw: real(o, e, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw))
    assert es.main([str(out), "--word", "OSI=오에스아이"]) == 0
    assert "읽는 법 1개 등록" in capsys.readouterr().out and r.scenes == [1]
    assert es.main([str(out), "--word", "OSI"]) == 1  # = 없음
    with pytest.raises(SystemExit):
        es.main([str(out), "--word", "OSI=오", "--scene", "1"])  # 대본 수정과 섞을 수 없다


# ---------------------------------------------------------------- 대소문자 묶기


def test_glossary_word_applies_to_other_cases_but_common_dictionary_stays_case_sensitive():
    lex = build_lexicon(check_glossary(ELEVEN))
    for w in ("ElevenLabs", "ELEVENLABS", "elevenlabs", "Elevenlabs"):
        assert to_speech(parse_markers(f"{w}로 만들어요."), lexicon=lex).text == "일레븐랩스로 만들어요."
    assert to_speech(parse_markers("eLeVeNlAbS"), lexicon=lex).text == "eLeVeNlAbS"  # 섞인 표기는 직접 등록
    common = next(iter(load_dictionary()))  # 예: GET
    assert common.lower() not in lex.words or load_dictionary().get(common.lower()) == lex.words[common.lower()]  # 공통 사전은 묶지 않는다


def test_explicit_case_entry_and_common_word_win_over_variants():
    common = next(iter(load_dictionary()))  # 예: GET (겟)
    g = check_glossary({"words": {"Api": "아피", "API": "에이피아이", common.capitalize(): "직접"}})
    lex = build_lexicon(g)
    assert lex.words["API"] == "에이피아이" and lex.words["Api"] == "아피" and lex.words["api"] in ("아피", "에이피아이")
    assert lex.words[common] == load_dictionary()[common]  # Get 을 등록해도 공통 사전의 GET 은 그대로


# ---------------------------------------------------------------- 숫자·기호 표기 등록


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("1:1 미팅", "일대일 미팅"), ("1:10 비율", "1:10 비율"), ("11:1", "11:1"), ("1:1:2", "1:1:2"),
        ("v2.0 출시", "버전 이 점 영 출시"), ("v2.0.1", "v2.0.1"), ("3.5x 빨라요", "삼 점 오 배 빨라요"), ("13.5x", "13.5x"),
    ],
)
def test_number_token_entries_replace_only_whole_tokens(text, want):
    lex = build_lexicon(check_glossary({"phrases": {"1:1": "일대일", "v2.0": "버전 이 점 영", "3.5x": "삼 점 오 배"}}))
    assert to_speech(parse_markers(text), lexicon=lex).text == want


def test_split_entries_sends_number_tokens_to_phrases():
    from pipeline.edit_scene import split_entries

    assert split_entries({"ElevenLabs": "일레븐랩스", "v2.0": "버전 이", "1:1": "일대일", "넣으면": "너으면"}) == {
        "words": {"ElevenLabs": "일레븐랩스"}, "phrases": {"v2.0": "버전 이", "1:1": "일대일", "넣으면": "너으면"},
    }  # fmt: skip
