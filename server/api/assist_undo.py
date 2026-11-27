"""AI 도우미 [적용] 직전의 장면 상태 저장본 (되돌리기용). 장면마다 가장 최근 적용 1단계 전 상태만 보관한다.

저장 위치: <결과 폴더>/edits/assist_undo/scene_NNN.json (+ 그 장면이 사진을 썼다면 scene_NNN.img 사본).
클립(렌더 결과)도 함께 보관한다: scene_NNN.clips/<씬 번호 2자리>.mp4 와 .fingerprint (그 장면, 그리고 전환 표시가 바뀌는 이웃 장면만).
되돌릴 때 클립과 지문을 제자리에 복사하면 run_lecture 의 지문 검사가 맞아 렌더 없이 끝난다 (지문이 맞지 않으면 평소처럼 다시 렌더).
작업당 디스크 상한: 장면마다 1~3개 클립 x 클립 1개 약 1~2MB, 안전하게 장면 수 x 6MB 정도.
저장본에는 적용 전의 3_script/scenes.json 장면과 2_scenes/scenes_input.json 장면, 그리고 적용 직후 두 장면의 지문(after_sha)이 들어 있다.
고친 대본(아직 만들지 않은 수정)을 바탕으로 적용했으면 그 글(draft)도 들어 있다: 되돌린 뒤 화면이 그 장면의 고친 대본으로 다시 살린다.
되돌리기 때 지금 장면의 지문이 after_sha 와 다르면 "도우미 적용 뒤에 직접 고친" 장면이다.
"""

import hashlib
import json
import logging
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from media.images import ImageRefError, resolve_in
from pipeline import edit_scene as es

log = logging.getLogger("api.assist_undo")

UNDO_DIR = "assist_undo"
VERSION = 1
_IMG_PATH = re.compile(r"media/[A-Za-z0-9_.-]+\.(png|jpg|webp)")


def scene_sha(scene: dict, scene_in: dict) -> str:
    """장면 두 개(scenes.json 의 장면, scenes_input.json 의 장면)의 지문. 키 순서와 들여쓰기에 영향받지 않는다."""
    blob = json.dumps({"scene": scene, "input": scene_in}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _dir(rd: es.ResultDir) -> Path:
    return rd.edits / UNDO_DIR


def _safe_dir(rd: es.ResultDir) -> Path | None:
    d = _dir(rd)
    if d.is_symlink() or (d.exists() and not d.is_dir()):
        return None
    return d


def _file(d: Path, n: int) -> Path:
    return d / f"scene_{n:03d}.json"


def image_file(rd: es.ResultDir, n: int) -> Path:
    return _dir(rd) / f"scene_{n:03d}.img"


def save(rd: es.ResultDir, n: int, before: dict, before_in: dict, after: dict, after_in: dict, draft: str | None = None) -> None:
    """적용이 끝난 뒤 저장한다 (같은 장면의 이전 저장본은 덮어쓴다). 실패해도 적용 결과에는 영향이 없다 (호출하는 쪽이 로그만 남긴다).
    before 가 사진을 쓰면 그 사진 파일도 함께 복사해 둔다 (되돌릴 때 파일이 없어졌어도 살릴 수 있게)."""
    d = _safe_dir(rd)
    if d is None:
        raise OSError("assist_undo 가 폴더가 아닙니다")
    d.mkdir(parents=True, exist_ok=True)
    img_meta = None
    img_dest = image_file(rd, n)
    ref = before.get("image")
    if ref:
        try:
            src = resolve_in(rd.script_dir, ref)
            tmp = img_dest.with_name(img_dest.name + ".tmp")
            tmp.write_bytes(src.read_bytes())
            os.replace(tmp, img_dest)
            img_meta = {"path": ref["path"]}
        except (ImageRefError, OSError, KeyError, TypeError):
            img_meta = None
    if img_meta is None:
        img_dest.unlink(missing_ok=True)
    data = {"version": VERSION, "scene": n, "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "before": {"scene": before, "input": before_in}, "after_sha": scene_sha(after, after_in), "image": img_meta}  # fmt: skip
    if draft is not None:  # 없으면 저장본 모양은 예전 그대로
        data["draft"] = draft
    path = _file(d, n)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- 클립 (되돌리기를 빠르게)

_CLIP_NAME = re.compile(r"\d{2}\.(mp4|fingerprint)")
MAX_CLIP_BYTES = 200 * 1024 * 1024  # 클립 하나가 이보다 크면 보관하지 않는다 (디스크 보호)


def clips_dir(rd: es.ResultDir, n: int) -> Path:
    return _dir(rd) / f"scene_{n:03d}.clips"


def _clips_tmp(rd: es.ResultDir, n: int) -> Path:
    return _dir(rd) / f"scene_{n:03d}.clips.tmp"


def _scene_clip(rd: es.ResultDir, k: int) -> tuple[Path, Path]:
    d = rd.lecture_dir / "scenes" / f"{k:02d}"
    return d / "clip.mp4", d / "clip.fingerprint"


def _plain_file(p: Path) -> bool:
    return p.is_file() and not p.is_symlink()


def capture_clips(rd: es.ResultDir, n: int, scene_numbers: list[int]) -> None:
    """[적용]으로 다시 만들기 전, 지금의 클립과 지문을 임시 폴더에 복사한다. 실패해도 적용에는 영향이 없다 (호출하는 쪽이 로그만 남긴다).
    클립이나 지문이 없거나 링크이면 그 장면은 건너뛴다."""
    d = _safe_dir(rd)
    if d is None:
        raise OSError("assist_undo 가 폴더가 아닙니다")
    d.mkdir(parents=True, exist_ok=True)
    tmp = _clips_tmp(rd, n)
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    for k in scene_numbers:
        clip, fp = _scene_clip(rd, k)
        if not (_plain_file(clip) and _plain_file(fp)) or clip.stat().st_size > MAX_CLIP_BYTES:
            continue
        shutil.copyfile(clip, tmp / f"{k:02d}.mp4")
        shutil.copyfile(fp, tmp / f"{k:02d}.fingerprint")


def commit_clips(rd: es.ResultDir, n: int) -> None:
    """적용이 성공했으면 임시 폴더를 정식 보관본으로 바꾼다 (이전 보관본은 지운다)."""
    tmp, final = _clips_tmp(rd, n), clips_dir(rd, n)
    if tmp.is_symlink() or not tmp.is_dir():
        return
    shutil.rmtree(final, ignore_errors=True)
    os.replace(tmp, final)


def discard_clips(rd: es.ResultDir, n: int) -> None:
    """임시 클립 보관본을 지운다 (적용이 실패했거나 바뀐 것이 없을 때)."""
    tmp = _clips_tmp(rd, n)
    if not tmp.is_symlink():
        shutil.rmtree(tmp, ignore_errors=True)


def restore_clips(rd: es.ResultDir, n: int) -> list[int]:
    """보관한 클립과 지문을 씬 폴더로 되돌린다. 복사한 씬 번호들. 보관본이 없으면(옛 저장본) 빈 목록 -> 평소처럼 다시 렌더.
    클립만 있고 지문이 없는(또는 반대) 씬, 이름이 모양에 안 맞는 파일, 링크는 쓰지 않는다. 지문이 맞는지는 run_lecture 가 검사한다."""
    d = clips_dir(rd, n)
    if d.is_symlink() or not d.is_dir():
        return []
    done = []
    for mp4 in sorted(d.glob("[0-9][0-9].mp4")):
        k = int(mp4.stem)
        fp = d / f"{k:02d}.fingerprint"
        dest_clip, dest_fp = _scene_clip(rd, k)
        if not (_CLIP_NAME.fullmatch(mp4.name) and _plain_file(mp4) and _plain_file(fp)) or not dest_clip.parent.is_dir() or dest_clip.parent.is_symlink():
            continue
        dest_fp.unlink(missing_ok=True)  # 복사 도중 끊겨도 낡은 지문이 남지 않게 (지문 없는 클립은 다시 렌더)
        tmp = dest_clip.with_name(dest_clip.name + ".tmp")
        shutil.copyfile(mp4, tmp)
        os.replace(tmp, dest_clip)
        shutil.copyfile(fp, dest_fp)
        done.append(k)
    return done


def load(rd: es.ResultDir, n: int) -> dict | None:
    """저장본 (없거나 모양이 어긋나면 None)."""
    d = _safe_dir(rd)
    if d is None:
        return None
    path = _file(d, n)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    before = data.get("before") if isinstance(data, dict) else None
    if (not isinstance(before, dict) or not isinstance(before.get("scene"), dict) or not isinstance(before.get("input"), dict)
            or data.get("scene") != n or not isinstance(data.get("after_sha"), str) or data.get("version") != VERSION):  # fmt: skip
        return None
    img = data.get("image")
    if img is not None and not (isinstance(img, dict) and isinstance(img.get("path"), str) and _IMG_PATH.fullmatch(img["path"])):
        return None
    if img is not None:
        f = image_file(rd, n)
        data["image_src"] = str(f) if f.is_file() and not f.is_symlink() else None
    draft = data.get("draft")
    if draft is not None and not (isinstance(draft, str) and draft.strip() and len(draft.encode("utf-8")) <= es.MAX_SCRIPT_BYTES):
        data.pop("draft")  # 모양이 어긋난 고친 대본만 버린다 (되돌리기는 그대로 된다)
    return data


def drop(rd: es.ResultDir, n: int) -> None:
    d = _dir(rd)
    if d.is_symlink() or not d.is_dir():
        return
    _file(d, n).unlink(missing_ok=True)
    image_file(rd, n).unlink(missing_ok=True)
    for c in (clips_dir(rd, n), _clips_tmp(rd, n)):
        if not c.is_symlink():
            shutil.rmtree(c, ignore_errors=True)


def listing(rd: es.ResultDir, scenes: list[dict], inputs: list[dict]) -> list[dict]:
    """저장본이 있는 장면: [{"n": 3, "changed": 그 뒤에 직접 고쳤는가}]. 없으면 빈 목록."""
    out = []
    for n, (s, si) in enumerate(zip(scenes, inputs, strict=True), 1):
        snap = load(rd, n)
        if snap is not None:
            out.append({"n": n, "changed": scene_sha(s, si) != snap["after_sha"]})
    return out
