"""읽는 법 확인이 필요한 낱말 찾기 (media.pron_check, pipeline.pron_check). 외부 호출 없음."""

import json
from pathlib import Path

import pytest

from media.pron_check import find_unsure_words, kind_of, spell_hint
from media.speech import GLOSSARY_FILE, build_lexicon, check_glossary, load_dictionary
from pipeline.pron_check import check_target, format_table, main


def words(scripts, lexicon=None):
    return {u.word: u for u in find_unsure_words(scripts, lexicon)}


@pytest.mark.parametrize(
    ("word", "kind", "hint"),
    [
        ("KPI", "acronym", "케이피아이"),
        ("B2B", "alnum", "비투비"),
        ("MP3", "alnum", "엠피쓰리"),
        ("ElevenLabs", "mixed", None),  # 이름은 추천하지 않는다 (십일랩스처럼 엉뚱하게 읽힐 수 있는 대표 사례)
        ("MLOps", "mixed", None),
        ("cloud", "word", None),
    ],
)
def test_kind_and_hint(word, kind, hint):
    assert kind_of(word) == kind and spell_hint(word) == hint


def test_finds_english_left_after_dictionary_and_counts_scenes():
    found = words(["{{e1}}ElevenLabs로 KPI를 봐요.", "다시 KPI예요.", "영어가 없어요."])
    assert list(found) == ["KPI", "ElevenLabs"]  # 많이 나온 순
    assert found["KPI"].count == 2 and found["KPI"].scenes == [1, 2]
    assert found["ElevenLabs"].scenes == [1]


def test_common_dictionary_words_are_not_listed():
    common = next(iter(load_dictionary()))  # 예: GET
    assert common not in words([f"{common} 요청을 보내요."])


def test_glossary_words_are_not_listed():
    lex = build_lexicon(check_glossary({"words": {"ElevenLabs": "일레븐랩스"}}))
    assert "ElevenLabs" not in words(["ElevenLabs로 만들어요."], lex)


def test_word_boundaries_and_markers():
    found = words(["{{e2}}B2B와HTTP2,MLOps를 써요."])  # 마커 안의 e2 는 대본 글자가 아니다
    assert "e2" not in found and {"B2B", "HTTP2", "MLOps"} <= set(found)


def test_no_english_gives_empty_list():
    assert find_unsure_words(["한국어만 있어요."]) == []
    assert format_table([])[0].startswith("읽는 법을 확인할 영어 낱말이 없어요")


# ---------------------------------------------------------------- 결과 폴더와 명령


def make_result(tmp_path: Path, glossary: dict | None = None) -> Path:
    out = tmp_path / "run"
    (out / "3_script").mkdir(parents=True)
    scenes = [{"template": "title_bullets", "title": "제목", "bullets": ["항목"], "script": "{{e1}}항목은 ElevenLabs와 KPI예요.",
               "voice_id": "mock"}]  # fmt: skip
    (out / "3_script" / "scenes.json").write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    if glossary is not None:
        (out / GLOSSARY_FILE).write_text(json.dumps(glossary, ensure_ascii=False), encoding="utf-8")
    return out


def test_result_folder_uses_its_glossary(tmp_path):
    assert [u.word for u in check_target(make_result(tmp_path))] == ["ElevenLabs", "KPI"]
    out = make_result(tmp_path / "g", {"words": {"ElevenLabs": "일레븐랩스"}})
    assert [u.word for u in check_target(out)] == ["KPI"]


def test_cli_writes_table(tmp_path, capsys):
    out = make_result(tmp_path)
    assert main([str(out), "--out", str(tmp_path / "t.md")]) == 0
    table = (tmp_path / "t.md").read_text(encoding="utf-8")
    assert "| KPI | 대문자 약어 | 케이피아이 | 1 | 1 |" in table and "| ElevenLabs | 대소문자 섞인 이름 | - |" in table


def test_cli_missing_script_is_an_error(tmp_path, capsys):
    assert main([str(tmp_path)]) == 1
    assert "scenes.json" in capsys.readouterr().err
