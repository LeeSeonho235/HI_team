"""AI 도우미 [적용] 직전의 장면 상태 저장본 (되돌리기용). 장면마다 가장 최근 적용 1단계 전 상태만 보관한다.

저장 위치: <결과 폴더>/edits/assist_undo/scene_NNN.json (+ 그 장면이 사진을 썼다면 scene_NNN.img 사본).
저장본에는 적용 전의 3_script/scenes.json 장면과 2_scenes/scenes_input.json 장면, 그리고 적용 직후 두 장면의 지문(after_sha)이 들어 있다.
되돌리기 때 지금 장면의 지문이 after_sha 와 다르면 "도우미 적용 뒤에 직접 고친" 장면이다.
"""

import hashlib
import json
import logging
import os
import re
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


def save(rd: es.ResultDir, n: int, before: dict, before_in: dict, after: dict, after_in: dict) -> None:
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
    path = _file(d, n)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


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
    return data


def drop(rd: es.ResultDir, n: int) -> None:
    d = _dir(rd)
    if d.is_symlink() or not d.is_dir():
        return
    _file(d, n).unlink(missing_ok=True)
    image_file(rd, n).unlink(missing_ok=True)


def listing(rd: es.ResultDir, scenes: list[dict], inputs: list[dict]) -> list[dict]:
    """저장본이 있는 장면: [{"n": 3, "changed": 그 뒤에 직접 고쳤는가}]. 없으면 빈 목록."""
    out = []
    for n, (s, si) in enumerate(zip(scenes, inputs, strict=True), 1):
        snap = load(rd, n)
        if snap is not None:
            out.append({"n": n, "changed": scene_sha(s, si) != snap["after_sha"]})
    return out
