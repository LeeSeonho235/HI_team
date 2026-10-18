import pytest
from PIL import Image

from media import images as im


def make_png(path, size=(40, 30), color=(200, 30, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


@pytest.mark.parametrize(
    "ref",
    [
        None,
        "media/a.png",
        {},
        {"path": ""},
        {"path": 3},
        {"path": "/etc/a.png"},
        {"path": "../a.png"},
        {"path": "media/../a.png"},
        {"path": "media//a.png"},
        {"path": "./a.png"},
        {"path": "media\\a.png"},
        {"path": "C:/a.png"},
        {"path": "media/a.PNG"},
        {"path": "media/a.bmp"},
        {"path": "media/a.svg"},
        {"path": "media/a"},
    ],
)
def test_check_ref_rejects(ref):
    with pytest.raises(im.ImageRefError):
        im.check_ref(ref)


@pytest.mark.parametrize("ext", im.ALLOWED_EXTS)
def test_check_ref_accepts_allowed_ext(ext):
    assert im.check_ref({"path": f"media/a.{ext}"}) == f"media/a.{ext}"


def test_resolve_in_missing_and_directory(tmp_path):
    with pytest.raises(im.ImageRefError, match="찾을 수 없"):
        im.resolve_in(tmp_path, {"path": "media/a.png"})
    (tmp_path / "media" / "d.png").mkdir(parents=True)
    with pytest.raises(im.ImageRefError, match="찾을 수 없"):
        im.resolve_in(tmp_path, {"path": "media/d.png"})


def test_resolve_in_symlink_escape(tmp_path):
    outside = make_png(tmp_path / "outside" / "x.png")
    base = tmp_path / "base"
    (base / "media").mkdir(parents=True)
    (base / "media" / "x.png").symlink_to(outside)
    with pytest.raises(im.ImageRefError, match="밖"):
        im.resolve_in(base, {"path": "media/x.png"})


def test_resolve_in_size_limit(tmp_path, monkeypatch):
    make_png(tmp_path / "media" / "a.png")
    monkeypatch.setattr(im, "MAX_IMAGE_BYTES", 10)
    with pytest.raises(im.ImageRefError, match="MB"):
        im.resolve_in(tmp_path, {"path": "media/a.png"})


def test_sniff_size_and_format_mismatch(tmp_path):
    p = make_png(tmp_path / "a.png", (64, 48))
    assert im.sniff(p) == (64, 48)
    fake = tmp_path / "b.jpg"
    fake.write_bytes(p.read_bytes())  # png 바이트에 jpg 확장자
    with pytest.raises(im.ImageRefError, match="다릅니다"):
        im.sniff(fake)
    junk = tmp_path / "c.png"
    junk.write_bytes(b"not an image")
    with pytest.raises(im.ImageRefError, match="열 수 없"):
        im.sniff(junk)


def test_sha8_stable():
    assert im.sha8(b"abc") == im.sha8(b"abc") != im.sha8(b"abd")
    assert len(im.sha8(b"abc")) == 8


def test_copy_into_relative_and_idempotent(tmp_path):
    src = tmp_path / "in"
    make_png(src / "media" / "a.png")
    out = tmp_path / "out"
    ref = im.copy_into(src, {"path": "media/a.png"}, out)
    assert ref == {"path": "media/a.png"}
    assert (out / "media" / "a.png").read_bytes() == (src / "media" / "a.png").read_bytes()
    assert im.copy_into(src, {"path": "media/a.png"}, out) == ref
    assert not str(ref["path"]).startswith("/")


def test_copy_into_name_collision_with_different_bytes(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_png(a / "media" / "x.png", color=(1, 2, 3))
    make_png(b / "media" / "x.png", color=(9, 9, 9))
    out = tmp_path / "out"
    r1 = im.copy_into(a, {"path": "media/x.png"}, out)
    r2 = im.copy_into(b, {"path": "media/x.png"}, out)
    assert r1["path"] == "media/x.png" and r2["path"] != r1["path"]
    assert r2["path"].startswith("media/x_") and r2["path"].endswith(".png")
    assert (out / r1["path"]).read_bytes() != (out / r2["path"]).read_bytes()
