"""outline_to_video --subtitles (흐름 B): off 는 예전과 바이트 동일, file·burn 은 3_lecture 의 SRT·VTT, 켜고 끌 때 재사용,
edit_scene(LAYOUT_DOC) 으로 씬을 고치면 자막도 새 대본으로. 가짜 렌더러와 mock TTS 만 쓴다 (실제 API·렌더 없음)."""

import hashlib
import json
import re
from pathlib import Path

import pytest
from pydantic import SecretStr

from pipeline import edit_scene as es
from pipeline import outline_to_video as o2v
from pipeline.deck_to_video import DeckParamError, DeckSettings
from pipeline.outline_to_video import run_outline_to_video
from providers.tts.mock import MockTTS
from tests.test_deck_to_video import FakeRender
from tests.test_outline_to_scenes import make_outline, write_outline
from tests.test_outline_to_scenes import sources_path  # noqa: F401  (fixture)

SETTINGS = DeckSettings(_env_file=None, anthropic_api_key=SecretStr("sk-ant-X"), elevenlabs_api_key=SecretStr("el-X"))
LEC = o2v.STAGE_DIRS["lecture"]
TAIL = " 자막갱신확인문장이에요."  # 씬을 고칠 때 대본 끝(마지막 마커 뒤)에 덧붙인다
VOLATILE = re.compile(r'"(elapsed_sec|started_at|finished_at|updated_at)": [^,\n]+')


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


@pytest.fixture
def outline_path(tmp_path, sources_path):  # noqa: F811
    return write_outline(tmp_path, make_outline(sources_path))


class PropsRender(FakeRender):
    """FakeRender 에 렌더한 props 와 씬 번호를 기록한다."""

    def __init__(self):
        super().__init__()
        self.props: list[dict] = []
        self.scenes: list[int] = []

    def __call__(self, props_path, public_dir, out_mp4):
        super().__call__(props_path, public_dir, out_mp4)
        self.props.append(json.loads(Path(props_path).read_text(encoding="utf-8")))
        self.scenes.append(int(Path(out_mp4).parent.name))


def run(tmp, outline_path, sources_path, out="out", **kw):  # noqa: F811
    render = PropsRender()
    kw.setdefault("settings", SETTINGS)
    kw.setdefault("say", lambda m: None)
    res = run_outline_to_video(outline_path, tmp / out, sources_path=sources_path, render=render, probe=render.probe,
                               concat=render.concat, **kw)  # fmt: skip
    return res, render


def _norm(path: Path, out: Path) -> str:
    return VOLATILE.sub(r'"\1": X', path.read_text(encoding="utf-8").replace(str(out), "OUT"))


def _keys(out: Path) -> dict:
    st = json.loads((out / "status.json").read_text(encoding="utf-8"))
    return {s: st["stages"][s]["inputs_key"] for s in o2v.STAGES}


def _vtt_cues(text: str) -> list[tuple[float, float]]:
    return [tuple(int(x[:2]) * 3600 + int(x[3:5]) * 60 + float(x[6:]) for x in (a, b))
            for a, b in re.findall(r"(\d\d:\d\d:\d\d\.\d\d\d) --> (\d\d:\d\d:\d\d\.\d\d\d)", text)]  # fmt: skip


def _in_jsons(out: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((out / LEC / "scenes").glob("*/in.json"))]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- off = 예전과 같음


def test_off_is_byte_identical_to_default(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="a", pptx=True)
    run(tmp_path, outline_path, sources_path, out="b", pptx=True, subtitles="off")
    a, b = tmp_path / "a", tmp_path / "b"
    rels = ["video_result.json", f"{LEC}/lectures.json",
            *[str(p.relative_to(a)) for p in sorted((a / LEC / "scenes").glob("*/*.json"))]]  # fmt: skip
    assert len(rels) > 10
    for rel in rels:
        assert _norm(a / rel, a) == _norm(b / rel, b), rel
    assert _sha(a / "deck.pptx") == _sha(b / "deck.pptx")
    assert _keys(a) == _keys(b)  # 재사용 키도 같다
    assert not list(b.rglob("*.srt")) and not list(b.rglob("*.vtt"))
    res = json.loads((b / "video_result.json").read_text(encoding="utf-8"))
    assert all("subtitles" not in lec for lec in res["lectures"])
    assert all("burnSubtitles" not in s for s in _in_jsons(b))


# ---------------------------------------------------------------- burn, file


def test_burn_end_to_end_paths_files_and_props(tmp_path, outline_path, sources_path):  # noqa: F811
    off, _ = run(tmp_path, outline_path, sources_path, out="off")
    res, render = run(tmp_path, outline_path, sources_path, subtitles="burn")
    out = tmp_path / "out"
    assert set(res) == set(off)  # 맨 위 키는 그대로
    assert len(render.props) == 9 and all(p.get("subtitles") for p in render.props)
    assert all(s.get("burnSubtitles") is True for s in _in_jsons(out))
    lec_json = json.loads((out / LEC / "lectures.json").read_text(encoding="utf-8"))
    saved = json.loads((out / "video_result.json").read_text(encoding="utf-8"))
    assert saved["lectures"] == res["lectures"]
    for li, (lec, summary) in enumerate(zip(lec_json["lectures"], res["lectures"]), 1):
        assert lec["subtitles"]["srt"] == f"lecture_{li}.srt"
        assert summary["subtitles"] == {"srt": f"{LEC}/lecture_{li}.srt", "vtt": f"{LEC}/lecture_{li}.vtt"}  # 4_lecture 가 아니다
        vtt = (out / summary["subtitles"]["vtt"]).read_text(encoding="utf-8")
        srt = (out / summary["subtitles"]["srt"]).read_text(encoding="utf-8")
        assert vtt.startswith("WEBVTT\n\n") and re.match(r"1\n\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d\n", srt)
        cues = _vtt_cues(vtt)
        assert len(cues) == lec["subtitles"]["cue_count"] == srt.count(" --> ")
        assert all(p[1] <= q[0] for p, q in zip(cues, cues[1:])) and cues[-1][1] <= lec["duration_sec"] + 0.0005
        for b in lec["scene_boundaries"]:  # 씬마다 첫 자막 = 씬 시작 (경계 누적)
            inside = [c for c in cues if b["start"] - 0.0005 <= c[0] < b["end"]]
            assert inside and inside[0][0] == pytest.approx(b["start"], abs=0.001)
    text = (out / "video_result.json").read_text(encoding="utf-8")
    assert "비밀번호는" not in text and str(tmp_path) not in text  # 본문·절대경로 없음 (자막 본문은 srt·vtt 에만)


def test_file_mode_writes_files_but_nothing_on_screen(tmp_path, outline_path, sources_path):  # noqa: F811
    res, render = run(tmp_path, outline_path, sources_path, subtitles="file")
    out = tmp_path / "out"
    assert render.props and all("subtitles" not in p for p in render.props)
    assert all("burnSubtitles" not in s for s in _in_jsons(out))
    for li, lec in enumerate(res["lectures"], 1):
        assert lec["subtitles"] == {"srt": f"{LEC}/lecture_{li}.srt", "vtt": f"{LEC}/lecture_{li}.vtt"}
        assert (out / lec["subtitles"]["srt"]).is_file() and (out / lec["subtitles"]["vtt"]).is_file()


# ---------------------------------------------------------------- 재사용


def test_turning_subtitles_on_reruns_only_lecture_and_off_again(tmp_path, outline_path, sources_path):  # noqa: F811
    off, _ = run(tmp_path, outline_path, sources_path)
    out = tmp_path / "out"
    keys_off = _keys(out)

    res, _ = run(tmp_path, outline_path, sources_path, subtitles="file")
    assert res["reused_stages"] == ["scenes", "script"]
    assert all("subtitles" in lec for lec in res["lectures"])
    keys_file = _keys(out)
    assert {s: keys_file[s] == keys_off[s] for s in o2v.STAGES} == {"scenes": True, "script": True, "lecture": False}

    res, _ = run(tmp_path, outline_path, sources_path, subtitles="file")
    assert res["reused_stages"] == ["scenes", "script", "lecture"]

    res, render = run(tmp_path, outline_path, sources_path, subtitles="burn")  # file -> burn: 화면이 바뀌어 다시 렌더
    assert res["reused_stages"] == ["scenes", "script"] and render.calls == 9

    res, _ = run(tmp_path, outline_path, sources_path)  # 다시 끄면 키와 결과가 처음과 같다
    assert res["reused_stages"] == ["scenes", "script"]
    assert _keys(out) == keys_off
    assert res["lectures"] == off["lectures"] and all("subtitles" not in lec for lec in res["lectures"])


# ---------------------------------------------------------------- 인자


@pytest.mark.parametrize("dry_run", [False, True])
def test_bad_subtitle_mode_is_refused_before_anything(tmp_path, outline_path, sources_path, dry_run):  # noqa: F811
    with pytest.raises(DeckParamError) as e:
        run(tmp_path, outline_path, sources_path, subtitles="on", dry_run=dry_run)
    assert e.value.code == "bad_subtitles"
    assert not (tmp_path / "out").exists()


def test_dry_run_with_subtitles_is_same_as_off(tmp_path, outline_path, sources_path):  # noqa: F811
    lines_off: list[str] = []
    lines_burn: list[str] = []
    off, r_off = run(tmp_path, outline_path, sources_path, dry_run=True, say=lines_off.append)
    burn, r_burn = run(tmp_path, outline_path, sources_path, dry_run=True, subtitles="burn", say=lines_burn.append)
    assert burn == off and lines_burn == lines_off
    assert r_off.calls == r_burn.calls == 0 and not (tmp_path / "out").exists()


def test_pptx_with_burn_is_same_as_off(tmp_path, outline_path, sources_path):  # noqa: F811
    off, _ = run(tmp_path, outline_path, sources_path, out="a", pptx=True)
    burn, _ = run(tmp_path, outline_path, sources_path, out="b", pptx=True, subtitles="burn")
    assert burn["pptx"] == off["pptx"]
    assert _sha(tmp_path / "a" / "deck.pptx") == _sha(tmp_path / "b" / "deck.pptx")


def test_cli_passes_subtitles_and_rejects_unknown(tmp_path, monkeypatch, capsys):
    seen: list[dict] = []
    monkeypatch.setattr(o2v, "run_outline_to_video", lambda *a, **kw: seen.append(kw) or {"dry_run": True})
    base = ["--outline", str(tmp_path / "o.json"), "--out", str(tmp_path / "x"), "--dry-run"]
    assert o2v.main(base) == 0 and o2v.main([*base, "--subtitles", "burn"]) == 0
    assert [kw["subtitles"] for kw in seen] == ["off", "burn"]
    with pytest.raises(SystemExit):
        o2v.main([*base, "--subtitles", "on"])
    assert "--subtitles" in capsys.readouterr().err


# ---------------------------------------------------------------- 씬 수정(#73, edit_scene LAYOUT_DOC) 과 함께


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_scene_edit_refreshes_subtitles_in_doc_layout(tmp_path, outline_path, sources_path, mode):  # noqa: F811
    run(tmp_path, outline_path, sources_path, subtitles=mode)
    out = tmp_path / "out"
    before = json.loads((out / "video_result.json").read_text(encoding="utf-8"))
    srt_before = "".join((out / lec["subtitles"]["srt"]).read_text(encoding="utf-8") for lec in before["lectures"])
    assert TAIL.strip() not in srt_before
    scripts = json.loads((out / "2_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]

    render = PropsRender()
    entry = es.apply_scene_edit(out, 2, {"script": scripts[1]["script"] + TAIL}, tts=MockTTS(), render=render,
                                probe=render.probe, concat=render.concat, say=lambda m: None, layout=es.LAYOUT_DOC)  # fmt: skip
    assert entry["changed"] is True and entry["state"] == "done"

    after = json.loads((out / "video_result.json").read_text(encoding="utf-8"))
    assert after["edits"]["edited_scenes"] == [2]
    for li, lec in enumerate(after["lectures"], 1):  # 흐름 B 폴더 이름 유지
        assert lec["file"] == f"{LEC}/lecture_{li}.mp4"
        assert lec["subtitles"] == {"srt": f"{LEC}/lecture_{li}.srt", "vtt": f"{LEC}/lecture_{li}.vtt"}
    srt_after = "".join((out / lec["subtitles"]["srt"]).read_text(encoding="utf-8") for lec in after["lectures"])
    vtt_after = "".join((out / lec["subtitles"]["vtt"]).read_text(encoding="utf-8") for lec in after["lectures"])
    assert TAIL.strip() in srt_after and TAIL.strip() in vtt_after  # 자막 파일도 새 대본으로
    assert all(s.get("burnSubtitles") is (True if mode == "burn" else None) for s in _in_jsons(out))
    assert render.scenes == [2]  # 고친 씬만 다시 렌더 (나머지는 캐시)
    if mode == "burn":
        assert TAIL.strip() in " ".join(" ".join(c["lines"]) for c in render.props[0]["subtitles"])
    else:
        assert "subtitles" not in render.props[0]
