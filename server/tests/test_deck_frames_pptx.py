"""PPT로 만들기 결과의 PPT 받기: 장면 마지막 화면 슬라이드 + 노트에 대본. 가짜 ffmpeg 실행기만 쓴다."""

import io
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image
from pptx import Presentation

from api import deck_frames_pptx as dfp


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (32, 18), (200, 30, 60)).save(buf, "PNG")
    return buf.getvalue()


PNG = png_bytes()


def runner(calls, boom=None):
    def run(cmd, *, cwd, timeout):
        calls.append(cmd)
        if boom:
            raise boom
        Path(cmd[-1]).write_bytes(PNG)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


def make_job(tmp_path, scripts=("첫 장면 대본", "둘째 {{e1}}장면", "셋째")):
    job = tmp_path / "job"
    (job / "3_script").mkdir(parents=True)
    (job / "3_script" / "scenes.json").write_text(json.dumps({"scenes": [{"script": s} for s in scripts]}, ensure_ascii=False))
    lec = job / "4_lecture"
    for n in (1, 2, 3):
        (lec / "scenes" / f"{n:02d}").mkdir(parents=True)
        (lec / "scenes" / f"{n:02d}" / "clip.mp4").write_bytes(b"mp4")
    info = {"lectures": [{"scenes": [{"scene": 1, "dir": "scenes/01"}, {"scene": 2, "dir": "scenes/02"}]},
                         {"scenes": [{"scene": 3, "dir": "scenes/03"}]}]}  # fmt: skip
    (lec / "lectures.json").write_text(json.dumps(info))
    return job


def test_builds_one_picture_slide_per_scene_with_script_notes(tmp_path):
    job, calls = make_job(tmp_path), []
    out = dfp.pptx_file(job, runner=runner(calls))
    assert out == job / dfp.PPTX_NAME and len(calls) == 3
    assert calls[0][:3] == ["npx", "remotion", "ffmpeg"] and calls[0][calls[0].index("-sseof") + 1] == "-0.3"
    prs = Presentation(str(out))
    assert len(prs.slides) == 3
    for slide in prs.slides:
        (pic,) = list(slide.shapes)
        assert pic.shape_type == 13 and pic.width == prs.slide_width and pic.height == prs.slide_height  # 13 = PICTURE
    notes = [s.notes_slide.notes_text_frame.text for s in prs.slides]
    assert notes[0] == "첫 장면 대본" and notes[1] == "둘째 장면" and notes[2] == "셋째"
    assert not [p for p in job.iterdir() if p.name.startswith("frames-")]  # 임시 폴더는 지운다


def test_reuses_the_file_until_a_script_or_clip_changes(tmp_path):
    job, calls = make_job(tmp_path), []
    dfp.pptx_file(job, runner=runner(calls))
    dfp.pptx_file(job, runner=runner(calls))
    assert len(calls) == 3  # 그대로면 다시 만들지 않는다
    (job / "3_script" / "scenes.json").write_text(json.dumps({"scenes": [{"script": "고친 대본"}, {"script": "b"}, {"script": "c"}]}, ensure_ascii=False))
    out = dfp.pptx_file(job, runner=runner(calls))
    assert len(calls) == 6 and Presentation(str(out)).slides[0].notes_slide.notes_text_frame.text == "고친 대본"


def test_failure_keeps_the_old_file(tmp_path):
    job = make_job(tmp_path)
    out = dfp.pptx_file(job, runner=runner([]))
    old = out.read_bytes()
    (job / "3_script" / "scenes.json").write_text(json.dumps({"scenes": [{"script": "x"}] * 3}))
    for boom in (subprocess.TimeoutExpired("x", 1), OSError("no npx")):
        with pytest.raises(dfp.FramesPptxError):
            dfp.pptx_file(job, runner=runner([], boom=boom))
    assert out.read_bytes() == old


@pytest.mark.parametrize("entry", [{"scene": 1, "dir": "../../x"}, {"scene": "1", "dir": "scenes/01"}, {"scene": 9, "dir": "scenes/09"}])
def test_rejects_bad_or_missing_scene_entries(tmp_path, entry):
    job = make_job(tmp_path)
    (job / "4_lecture" / "lectures.json").write_text(json.dumps({"lectures": [{"scenes": [entry]}]}))
    with pytest.raises(dfp.FramesPptxError):
        dfp.pptx_file(job, runner=runner([]))


def test_missing_lecture_info_is_an_error(tmp_path):
    with pytest.raises(dfp.FramesPptxError):
        dfp.pptx_file(tmp_path, runner=runner([]))

