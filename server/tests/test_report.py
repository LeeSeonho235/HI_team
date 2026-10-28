"""점검 보고서 (pipeline.report): samples 덱과 tmp_path 만 쓴다. 가짜 렌더러, 네트워크 차단, 실제 API 호출 없음."""

import inspect
import json
import re
from pathlib import Path

import pytest
from pydantic import SecretStr

from pipeline import report, slides_to_scenes
from pipeline.deck_to_video import DeckSettings, run_deck_to_video
from pipeline.import_ import import_pptx
from pipeline.report import CODE_TEXT, build_report, render_markdown
from pipeline.script_gen import ScriptOut, template_script
from pipeline.slides_to_scenes import run_slides_to_scenes
from providers.tts.mock import MockTTS

SERVER = Path(__file__).resolve().parents[1]
SAMPLES = SERVER.parent / "samples"
GOOD, BAD = SAMPLES / "good_deck.pptx", SAMPLES / "bad_deck.pptx"
pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

KEY = "sk-ant-SECRET123"
SETTINGS = DeckSettings(_env_file=None, anthropic_api_key=SecretStr(KEY), elevenlabs_api_key=SecretStr("el-SECRET456"))
GUIDE = (
    "slides_to_scenes.py에 경고 코드가 추가/삭제됐어요. server/pipeline/report.py의 CODE_TEXT에 풀이를 추가/삭제하거나 "
    "⑦ 담당(점검 보고서)에게 알려 주세요"
)
SECTIONS = ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


class FakeRender:
    """test_deck_to_video.FakeRender 와 같은 방식: 가짜 mp4 에 길이를 적는다 (Remotion, ffmpeg 없음)."""

    def __call__(self, props_path, public_dir, out_mp4):
        out_mp4.write_text(str(json.loads(props_path.read_text(encoding="utf-8"))["durationInSeconds"]))

    @staticmethod
    def probe(path):
        dur = float(Path(path).read_text())
        return {"video": {"codec": "h264", "width": 1920, "height": 1080, "fps": "30/1", "duration": dur},
                "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": dur + 0.015}, "duration": dur}  # fmt: skip

    @staticmethod
    def concat(clips, list_path, out_mp4, reencode):
        out_mp4.write_text(str(round(sum(d for _, d in clips), 6)))


class PaddedLLM:
    """씬 순서대로 길이를 넘긴 대본을 돌려준다 (재요청까지 같은 씬 2번)."""

    def __init__(self, scripts: list[str]):
        self.scripts, self.calls, self.last_cached = scripts, 0, False

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        return ScriptOut(script=self.scripts[((self.calls - 1) // 2) % len(self.scripts)])


def mock_run(tmp: Path, name: str, deck: Path = GOOD, **kw) -> Path:
    r = FakeRender()
    kw.setdefault("settings", SETTINGS)
    run_deck_to_video(deck, tmp / name, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)
    return tmp / name


def report_text(folder: Path) -> str:
    return render_markdown(build_report(folder))


def body_strings(folder: Path) -> list[str]:
    """보고서에 들어가면 안 되는 본문: 글머리, 씬 제목, 섹션 이름, source_text 앞부분, 대본 문장."""
    out: list[str] = []
    for sc in json.loads((folder / "2_scenes" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]:
        out += [*sc["bullets"], sc["title"], sc["section"], sc.get("source_text", "")[:15], sc.get("label", "")]
    script = folder / "3_script" / "scenes.json"
    if script.is_file():
        for sc in json.loads(script.read_text(encoding="utf-8"))["scenes"]:
            text = re.sub(r"\{\{e\d+\}\}", "", sc.get("script", ""))
            out += [s for s in re.split(r"(?<=[.?!])\s*", text) if len(s) >= 20]
    return [s for s in out if len(s.strip()) >= 2]


# ---------------------------------------------------------------- 내용과 숫자


def test_report_has_all_sections_and_numbers_match_deck_result(tmp_path):
    for name, deck in (("good", GOOD), ("bad", BAD)):
        folder = mock_run(tmp_path, name, deck)
        rep = build_report(folder)
        res = json.loads((folder / "deck_result.json").read_text(encoding="utf-8"))
        st = res["stages"]["scenes"]
        s = rep["summary"]
        assert (s["scenes"], s["skipped_slides"], s["skipped_reasons"], s["warning_count"]) == (
            st["scene_count"], st["skipped_slides"], st["skipped_reasons"], st["warning_count"])  # fmt: skip
        assert rep["templates"] == st["templates"] and rep["themes"] == st["themes"]
        assert s["lecture_count"] == len(res["lectures"]) and s["total_duration_sec"] == res["total_duration_sec"]
        assert [lec["duration_sec"] for lec in rep["lectures"]] == [lec["duration_sec"] for lec in res["lectures"]]
        assert s["length_warning_scenes"] == 0 and rep["unknown_codes"] == []
        text = render_markdown(rep)
        for head in SECTIONS:
            assert head in text, (name, head)


def test_skipped_slides_show_reason_in_plain_korean(tmp_path):
    text = report_text(mock_run(tmp_path, "bad", BAD))
    assert "**건너뜀**: " + CODE_TEXT["complex_shapes"] in text and "`complex_shapes`" in text
    assert CODE_TEXT["table_slide"] in text
    assert CODE_TEXT["split_scenes"] in text and "슬라이드 3" in text


def test_report_has_no_body_text_or_section_names(tmp_path):
    for name, deck in (("good", GOOD), ("bad", BAD)):
        folder = mock_run(tmp_path, name, deck)
        text = report_text(folder)
        for s in body_strings(folder):
            assert s not in text, (name, s)


def test_report_has_no_absolute_paths_or_keys(tmp_path):
    folder = mock_run(tmp_path, "good")
    text = report_text(folder)
    assert str(tmp_path) not in text and str(SERVER) not in text
    for bad in ("/home", "/tmp", "/dev/shm", "/Users", "\\", KEY, "el-SECRET456", "sk-ant", "xi-api"):
        assert bad not in text, bad


def test_mock_voice_duration_is_marked_estimated(tmp_path):
    text = report_text(mock_run(tmp_path, "mock"))
    assert "추정" in text and "mock 음성" in text
    real = report_text(mock_run(tmp_path, "real", tts_mode="real", voice="V1", tts=MockTTS(), yes=True))
    assert "추정" not in real


def test_dry_run_folder_reports_conversion_only(tmp_path):
    run_deck_to_video(GOOD, tmp_path / "dry", dry_run=True, settings=SETTINGS, say=lambda m: None)
    rep = build_report(tmp_path / "dry")
    text = render_markdown(rep)
    assert rep["lectures"] is None and rep["length_warnings"] is None
    for head in SECTIONS:
        assert head in text
    assert "대본·강의 단계 전" in text and rep["summary"]["scenes"] == 7


def test_length_warning_scenes_are_listed(tmp_path):
    imp = import_pptx(GOOD, tmp_path / "pre_imp")
    run_slides_to_scenes(imp, tmp_path / "pre_sc", llm=None, model_label="mock", say=lambda m: None)
    scenes = json.loads((tmp_path / "pre_sc" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    llm = PaddedLLM([template_script(sc) + " 이 문장은 길이를 늘리기 위한 문장이에요." * 12 for sc in scenes])
    folder = mock_run(tmp_path, "long", llm_mode="real", llm=llm, yes=True, allow_length_warning=True)
    rep = build_report(folder)
    res = json.loads((folder / "deck_result.json").read_text(encoding="utf-8"))
    assert rep["summary"]["length_warning_scenes"] == res["stages"]["script"]["length_warning_scenes"] >= 1
    first = rep["length_warnings"][0]
    assert first["slide"] is not None and first["template"] and first["kinds"]
    assert f"| {first['scene']} | {first['slide']} |" in render_markdown(rep)


def test_folder_without_status_is_refused(tmp_path, capsys):
    assert report.main([str(tmp_path)]) == 1
    assert "status.json" in capsys.readouterr().err


# ---------------------------------------------------------------- 알 수 없는 코드와 코드 목록


def test_unknown_code_is_marked_and_exit_code_stays_zero(tmp_path, capsys):
    run_deck_to_video(GOOD, tmp_path / "dry", dry_run=True, settings=SETTINGS, say=lambda m: None)
    plan_path = tmp_path / "dry" / "2_scenes" / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["slides"][1]["warnings"].append({"code": "brand_new_code", "count": 1})
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "r.md"
    assert report.main([str(tmp_path / "dry"), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "알 수 없는 코드" in text and "`brand_new_code`" in text
    assert "brand_new_code" in capsys.readouterr().err


ACTIONS = {"converted", "skipped", "merged_into_intro"}


def source_codes() -> set[str]:
    """slides_to_scenes.py 소스에서 경고 코드와 건너뜀 사유를 뽑는다 (모듈은 고치지 않는다).

    "code": "x" (슬라이드 경고, 전체 경고), .skip("x", ...) (건너뜀 사유. 경고 인자가 있으면 같은 코드가 경고도 된다),
    ....reason = "x" (표지 cover, cover_only. action 값은 뺀다).
    """
    src = inspect.getsource(slides_to_scenes)
    codes = set(re.findall(r'"code":\s*"([a-z_]+)"', src))
    for args in re.findall(r"\.skip\(([^)]*)\)", src):
        codes |= set(re.findall(r'"([a-z_]+)"', args))
    for rhs in re.findall(r"^[ \t]*[\w., \t]*\.reason\b[\w., \t]*=(?!=)\s*(.+)$", src, re.M):
        codes |= set(re.findall(r'"([a-z_]+)"', rhs)) - ACTIONS
    return codes


def _diff_message(added: set[str], removed: set[str]) -> str:
    return f"{GUIDE}\n추가된 코드(CODE_TEXT에 없음): {sorted(added)}\n삭제된 코드(소스에 없음): {sorted(removed)}"


def test_source_scan_finds_known_codes():
    codes = source_codes()  # 검색 규칙 자체가 깨지지 않았는지 (대표 코드가 잡히는지)
    assert {"complex_shapes", "no_title", "no_text", "cover", "cover_only", "split_scenes", "template_run"} <= codes


def test_code_text_matches_slides_to_scenes_source():
    codes, known = source_codes(), set(CODE_TEXT)
    added, removed = codes - known, known - codes
    assert not added and not removed, _diff_message(added, removed)


@pytest.mark.parametrize("style", ["classic", "explainer"])
def test_codes_in_real_sample_plans_are_all_known(tmp_path, style):
    seen: set[str] = set()
    for deck in (GOOD, BAD):
        imp = import_pptx(deck, tmp_path / deck.stem / "imp")
        plan = run_slides_to_scenes(imp, tmp_path / deck.stem / "sc", llm=None, model_label="mock", say=lambda m: None, style=style)
        seen |= {sl["reason"] for sl in plan["slides"] if sl.get("reason")}
        seen |= {w["code"] for sl in plan["slides"] for w in sl["warnings"]} | {w["code"] for w in plan["warnings"]}
    added = seen - set(CODE_TEXT)
    assert not added, _diff_message(added, set())
