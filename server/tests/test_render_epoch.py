"""렌더 캐시 지문: renderer/src 전체 해시 대신 renderer/RENDER_EPOCH 를 쓴다. 옛 방식 지문은 epoch 1 에서만 전환해 받는다. 가짜 렌더러만 쓴다."""

import hashlib
from pathlib import Path

import pytest

from pipeline import lecture


class Counting:
    def __init__(self):
        self.n = 0

    def __call__(self, props_path, public_dir, out_mp4):
        self.n += 1
        out_mp4.write_text("mp4")


@pytest.fixture
def epoch_file(tmp_path, monkeypatch):
    f = tmp_path / "RENDER_EPOCH"
    f.write_text("1\n")
    monkeypatch.setattr(lecture, "RENDER_EPOCH_FILE", f)
    return f


def setup_scene(tmp_path: Path, props=b'{"a":1}', audio=b"RIFFaudio", image=None):
    pp = tmp_path / "props.json"
    pp.write_bytes(props)
    pub = tmp_path / "public"
    (pub / "audio").mkdir(parents=True, exist_ok=True)
    (pub / "audio" / "scene.wav").write_bytes(audio)
    if image is not None:
        (pub / "images").mkdir(exist_ok=True)
        (pub / "images" / "img_aaaaaaaa.png").write_bytes(image)
    return pp, pub


def fp_of(out: Path) -> str:
    return out.with_suffix(".fingerprint").read_text()


def test_same_epoch_same_fingerprint_and_cache_hit(tmp_path, epoch_file):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path)
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    first = fp_of(out)
    w2, hits2 = lecture.cached_renderer(r)  # 새 실행 (같은 epoch)
    w2(pp, pub, out)
    assert r.n == 1 and hits2[out] is True and fp_of(out) == first


def test_different_epoch_changes_fingerprint_and_rerenders(tmp_path, epoch_file):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path)
    lecture.cached_renderer(r)[0](pp, pub, out)
    first = fp_of(out)
    epoch_file.write_text("2\n")
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 2 and hits[out] is False and fp_of(out) != first


def test_renderer_src_change_alone_does_not_invalidate(tmp_path, epoch_file, monkeypatch):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path)
    lecture.cached_renderer(r)[0](pp, pub, out)
    monkeypatch.setattr(lecture, "_legacy_renderer_source_hash", lambda: "src-changed")  # renderer/src 가 바뀐 것과 같은 효과
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 1 and hits[out] is True


def test_legacy_fingerprint_is_converted_and_hits(tmp_path, epoch_file):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path, image=b"img")
    out.write_text("old clip")
    out.with_suffix(".fingerprint").write_text(lecture.clip_fingerprint(lecture._legacy_renderer_source_hash(), pp, pub))  # 옛 방식으로 만든 클립
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 0 and hits[out] is True
    assert fp_of(out) == lecture.clip_fingerprint(lecture._renderer_source_hash(), pp, pub)  # 새 지문으로 고쳐 씀
    assert out.read_text() == "old clip"


def test_legacy_fingerprint_of_other_renderer_source_is_not_accepted(tmp_path, epoch_file):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path)
    out.write_text("old clip")
    out.with_suffix(".fingerprint").write_text(lecture.clip_fingerprint("older-src", pp, pub))  # 지금 src 로 만든 클립이 아님
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 1 and hits[out] is False


def test_legacy_fingerprint_not_accepted_after_epoch_bump(tmp_path, epoch_file):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path)
    out.write_text("old clip")
    out.with_suffix(".fingerprint").write_text(lecture.clip_fingerprint(lecture._legacy_renderer_source_hash(), pp, pub))
    epoch_file.write_text("2\n")  # 기존 템플릿 모습이 바뀐 PR: 옛 클립은 다시 렌더
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 1 and hits[out] is False


@pytest.mark.parametrize("change", ["props", "audio", "image"])
def test_props_audio_image_changes_still_change_fingerprint(tmp_path, epoch_file, change):
    r = Counting()
    out = tmp_path / "clip.mp4"
    pp, pub = setup_scene(tmp_path, image=b"img")
    lecture.cached_renderer(r)[0](pp, pub, out)
    first = fp_of(out)
    if change == "props":
        pp.write_bytes(b'{"a":2}')
    elif change == "audio":
        (pub / "audio" / "scene.wav").write_bytes(b"RIFFother")
    else:
        (pub / "images" / "img_aaaaaaaa.png").write_bytes(b"img2")
    w, hits = lecture.cached_renderer(r)
    w(pp, pub, out)
    assert r.n == 2 and hits[out] is False and fp_of(out) != first


def test_fingerprint_uses_epoch_hash_in_old_formula(tmp_path, epoch_file):
    pp, pub = setup_scene(tmp_path)
    h = hashlib.sha256(lecture._renderer_source_hash().encode())
    h.update(pp.read_bytes())
    h.update(b"RIFFaudio")
    assert lecture.clip_fingerprint(lecture._renderer_source_hash(), pp, pub) == h.hexdigest()


def test_repo_epoch_file_is_a_small_integer():
    assert lecture.render_epoch() >= 1
    assert lecture.RENDER_EPOCH_FILE.parent.name == "renderer" and "src" not in lecture.RENDER_EPOCH_FILE.parts


def test_unreadable_epoch_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(lecture, "RENDER_EPOCH_FILE", tmp_path / "none")
    with pytest.raises(lecture.RenderError):
        lecture.render_epoch()
