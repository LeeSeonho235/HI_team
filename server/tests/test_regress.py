"""회귀 세트 (pipeline.regress): samples 두 덱을 tmp_path 로 복사해 쓴다 (tmp/decks 에 기대지 않음). --dry-run, mock, 네트워크 차단."""

import json
import re
import shutil
from pathlib import Path

import pytest

from pipeline import regress
from pipeline.regress import compare

SERVER = Path(__file__).resolve().parents[1]
SAMPLES = SERVER.parent / "samples"
GOOD, BAD = SAMPLES / "good_deck.pptx", SAMPLES / "bad_deck.pptx"
pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


@pytest.fixture
def decks(tmp_path) -> Path:
    d = tmp_path / "decks"
    d.mkdir()
    for p in (GOOD, BAD):
        shutil.copy(p, d / p.name)
    return d


def run(decks: Path, baseline: Path, *extra: str) -> int:
    return regress.main([str(decks), "--baseline", str(baseline), *extra])


def test_update_then_compare_is_same_for_two_decks(decks, tmp_path, capsys):
    base = tmp_path / "rg" / "baseline.json"
    assert run(decks, base, "--update") == 0
    data = json.loads(base.read_text(encoding="utf-8"))
    assert set(data["decks"]) == {"good_deck.pptx", "bad_deck.pptx"} and data["style"] == "classic"
    assert data["decks"]["good_deck.pptx"]["scenes"] == 7 and data["decks"]["bad_deck.pptx"]["skipped_slides"] == 2
    capsys.readouterr()
    assert run(decks, base) == 0
    assert "달라진 점 없음 (덱 2개" in capsys.readouterr().out


def test_changed_numbers_exit_1_with_table_and_baseline_untouched(decks, tmp_path, capsys):
    base = tmp_path / "baseline.json"
    run(decks, base, "--update")
    data = json.loads(base.read_text(encoding="utf-8"))
    data["decks"]["good_deck.pptx"]["scenes"] = 99
    data["decks"]["bad_deck.pptx"]["templates"]["cards"] = 42
    data["decks"]["bad_deck.pptx"]["skipped_reasons"]["code_slide"] = 1
    base.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    before = base.read_bytes()
    capsys.readouterr()
    assert run(decks, base, "--table", str(tmp_path / "t.md")) == 1
    out = capsys.readouterr().out
    assert "| good_deck.pptx | 씬 수 | 99 | 7 |" in out
    assert "| bad_deck.pptx | 템플릿 cards | 42 |" in out and "| bad_deck.pptx | 건너뜀 code_slide | 1 | 0 |" in out
    assert "달라진 덱 2개 / 전체 2개" in out
    assert base.read_bytes() == before  # 비교는 기준 파일을 고치지 않는다
    assert (tmp_path / "t.md").read_text(encoding="utf-8").strip() in out


def test_new_and_missing_decks_are_reported(decks, tmp_path, capsys):
    base = tmp_path / "baseline.json"
    run(decks, base, "--update")
    shutil.copy(GOOD, decks / "extra.pptx")
    (decks / "bad_deck.pptx").unlink()
    capsys.readouterr()
    assert run(decks, base) == 1
    out = capsys.readouterr().out
    assert "| extra.pptx | 새 덱 | – | 있음 |" in out and "| bad_deck.pptx | 없어진 덱 | 있음 | – |" in out


def test_missing_baseline_or_style_mismatch_exit_2(decks, tmp_path, capsys):
    base = tmp_path / "baseline.json"
    assert run(decks, base) == 2 and "--update" in capsys.readouterr().err
    run(decks, base, "--update")
    assert run(decks, base, "--style", "explainer") == 2
    assert "스타일" in capsys.readouterr().err


def test_empty_deck_folder_exit_2(tmp_path):
    (tmp_path / "none").mkdir()
    assert run(tmp_path / "none", tmp_path / "b.json", "--update") == 2 and not (tmp_path / "b.json").exists()


def test_baseline_has_only_numbers_codes_names_and_hashes(decks, tmp_path):
    base = tmp_path / "baseline.json"
    run(decks, base, "--update")
    text = base.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and str(SERVER) not in text and not re.search(r'"/(home|tmp|var|Users|dev)', text)
    for rec in json.loads(text)["decks"].values():
        assert set(rec) == {"sha256", "slides", "scenes", "templates", "skipped_slides", "skipped_reasons"}
        assert re.fullmatch(r"[0-9a-f]{64}", rec["sha256"])
        assert all(isinstance(v, int) for v in [rec["slides"], rec["scenes"], rec["skipped_slides"], *rec["templates"].values()])


def test_work_folder_is_removed_after_run(decks, tmp_path):
    base = tmp_path / "rg" / "baseline.json"
    run(decks, base, "--update")
    run(decks, base)
    assert not (tmp_path / "rg" / "work").exists()
    assert sorted(p.name for p in (tmp_path / "rg").iterdir()) == ["baseline.json"]


def test_compare_reports_hash_change_and_errors():
    rec = {"sha256": "a" * 64, "slides": 3, "scenes": 3, "templates": {"cards": 3}, "skipped_slides": 0, "skipped_reasons": {}}
    base = {"decks": {"x.pptx": rec, "y.pptx": rec}}
    now = {"decks": {"x.pptx": {**rec, "sha256": "b" * 64}, "y.pptx": {"error": "input_missing"}}}
    rows = compare(base, now)
    assert ("x.pptx", "파일 해시", "바뀜", "덱 파일이 바뀌어 차이가 코드 때문이 아닐 수 있음") in rows
    assert ("y.pptx", "실행 오류", "없음", "input_missing") in rows
    assert compare(base, base) == []
