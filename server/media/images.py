"""씬 그림 참조의 검증·복사. slides_to_scenes, script_gen, scene, lecture 가 같은 규칙을 쓴다.

단계 사이 JSON 에는 {"path": "media/<이름>.<확장자>"} 만 둔다 (JSON 파일 기준 상대경로).
폭·높이는 믿지 않고 scene 단계에서 바이트로 읽는다.
"""

import hashlib
import shutil
from pathlib import Path, PurePosixPath

from PIL import Image, UnidentifiedImageError

ALLOWED_EXTS = ("png", "jpg", "jpeg", "gif", "webp")
MAX_IMAGE_BYTES = 20 * 1024 * 1024
_FORMATS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "gif": "GIF", "webp": "WEBP"}


class ImageRefError(ValueError):
    """그림 참조가 규칙에 맞지 않음."""


def check_ref(ref: object) -> str:
    """구조만 검사하고 상대경로 문자열을 돌려준다 (파일은 열지 않는다)."""
    if not isinstance(ref, dict):
        raise ImageRefError("image 는 {'path': ...} 객체여야 합니다")
    path = ref.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ImageRefError("image.path 는 비어 있지 않은 문자열이어야 합니다")
    if "\\" in path or ":" in path or "\0" in path:
        raise ImageRefError("image.path 에 역슬래시, 콜론, NUL 은 쓸 수 없습니다")
    p = PurePosixPath(path)
    if p.is_absolute():
        raise ImageRefError("image.path 는 상대경로여야 합니다 (절대경로 금지)")
    if any(part in ("..", ".", "") for part in path.split("/")):
        raise ImageRefError("image.path 에 '..' 나 빈 경로 조각은 쓸 수 없습니다")
    ext = p.suffix[1:]
    if ext not in ALLOWED_EXTS:
        raise ImageRefError(f"image.path 확장자는 {'|'.join(ALLOWED_EXTS)} (소문자) 중 하나여야 합니다 (현재: {ext!r})")
    return path


def resolve_in(base_dir: Path, ref: object) -> Path:
    """base_dir 안의 실제 파일 경로. 링크로 base_dir 밖을 가리키거나 파일이 아니거나 너무 크면 거절."""
    rel = check_ref(ref)
    base = Path(base_dir).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ImageRefError("image.path 가 입력 폴더 밖을 가리킵니다")
    if not target.is_file():
        raise ImageRefError(f"그림 파일을 찾을 수 없습니다: {rel}")
    if target.stat().st_size > MAX_IMAGE_BYTES:
        raise ImageRefError(f"그림 파일이 {MAX_IMAGE_BYTES // (1024 * 1024)}MB 를 넘습니다: {rel}")
    return target


def sniff(path: Path) -> tuple[int, int]:
    """(폭, 높이). 실제 형식이 확장자와 다르거나 열 수 없으면 거절."""
    ext = Path(path).suffix[1:]
    try:
        with Image.open(path) as im:
            fmt, size = im.format, im.size
            im.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise ImageRefError(f"그림 파일을 열 수 없습니다: {Path(path).name} ({type(e).__name__})") from None
    if fmt != _FORMATS.get(ext):
        raise ImageRefError(f"그림 형식({fmt})이 확장자(.{ext})와 다릅니다: {Path(path).name}")
    return size


def sha8(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:8]


def copy_into(base_dir: Path, ref: object, out_dir: Path) -> dict:
    """base_dir 의 그림을 <out_dir>/media/ 로 복사하고 새 참조 {"path": "media/<이름>"} 를 돌려준다.

    같은 이름에 다른 내용이 이미 있으면 이름에 sha8 을 붙인다.
    """
    src = resolve_in(base_dir, ref)
    data = src.read_bytes()
    name = src.name
    dest_dir = Path(out_dir) / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    if dest.exists() and dest.read_bytes() != data:
        name = f"{src.stem}_{sha8(data)}{src.suffix}"
        dest = dest_dir / name
    if not dest.exists():
        shutil.copyfile(src, dest)
    return {"path": f"media/{name}"}
