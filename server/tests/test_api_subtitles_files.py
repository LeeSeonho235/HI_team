"""웹의 자막 파일 받기 (GET .../lectures/{n}/subtitles.vtt|srt)와 결과 응답의 자막 필드. 흐름 A(4_lecture)와 B(video/3_lecture).
TestClient + 가짜 렌더러만 쓴다. 진짜 Claude·ElevenLabs·Remotion 호출은 막혀 있다 (test_api_scene_edit 의 no_real_calls)."""

import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, KEY, FakeRender, wait_state
from test_api_doc import MD
from test_api_doc import review_job as make_review_job
from test_api_scene_edit import NEW, OLD, SCENE, EditRender, Env, build, no_real_calls  # noqa: F401
from test_api_scene_edit_doc import TAIL, DocEnv, build_doc

from api import doc_flow, subtitles
from api.uploads import ERROR_MESSAGES

pytestmark = pytest.mark.skipif(not GOOD.exists() or not MD.exists(), reason="samples/ missing")

# GET /api/jobs/{id} 의 result 키 (docs/Architecture.md 11-6). 자막을 끄면 이 키만 있어야 한다
DECK_RESULT_KEYS = {"slide_count", "scene_count", "skipped_slides", "warning_count", "templates", "themes", "lecture_count",
                    "total_duration_sec", "mode", "elapsed_sec", "pptx", "lectures"}  # fmt: skip
DOC_RESULT_KEYS = {"scene_count", "point_count", "warning_count", "templates", "lecture_count", "total_duration_sec", "mode",
                   "elapsed_sec", "pptx", "lectures"}  # fmt: skip
LECTURE_KEYS = {"n", "duration_sec", "scene_count", "section_count", "sections", "templates", "warning_count", "video_url", "video_version",
                "chapters"}  # 재생바 장면 칸 (api/player_preview.py). 미리보기 그림은 테스트의 manager 가 만들지 않아 없다


def post_deck(c, form=None):
    return c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")}, data=form)


def wait_result(c, job_id, timeout=30):
    """done 이 된 뒤 result 까지 (기존 흐름도 state 가 먼저 done 이 되는 짧은 틈이 있다)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        body = wait_state(c, job_id, ("done", "failed"))
        if body["state"] == "failed" or body.get("result"):
            return body
        time.sleep(0.02)
    raise AssertionError("result timeout")


def deck_job(c, manager, mode=None):
    r = post_deck(c, {"subtitles": mode} if mode else None)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    body = wait_result(c, job_id)
    assert body["state"] == "done" and manager.wait_idle()
    return job_id, body


def doc_job(c, manager, mode=None):
    job_id, _ = make_review_job(c)
    r = c.post(f"/api/jobs/{job_id}/approve", **({"json": {"subtitles": mode}} if mode else {}))
    assert r.status_code == 202, r.text
    body = wait_result(c, job_id)
    assert body["state"] == "done" and manager.wait_idle()
    return job_id, body


def sub_url(job_id, n, ext):
    return f"/api/jobs/{job_id}/lectures/{n}/subtitles.{ext}"


def check_files(c, job_id, ldir, result):
    """주소 모양, 응답 헤더, 내용이 서버 파일과 같은지."""
    for lec in result["lectures"]:
        n = lec["n"]
        assert lec["subtitles"] == {"vtt_url": sub_url(job_id, n, "vtt"), "srt_url": sub_url(job_id, n, "srt")}
        vtt = c.get(lec["subtitles"]["vtt_url"])
        assert vtt.status_code == 200 and vtt.headers["content-type"] == "text/vtt; charset=utf-8"
        assert vtt.headers["content-disposition"] == f'inline; filename="lecture_{n}.vtt"'
        assert vtt.headers["cache-control"] == "no-store" and vtt.headers["x-content-type-options"] == "nosniff"
        assert vtt.content == (ldir / f"lecture_{n}.vtt").read_bytes() and vtt.text.startswith("WEBVTT")
        srt = c.get(lec["subtitles"]["srt_url"])
        assert srt.status_code == 200 and srt.headers["content-type"] == "application/x-subrip; charset=utf-8"
        assert srt.headers["content-disposition"] == f'attachment; filename="lecture_{n}.srt"'
        assert srt.content == (ldir / f"lecture_{n}.srt").read_bytes()


def not_found(r):
    return r.status_code == 404 and r.json() == {"error": "subtitles_not_found", "message": ERROR_MESSAGES["subtitles_not_found"]}


# ---------------------------------------------------------------- 자막을 끄면 응답 키가 자막 전과 같고 주소는 404


def test_off_keeps_result_keys_and_has_no_files(tmp_path):
    app, manager, settings, _ = build_doc(tmp_path)  # 흐름 A·B 둘 다 가짜 렌더러로 돈다
    with TestClient(app) as c:
        deck_id, deck = deck_job(c, manager)
        doc_id, doc = doc_job(c, manager)
        for job_id, body, keys in ((deck_id, deck, DECK_RESULT_KEYS), (doc_id, doc, DOC_RESULT_KEYS)):
            assert set(body["result"]) == keys
            assert all(set(lec) == LECTURE_KEYS for lec in body["result"]["lectures"])
            assert "subtitles" not in json.dumps(body)
            assert not_found(c.get(sub_url(job_id, 1, "vtt"))) and not_found(c.get(sub_url(job_id, 1, "srt")))
        assert manager.wait_idle()


# ---------------------------------------------------------------- 고르면 결과에 주소, 주소로 받는다 (흐름 A, B)


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_deck_files_and_result_fields(tmp_path, mode):
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app) as c:
        job_id, body = deck_job(c, manager, mode)
        res = body["result"]
        assert set(res) == DECK_RESULT_KEYS | {"subtitles"} and res["subtitles"] == mode
        assert all(set(lec) == LECTURE_KEYS | {"subtitles"} for lec in res["lectures"])
        check_files(c, job_id, settings.resolved_jobs_dir() / job_id / "4_lecture", res)


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_doc_files_and_result_fields(tmp_path, mode):
    app, manager, settings, _ = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, body = doc_job(c, manager, mode)
        res = body["result"]
        assert set(res) == DOC_RESULT_KEYS | {"subtitles"} and res["subtitles"] == mode and res["pptx"]["slides"] > 0
        check_files(c, job_id, settings.resolved_jobs_dir() / job_id / "video" / "3_lecture", res)
        assert c.get(res["pptx"]["url"]).status_code == 200  # PPT 받기는 그대로


# ---------------------------------------------------------------- 잘못된 주소, done 전, 링크·폴더 밖


def test_bad_addresses_are_not_found(tmp_path):
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app) as c:
        job_id, body = deck_job(c, manager, "file")
        count = body["result"]["lecture_count"]
        for n, ext in ((0, "vtt"), (count + 1, "vtt"), (999, "srt"), ("1a", "vtt"), ("01x", "srt"), (1, "VTT"), (1, "txt"),
                       (1, "vtt.bak"), (1, "mp4"), ("1000", "vtt")):  # fmt: skip
            assert not_found(c.get(sub_url(job_id, n, ext))), (n, ext)
        r = c.get(sub_url("0" * 32, 1, "vtt"))
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert c.get(sub_url("../" + job_id, 1, "vtt")).status_code == 404
        r = c.post(sub_url(job_id, 1, "vtt"))
        assert r.status_code == 405 and set(r.json()) == {"error", "message"}


def test_not_done_is_locked(tmp_path):
    gate = threading.Event()
    app, manager, settings, _ = build(tmp_path, render=FakeRender(gate))
    with TestClient(app) as c:
        job_id = post_deck(c, {"subtitles": "file"}).json()["job_id"]
        wait_state(c, job_id, ("running",))
        assert not_found(c.get(sub_url(job_id, 1, "vtt")))  # 만드는 중
        gate.set()
        assert wait_result(c, job_id)["state"] == "done" and manager.wait_idle()
        assert c.get(sub_url(job_id, 1, "vtt")).status_code == 200
        review_id, _ = make_review_job(c)  # 흐름 B 목차 확인 대기
        assert not_found(c.get(sub_url(review_id, 1, "vtt")))


def test_links_and_outside_paths_are_refused(tmp_path):
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app) as c:
        job_id, body = deck_job(c, manager, "file")
        d = settings.resolved_jobs_dir() / job_id
        ldir = d / "4_lecture"
        outside = tmp_path / "outside.vtt"
        outside.write_text("WEBVTT\n\nSECRET-OUTSIDE\n", encoding="utf-8")

        (ldir / "lecture_1.vtt").unlink()  # 파일을 밖을 가리키는 링크로
        os.symlink(outside, ldir / "lecture_1.vtt")
        assert not_found(c.get(sub_url(job_id, 1, "vtt")))
        assert c.get(sub_url(job_id, 1, "srt")).status_code == 200  # 다른 파일은 그대로
        res = c.get(f"/api/jobs/{job_id}").json()["result"]
        assert "subtitles" not in res["lectures"][0]  # 둘 다 있어야 주소를 낸다
        if len(res["lectures"]) == 1:
            assert "subtitles" not in res

        lectures = json.loads((ldir / "lectures.json").read_text(encoding="utf-8"))  # lectures.json 의 이름을 바꿔 밖으로
        for bad in ("../job.json", "../../outside.vtt", "/etc/hostname", "lecture_1.srt", "x.vtt"):
            lectures["lectures"][0]["subtitles"]["vtt"] = bad
            (ldir / "lectures.json").write_text(json.dumps(lectures), encoding="utf-8")
            assert not_found(c.get(sub_url(job_id, 1, "vtt"))), bad

        moved = tmp_path / "moved"  # 강의 폴더 자체가 링크
        os.rename(ldir, moved)
        os.symlink(moved, ldir)
        assert not_found(c.get(sub_url(job_id, 1, "srt")))
        assert "subtitles" not in c.get(f"/api/jobs/{job_id}").json().get("result", {})


def test_doc_video_dir_link_is_refused(tmp_path):
    app, manager, settings, _ = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = doc_job(c, manager, "file")
        d = settings.resolved_jobs_dir() / job_id
        moved = tmp_path / "moved_video"
        os.rename(d / "video", moved)
        os.symlink(moved, d / "video")  # 중간 폴더(video/)가 링크여도 작업 폴더 밖으로 못 나간다
        assert not_found(c.get(sub_url(job_id, 1, "vtt")))


# ---------------------------------------------------------------- 응답에 경로·키·본문이 새지 않는다


def test_responses_do_not_leak_paths_keys_or_script(tmp_path):
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app) as c:
        job_id, _ = deck_job(c, manager, "file")
        texts = [c.get(f"/api/jobs/{job_id}").text, c.get("/api/jobs").text, c.get(sub_url(job_id, 99, "vtt")).text]
        heads = [json.dumps(dict(c.get(sub_url(job_id, 1, ext)).headers)) for ext in subtitles.EXTS]
    for text in texts + heads:
        assert str(tmp_path) not in text and KEY not in text and "el-SECRET456" not in text
        assert "4_lecture" not in text and "lectures.json" not in text and OLD not in text  # 폴더 이름과 대본 본문 없음
    assert "subtitles" not in texts[1]  # 작업 목록은 그대로


# ---------------------------------------------------------------- 대본 수정 뒤 자막이 새 대본으로, 수정 중에는 잠김


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_deck_edit_updates_subtitles_and_locks_while_running(tmp_path, mode):
    gate = threading.Event()
    app, manager, settings, _ = build(tmp_path, edit_render=EditRender(gate))
    with TestClient(app) as c:
        job_id, body = deck_job(c, manager, mode)
        e = Env(c, manager, settings, job_id, None)
        before = {ext: c.get(sub_url(job_id, 1, ext)).text for ext in subtitles.EXTS}
        assert all(OLD in t for t in before.values())  # SCENE 은 1강에 있다
        r = e.post(SCENE, "edit", e.new_script())
        assert r.status_code == 202
        # 흐름 A 는 edit_scene 이 스레드에서 state 를 running 으로 바꾼다 (렌더는 gate 에서 멈춰 있다). 영상과 같은 규칙으로 함께 잠긴다
        running = wait_state(c, job_id, ("running",))
        assert running["edit"]["state"] == "running" and "result" not in running
        assert not_found(c.get(sub_url(job_id, 1, "vtt"))) and not_found(c.get(sub_url(job_id, 1, "srt")))
        assert c.get(body["result"]["lectures"][0]["video_url"]).json()["error"] == "lecture_not_found"
        gate.set()
        done = e.wait_edit()
        assert done["state"] == "done" and done["edit"]["state"] == "done" and manager.wait_idle()
        done = wait_result(c, job_id)
        assert done["result"]["subtitles"] == mode and done["result"]["lectures"][0]["subtitles"] == body["result"]["lectures"][0]["subtitles"]
        after = {ext: c.get(sub_url(job_id, 1, ext)).text for ext in subtitles.EXTS}
    for ext in subtitles.EXTS:
        # mock 대본은 OLD 문장을 여러 씬에 쓴다: 고친 씬의 OLD 하나만 NEW 로 바뀌었다
        assert after[ext].count(NEW) == before[ext].count(NEW) + 1 and after[ext].count(OLD) == before[ext].count(OLD) - 1


def test_doc_edit_updates_subtitles(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, body = doc_job(c, manager, "file")
        e = DocEnv(c, manager, settings, job_id, render)
        assert all(TAIL.strip() not in c.get(lec["subtitles"]["vtt_url"]).text for lec in body["result"]["lectures"])
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        assert e.wait_edit()["edit"]["state"] == "done" and manager.wait_idle()
        res = wait_result(c, job_id)["result"]
        assert res["subtitles"] == "file"
        texts = [c.get(lec["subtitles"][f"{ext}_url"]).text for lec in res["lectures"] for ext in subtitles.EXTS]
    assert sum(TAIL.strip() in t for t in texts) == 2  # 고친 씬이 든 강의의 vtt 와 srt 에만


# ---------------------------------------------------------------- 모듈


def test_doc_lecture_dir_matches_doc_flow():
    assert subtitles.DOC_LECTURE_DIR == doc_flow.LECTURE_DIR


def test_add_to_result_leaves_missing_results_alone(tmp_path):
    subtitles.add_to_result(None, "x", tmp_path, False, {})  # 결과가 없으면 아무것도 하지 않는다
    res = {"lectures": [{"n": 1}]}
    subtitles.add_to_result(res, "x", tmp_path, False, {"subtitles": "file"})  # 폴더가 없으면 그대로
    assert res == {"lectures": [{"n": 1}]}
