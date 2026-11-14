"""흐름 A(PPT로 만들기) 결과의 PPT 받기: 장면마다 영상의 마지막 화면을 슬라이드 한 장에 꽉 채우고, 노트에 지금 대본을 넣는다.

영상 장면은 렌더러가 그려 바로 영상으로 찍으므로 PPTX 원본이 없다. 그래서 글자를 고칠 수 없는 사진 슬라이드로 만든다 (노트의 대본은 고칠 수 있다).
받기를 누를 때 만든다. 장면 영상·대본이 그대로면 작업 폴더에 만들어 둔 파일을 다시 쓴다 (대본 수정 뒤에는 새로 만든다).
ffmpeg 는 렌더러에 들어 있는 것(`npx remotion ffmpeg`)을 쓰고 장면마다 제한 시간을 둔다. 외부 서비스 호출은 없다.
"""

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu

from api.thumbnail import RENDERER_DIR
from core.proc import run_limited
from pipeline.deck_to_video import STAGE_DIRS
from pipeline.scenes_to_pptx import notes_text

log = logging.getLogger("api.deck_frames_pptx")

PPTX_NAME = "frames.pptx"
KEY_VERSION = "frames-v2"  # 만드는 방식이 바뀌면 올린다 (11/15 잠깐 쓴 원본 슬라이드 사진 파일을 다시 만들게)
KEY_NAME = "frames.pptx.key"
FRAME_TIMEOUT_SEC = 30.0
FROM_END_SEC = 0.3  # 마지막 화면 (장면이 끝나기 직전: 모든 글이 나온 뒤)
SLIDE_W, SLIDE_H = Emu(12192000), Emu(6858000)  # 16:9 (13.333 x 7.5 인치)
SCENE_DIR_RE = re.compile(r"scenes/[0-9]{2,3}")
Runner = Callable[..., object]
_LOCKS: dict[str, threading.Lock] = {}  # 작업마다 한 번에 하나만 만든다 (여러 번 눌러도 ffmpeg 를 겹쳐 돌리지 않게)
_LOCKS_GUARD = threading.Lock()


class FramesPptxError(Exception):
    """PPT 를 만들 수 없다 (영상·대본이 없거나 화면을 뽑지 못함). 메시지에 대본을 넣지 않는다."""


def _clips(job_dir: Path) -> list[tuple[int, Path]]:
    """강의 순서대로 (장면 번호, clip.mp4). 작업 폴더 밖이나 링크는 받지 않는다."""
    lecture_dir = job_dir / STAGE_DIRS["lecture"]
    try:
        info = json.loads((lecture_dir / "lectures.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FramesPptxError("lectures.json") from e
    root = lecture_dir.resolve()
    out = []
    for lec in info.get("lectures") or []:
        for sc in lec.get("scenes") or []:
            n, rel = sc.get("scene"), sc.get("dir")
            if not isinstance(n, int) or not isinstance(rel, str) or not SCENE_DIR_RE.fullmatch(rel):
                raise FramesPptxError("scene entry")
            clip = lecture_dir / rel / "clip.mp4"
            if clip.is_symlink() or not clip.is_file() or root not in clip.resolve().parents:
                raise FramesPptxError("clip")
            out.append((n, clip))
    if not out:
        raise FramesPptxError("no scenes")
    return out


def _scripts(job_dir: Path) -> list[dict]:
    try:
        scenes = json.loads((job_dir / STAGE_DIRS["script"] / "scenes.json").read_text(encoding="utf-8")).get("scenes")
    except (OSError, ValueError, AttributeError) as e:
        raise FramesPptxError("scenes.json") from e
    if not isinstance(scenes, list):
        raise FramesPptxError("scenes.json")
    return scenes


def _key(clips: list[tuple[int, Path]], scenes: list[dict]) -> str:
    h = hashlib.sha256(KEY_VERSION.encode())
    for n, clip in clips:
        st = clip.stat()
        h.update(f"{n}:{st.st_size}:{st.st_mtime_ns};".encode())
    h.update(json.dumps([notes_text(s) if isinstance(s, dict) else "" for s in scenes], ensure_ascii=False).encode())
    return h.hexdigest()


def _frame(clip: Path, out: Path, runner: Runner) -> None:
    cmd = ["npx", "remotion", "ffmpeg", "-y", "-loglevel", "error", "-sseof", f"-{FROM_END_SEC}", "-i", str(clip.resolve()),
           "-frames:v", "1", "-update", "1", str(out.resolve())]  # fmt: skip
    try:
        runner(cmd, cwd=RENDERER_DIR, timeout=FRAME_TIMEOUT_SEC)
    except Exception as e:  # noqa: BLE001  (제한 시간, ffmpeg 없음)
        raise FramesPptxError(f"frame: {type(e).__name__}") from e
    if not out.is_file() or out.stat().st_size == 0:
        raise FramesPptxError("frame: empty")


def build(clips: list[tuple[int, Path]], scenes: list[dict], out: Path, *, runner: Runner = run_limited) -> int:
    """장면마다 사진 슬라이드 + 노트(대본). 만든 슬라이드 수를 돌려준다. 실패하면 out 을 건드리지 않는다."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    blank = prs.slide_layouts[6]
    with tempfile.TemporaryDirectory(prefix="frames-", dir=out.parent) as tmp:
        for i, (n, clip) in enumerate(clips):
            png = Path(tmp) / f"{i:03d}.png"
            _frame(clip, png, runner)
            slide = prs.slides.add_slide(blank)
            slide.shapes.add_picture(str(png), 0, 0, SLIDE_W, SLIDE_H)
            sc = scenes[n - 1] if 0 < n <= len(scenes) and isinstance(scenes[n - 1], dict) else {}
            note = notes_text(sc)
            if note:
                slide.notes_slide.notes_text_frame.text = note
        part = Path(tmp) / "out.pptx"
        prs.save(str(part))
        os.replace(part, out)
    return len(clips)


def pptx_file(job_dir: Path, *, runner: Runner = run_limited) -> Path:
    """지금 영상·대본에 맞는 PPT 파일. 있던 파일이 맞으면 그대로, 아니면 새로 만든다. 못 만들면 FramesPptxError."""
    job_dir = Path(job_dir)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(str(job_dir.resolve()), threading.Lock())
    with lock:  # 먼저 온 요청이 만드는 동안 기다렸다가, 만든 파일을 그대로 쓴다
        clips, scenes = _clips(job_dir), _scripts(job_dir)
        key = _key(clips, scenes)
        out, key_file = job_dir / PPTX_NAME, job_dir / KEY_NAME
        try:
            if not out.is_symlink() and out.is_file() and key_file.read_text(encoding="utf-8") == key:
                return out
        except OSError:
            pass
        build(clips, scenes, out, runner=runner)
        key_file.write_text(key, encoding="utf-8")
        log.info("frames pptx built: %d slides", len(clips))
        return out
