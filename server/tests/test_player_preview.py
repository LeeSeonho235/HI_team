"""재생바 미리보기: 작은 화면 스프라이트 만들기(가짜 ffmpeg 실행기), 장면 경계(chapters), 결과·대본 수정 응답, 옛 그림을 내보내지 않기, 실패해도 작업은 성공."""

import io
import json
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from test_api import make, upload, wait_state
from test_auth import ALICE, HEADER, KEYS, Env

from api import player_preview as pp


def jpg_bytes(color=(200, 0, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 36), color).save(buf, "JPEG")
    return buf.getvalue()


def fake_ffmpeg(calls, *, boom=None, skip_after=None):
    """-update 1 뒤의 출력 경로마다 작은 jpg 를 쓴다. skip_after 번째 장부터는 쓰지 않는다 (영상 끝을 넘은 -ss)."""

    def run(cmd, *, cwd, timeout):
        calls.append(cmd)
        if boom:
            raise boom
        outs = [cmd[i + 2] for i, a in enumerate(cmd) if a == "-update"]
        for out in outs:
            k = int(Path(out).stem[1:])
            if skip_after is None or k < skip_after:
                Path(out).write_bytes(jpg_bytes())
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


# ---------------------------------------------------------------- 계산


def test_plan_every_two_seconds_and_wider_for_long_videos():
    assert pp.plan(180) == (2.0, 90)  # 3분: 2초마다 90장
    assert pp.plan(181) == (2.0, 91)
    assert pp.plan(600) == (2.0, 300)
    assert pp.plan(3600) == (12.0, 300)  # 1시간: 300장을 넘지 않게 12초마다
    assert pp.plan(1.0) == (2.0, 1)
    for bad in (0, -1, None, float("nan"), float("inf"), "3"):
        assert pp.plan(bad) == (0.0, 0)


def test_frame_times_take_the_middle_of_each_slot_and_stay_inside_the_video():
    assert pp.frame_times(5.0) == [1.0, 3.0, 4.95]
    assert pp.frame_times(0) == []


def test_chapters_from_scene_boundaries():
    b = [{"scene": 2, "title": " 둘째 ", "start": 10.5, "end": 20}, {"scene": 1, "title": "", "start": 0.0, "end": 10.5},
         {"title": "x"}, "bad", {"title": "nan", "start": float("nan")}]  # fmt: skip
    assert pp.chapters(b) == [{"title": "장면 2", "start": 0.0}, {"title": "둘째", "start": 10.5}]
    assert pp.chapters(None) == []


# ---------------------------------------------------------------- 만들기


def test_make_for_lecture_batches_frames_and_writes_sprite_and_meta(tmp_path):
    calls = []
    assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 30.0, "ver1", runner=fake_ffmpeg(calls)) is True
    assert len(calls) == 2  # 15장 → 12장 + 3장 (한 장씩 따로 실행하지 않는다)
    assert calls[0][:3] == ["npx", "remotion", "ffmpeg"] and calls[0].count("-i") == pp.BATCH and calls[1].count("-i") == 3
    assert "scale=256:144" in calls[0]
    with Image.open(tmp_path / "preview_1.jpg") as im:
        assert im.size == (256 * 10, 144 * 2)
    assert pp.ready(tmp_path, 1, "ver1") == {"interval": 2.0, "count": 15, "cols": 10, "width": 256, "height": 144}
    assert pp.ready(tmp_path, 1, "ver2") is None  # 영상이 바뀌면 옛 그림은 내보내지 않는다
    assert [p.name for p in tmp_path.iterdir()] and not [p for p in tmp_path.iterdir() if p.name.startswith(".")]  # 임시 낱장은 남지 않는다


def test_missing_frames_near_the_end_are_filled(tmp_path):
    assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 10.0, "v", runner=fake_ffmpeg([], skip_after=3)) is True
    assert pp.ready(tmp_path, 1, "v")["count"] == 5


def test_failure_removes_old_preview_and_never_raises(tmp_path):
    assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 10.0, "old", runner=fake_ffmpeg([])) is True
    for boom in (subprocess.TimeoutExpired("x", 1), OSError("no npx"), RuntimeError("?")):
        assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 10.0, "new", runner=fake_ffmpeg([], boom=boom)) is False
        assert not (tmp_path / "preview_1.jpg").exists() and not (tmp_path / "preview_1.json").exists()  # 옛 그림이 새 영상에 남지 않는다
    assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 10.0, "new", runner=fake_ffmpeg([], skip_after=0)) is False  # 한 장도 없다
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_stops_between_batches_when_told(tmp_path):
    calls = []
    left = iter([True, False])
    ok = pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 60.0, "v", runner=fake_ffmpeg(calls), keep_going=lambda: next(left, False))
    assert ok is False and len(calls) == 1 and not (tmp_path / "preview_1.json").exists()


def test_ready_ignores_links_and_bad_meta(tmp_path):
    assert pp.make_for_lecture(tmp_path, 1, tmp_path / "v.mp4", 4.0, "v", runner=fake_ffmpeg([])) is True
    (tmp_path / "preview_1.json").write_text("{bad", encoding="utf-8")
    assert pp.ready(tmp_path, 1, "v") is None
    (tmp_path / "preview_1.json").unlink()
    (tmp_path / "x.json").write_text(json.dumps({"video_version": "v", "interval": 2, "count": 2, "cols": 10, "width": 256, "height": 144}))
    (tmp_path / "preview_1.json").symlink_to(tmp_path / "x.json")
    assert pp.ready(tmp_path, 1, "v") is None


# ---------------------------------------------------------------- 서버


def preview_thumb_fn(d: Path, *, boom=None):
    lec_dir = d / "4_lecture"
    pp.make_for_job(lec_dir, video_of=lambda n: lec_dir / f"lecture_{n}.mp4", version_of=lambda n: version_of(lec_dir / f"lecture_{n}.mp4"),
                    runner=fake_ffmpeg([], boom=boom))  # fmt: skip


def wait_thumbs(manager, timeout=30.0) -> None:
    """wait_idle 은 슬롯만 기다린다. 슬롯을 돌려준 뒤 도는 썸네일(미리보기) 스레드도 끝나길 기다린다."""
    end = time.monotonic() + timeout
    while manager._thumbs and time.monotonic() < end:
        time.sleep(0.01)
    assert not manager._thumbs


def version_of(p: Path) -> str:
    s = p.stat()
    return f"{s.st_mtime_ns:x}-{s.st_size:x}"


def test_result_has_chapters_and_a_preview_that_matches_the_video(tmp_path):
    app, manager, _ = make(tmp_path)
    manager.thumb_fn = preview_thumb_fn
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done"})
        assert manager.wait_idle()
        wait_thumbs(manager)
        lec = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert lec["chapters"][0]["start"] == 0.0 and all(isinstance(ch["title"], str) and ch["title"] for ch in lec["chapters"])
        assert [ch["start"] for ch in lec["chapters"]] == sorted(ch["start"] for ch in lec["chapters"])
        assert lec["preview"]["width"] == 256 and lec["preview"]["cols"] == 10
        assert lec["preview_url"] == f"/api/jobs/{job_id}/lectures/1/preview.jpg?v={lec['preview_version']}"  # 서명 없는 서버: 버전을 붙인다
        r = c.get(lec["preview_url"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        scenes = c.get(f"/api/jobs/{job_id}/scenes").json()  # 대본 수정 화면도 같은 정보
        if scenes.get("lectures"):
            assert scenes["lectures"][0]["chapters"] == lec["chapters"] and "preview_url" in scenes["lectures"][0]
        # 영상을 다시 만들었는데 미리보기는 아직: 옛 그림을 내보내지 않는다 (경계는 새 lectures.json 그대로)
        mp4 = tmp_path / "jobs" / job_id / "4_lecture" / "lecture_1.mp4"
        mp4.write_bytes(mp4.read_bytes() + b"x")
        lec2 = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert "preview_url" not in lec2 and "preview" not in lec2 and lec2["chapters"] == lec["chapters"]
        r = c.get(f"/api/jobs/{job_id}/lectures/1/preview.jpg")
        assert r.status_code == 404 and r.json()["error"] == "preview_not_found"
        assert c.get(f"/api/jobs/{job_id}/lectures/9/preview.jpg").status_code == 404


def test_preview_failure_never_fails_the_job_and_result_has_no_preview(tmp_path):
    app, manager, _ = make(tmp_path)
    manager.thumb_fn = lambda d: preview_thumb_fn(d, boom=subprocess.TimeoutExpired("ffmpeg", 60))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done", "failed"})
        assert manager.wait_idle()
        wait_thumbs(manager)
        body = c.get(f"/api/jobs/{job_id}").json()
        assert body["state"] == "done"
        lec = body["result"]["lectures"][0]
        assert "preview_url" not in lec and lec["chapters"]  # 장면 칸은 그대로, 그림만 없다 (화면은 시간 글자만)


def test_delete_asks_running_preview_to_stop(tmp_path):
    app, manager, _ = make(tmp_path)
    assert manager.thumb_wanted("a")
    manager._thumb_stop.add("a")
    assert not manager.thumb_wanted("a")


def test_login_server_signs_preview_url(tmp_path):
    e = Env(tmp_path)
    e.manager.thumb_fn = preview_thumb_fn
    mine = {HEADER: KEYS.token(ALICE)}
    with TestClient(e.app) as c:
        job_id = upload(c, headers=mine).json()["job_id"]
        for _ in range(500):
            if c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "done":
                break
            time.sleep(0.02)
        assert e.manager.wait_idle()
        wait_thumbs(e.manager)
        lec = c.get(f"/api/jobs/{job_id}", headers=mine).json()["result"]["lectures"][0]
        url = lec["preview_url"]
        assert url.startswith(f"/api/jobs/{job_id}/lectures/1/preview.jpg?exp=") and "&sig=" in url
        assert c.get(url).status_code == 200  # <img> 는 헤더 없이 서명으로
        assert c.get(url.split("?")[0]).status_code == 401


def test_result_says_preview_pending_while_it_is_being_made(tmp_path):
    import threading

    gate = threading.Event()

    def slow(d):
        gate.wait(10)
        preview_thumb_fn(d)

    app, manager, _ = make(tmp_path)
    manager.thumb_fn = slow
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done"})
        assert manager.wait_idle()
        lec = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert lec.get("preview_pending") is True and "preview_url" not in lec  # 화면이 몇 초 뒤 다시 묻는다
        edit = c.get(f"/api/jobs/{job_id}/scenes").json()["lectures"][0]  # 대본 수정 화면도 같다 (예전에는 새로고침해야 보였다)
        assert edit.get("preview_pending") is True and "preview_url" not in edit
        gate.set()
        wait_thumbs(manager)
        lec = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert "preview_pending" not in lec and lec["preview_url"]
        edit = c.get(f"/api/jobs/{job_id}/scenes").json()["lectures"][0]
        assert "preview_pending" not in edit and edit["preview_url"]
