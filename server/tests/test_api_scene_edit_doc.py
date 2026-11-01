"""웹 API 대본 수정, 흐름 B(문서로 만든 영상): TestClient + 가짜 렌더러만. 실제 API·실제 Remotion 렌더 없음.

폴더가 다르다: <작업>/video/{1_scenes, 2_script, 3_lecture, status.json, video_result.json, deck.pptx}, 작업 폴더의 status.json 은 따로.
"""

import json
import threading
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from test_api import KEY, FakeRender, strings, wait_state
from test_api_doc import MD, make
from test_api_doc import review_job as make_review_job
from test_api_scene_edit import EditRender, _NoSubprocess

from api import scene_edit
from api.doc_flow import STAGES as DOC_STAGES
from api.jobs import EDIT_PENDING_NAME
from pipeline import outline_to_video as o2v
from pipeline.edit_scene import apply_scene_edit
from pipeline.scenes_to_pptx import notes_text

pytestmark = pytest.mark.skipif(not MD.exists(), reason="samples/ missing")

TAIL = " 새고침검증문장이에요."  # 대본 끝(마지막 마커 뒤)에 덧붙인다. 응답·기록에 이 글이 새면 안 되는 표식이다
SCENE = 2
PUT_BODY = {"base_sha256": "0" * 64, "title": "x", "objectives": [], "sections": []}


@pytest.fixture(autouse=True)
def no_real_calls(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setattr("pipeline.scene.subprocess", _NoSubprocess())  # 진짜 렌더(npx remotion)가 뜨면 테스트가 실패한다
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")


class DocEnv:
    def __init__(self, client, manager, settings, job_id, render):
        self.c, self.manager, self.job_id, self.render = client, manager, job_id, render
        self.dir = settings.resolved_jobs_dir() / job_id
        self.video = self.dir / "video"

    def scenes(self):
        return self.c.get(f"/api/jobs/{self.job_id}/scenes").json()

    def url(self, n, action):
        return f"/api/jobs/{self.job_id}/scenes/{n}/{action}"

    def post(self, n, action, script, **kw):
        return self.c.post(self.url(n, action), json={"script": script}, **kw)

    def new_script(self, n=SCENE):
        return self.scenes()["scenes"][n - 1]["script"] + TAIL

    def wait_edit(self, states=("done", "failed"), timeout=30):
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            body = self.c.get(f"/api/jobs/{self.job_id}").json()
            if (body.get("edit") or {}).get("state") in states and body["state"] in ("done", "failed"):
                return body
            time.sleep(0.02)
        raise AssertionError(f"timeout: {body}")

    def read(self, path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))


def build_doc(tmp_path, edit_render=None, render=None):
    app, manager, settings = make(tmp_path, render=render)
    edit_render = edit_render or EditRender()
    manager.edit_fn = partial(apply_scene_edit, render=edit_render, probe=edit_render.probe, concat=edit_render.concat)
    return app, manager, settings, edit_render


def approved(c, manager, settings, render) -> DocEnv:
    job_id, _ = make_review_job(c)
    assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
    wait_state(c, job_id, ("done",))
    assert manager.wait_idle()
    env = DocEnv(c, manager, settings, job_id, render)
    assert (env.video / "video_result.json").is_file()
    return env


@pytest.fixture
def env(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        yield approved(c, manager, settings, render)
        assert manager.wait_idle()


def tree(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and not p.is_symlink()}


# ---------------------------------------------------------------- GET scenes / check


def test_doc_scenes_view_is_editable_with_the_documented_shape(env):
    body = env.scenes()
    assert set(body) == {"job_id", "editable", "reason", "lectures", "scenes", "edits", "limits"}
    assert body["editable"] is True and body["reason"] is None
    result = env.read(env.video / "video_result.json")
    assert len(body["scenes"]) == result["stages"]["scenes"]["scene_count"] and len(body["lectures"]) == result["stages"]["lecture"]["lecture_count"]
    assert all(s["script"] and s["target_chars"] and s["items"] for s in body["scenes"])
    assert body["scenes"][0]["edited"] is False and body["edits"] == {"count": 0, "history": []}
    assert env.c.get(body["lectures"][0]["video_url"]).status_code == 200


def test_doc_check_does_not_save_or_render(env):
    before = tree(env.dir)
    r = env.post(SCENE, "check", env.new_script())
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["changed"] is True
    assert tree(env.dir) == before and env.render.scenes == []
    assert not (env.video / "edits").exists()


# ---------------------------------------------------------------- 수정과 PPT 다시 내보내기


def test_doc_edit_rebuilds_only_that_scene_and_refreshes_pptx_notes(tmp_path):
    gate = threading.Event()
    render = EditRender(gate)
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    with TestClient(app) as c:
        e = approved(c, manager, settings, render)
        before = e.scenes()
        pptx_before = (e.video / "deck.pptx").read_bytes()
        new = e.new_script()
        r = e.post(SCENE, "edit", new)
        assert r.status_code == 202 and r.json() == {"job_id": e.job_id, "state": "running"}
        assert c.get(f"/api/jobs/{e.job_id}").json()["edit"] == {"state": "running", "scene": SCENE, "error": None}
        gate.set()
        done = e.wait_edit()
        assert done["state"] == "done" and done["edit"] == {"state": "done", "scene": SCENE, "error": None}
        assert manager.wait_idle()
        assert sorted(set(render.scenes)) == [SCENE]  # 고친 씬만 렌더

        view = e.scenes()
        s, s0 = view["scenes"][SCENE - 1], before["scenes"][SCENE - 1]
        assert s["script"] == new and s["edited"] is True and s["original_script"] == s0["script"]
        assert view["edits"]["count"] == 1 and view["edits"]["history"][0]["rendered_scenes"] == [SCENE]
        assert [x["script"] for i, x in enumerate(view["scenes"]) if i != SCENE - 1] == \
            [x["script"] for i, x in enumerate(before["scenes"]) if i != SCENE - 1]  # fmt: skip
        assert view["lectures"][0]["duration_sec"] != before["lectures"][0]["duration_sec"] or view["lectures"][-1]["duration_sec"] != before["lectures"][-1]["duration_sec"]
        assert c.get(view["lectures"][0]["video_url"]).status_code == 200
        assert (e.video / "edits" / "original_scenes.json").is_file() and not (e.dir / "edits").exists()  # 기록은 video/ 아래
        assert not (e.dir / EDIT_PENDING_NAME).exists() and not (e.video / "edits" / ".lock").exists()
        assert (e.video / o2v.STAGE_DIRS["lecture"] / "lectures.json").is_file()

        # PPT 받기: 노트만 새 대본, 파일은 교체됨, 임시 파일 없음
        assert (e.video / "deck.pptx").read_bytes() != pptx_before and not (e.video / "deck.pptx.tmp").exists()
        got = c.get(f"/api/jobs/{e.job_id}/deck.pptx")
        assert got.status_code == 200 and got.content[:4] == b"PK\x03\x04"
        notes = [sl.notes_slide.notes_text_frame.text for sl in Presentation(str(e.video / "deck.pptx")).slides]
        scripts = [x["script"] for x in view["scenes"]]
        assert notes == [notes_text({"script": t}) for t in scripts] and TAIL.strip() in notes[SCENE - 1]
        pptx = e.read(e.video / "video_result.json")["pptx"]
        assert pptx["file"] == "deck.pptx" and "stale" not in pptx and "error" not in pptx
        assert e.read(e.video / "video_result.json")["lectures"][0]["file"].startswith("3_lecture/")  # B 폴더 이름 유지
        again = e.post(SCENE, "edit", new)  # 바뀐 게 없으면 다시 만들지 않는다
        assert again.status_code == 200 and again.json() == {"job_id": e.job_id, "state": "done", "changed": False}


def test_doc_edit_keeps_status_and_result_files_apart(tmp_path):
    """video/status.json·video_result.json(edit_scene)과 작업 폴더 status.json(API)이 서로의 키를 덮어쓰지 않는다."""
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        e = approved(c, manager, settings, render)
        job0, video0 = e.read(e.dir / "status.json"), e.read(e.video / "status.json")
        assert tuple(job0["stages"]) == DOC_STAGES and job0["flow"] == "doc" and "input_key" not in job0
        assert tuple(video0["stages"]) == o2v.STAGES and "flow" not in video0 and "input_key" in video0
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        e.wait_edit()
        assert manager.wait_idle()
        job1, video1 = e.read(e.dir / "status.json"), e.read(e.video / "status.json")
        assert tuple(job1["stages"]) == DOC_STAGES and job1["flow"] == "doc" and job1["state"] == "done"  # 작업 상태는 자기 단계 그대로
        assert "input_key" not in job1 and job1["edit"] == {"state": "done", "scene": SCENE, "started_at": job1["edit"]["started_at"],
                                                           "finished_at": job1["edit"]["finished_at"], "error": None}  # fmt: skip
        assert tuple(video1["stages"]) == o2v.STAGES and "flow" not in video1 and video1["input_key"] == video0["input_key"]
        assert video1["state"] == "done" and video1["edit"]["count"] == 1 and video1["edit"]["state"] == "done"
        assert video1["edit"] != job1["edit"]  # 같은 이름의 edit 키지만 내용은 각자 것 (video 쪽에만 count)
        result = e.read(e.video / "video_result.json")
        assert result["edits"]["count"] == 1 and "stages" in result and "flow" not in result and "edit" not in result
        assert not (e.dir / "video_result.json").exists() and not (e.dir / "deck_result.json").exists()
        assert not (e.dir / o2v.STAGE_DIRS["script"]).exists() and not (e.dir / "3_script").exists()  # 작업 폴더 최상위에 단계 폴더가 생기지 않는다


def test_doc_script_text_is_only_in_the_scenes_response(env):
    new = env.new_script()
    assert env.post(SCENE, "edit", new).status_code == 202
    env.wait_edit()
    assert env.manager.wait_idle()
    for resp in (env.c.get(f"/api/jobs/{env.job_id}").json(), env.c.get("/api/jobs").json(),
                 env.post(SCENE, "check", new).json(), env.post(SCENE, "edit", "").json()):  # fmt: skip
        assert not any(TAIL.strip() in t for t in strings(resp))
    for name in ("status.json", "video_result.json"):  # 기록 파일에도 대본 본문이 없다 (본문은 edits/scripts, scenes.json 에만)
        assert TAIL.strip() not in (env.video / name).read_text(encoding="utf-8")
    assert TAIL.strip() not in (env.dir / "status.json").read_text(encoding="utf-8")
    assert any(TAIL.strip() in t for t in strings(env.scenes()))


# ---------------------------------------------------------------- PPT 다시 내보내기 실패는 코드만 남긴다


def test_pptx_refresh_failure_keeps_edit_and_old_file(env, monkeypatch):
    secret = TAIL.strip()

    def boom(scenes, out, **kw):
        out.write_bytes(b"partial")  # 쓰다 만 임시 파일
        raise RuntimeError(f"내 대본 {secret} 이 들어간 메시지")

    monkeypatch.setattr(scene_edit, "build_pptx", boom)
    pptx_before = (env.video / "deck.pptx").read_bytes()
    assert env.post(SCENE, "edit", env.new_script()).status_code == 202
    body = env.wait_edit()
    assert env.manager.wait_idle()
    assert body["edit"] == {"state": "done", "scene": SCENE, "error": None}  # 수정은 성공
    assert env.scenes()["scenes"][SCENE - 1]["edited"] is True
    assert (env.video / "deck.pptx").read_bytes() == pptx_before and not (env.video / "deck.pptx.tmp").exists()
    pptx = env.read(env.video / "video_result.json")["pptx"]
    assert pptx["stale"] is True and pptx["error"] == "pptx_failed" and pptx["slides"]
    for p in (env.video / "video_result.json", env.video / "status.json", env.dir / "status.json"):
        assert secret not in p.read_text(encoding="utf-8")
    assert env.c.get(f"/api/jobs/{env.job_id}/deck.pptx").status_code == 200  # 옛 PPT 가 그대로 나간다
    monkeypatch.undo()


def test_pptx_refresh_clears_stale_flag_on_the_next_success(env, monkeypatch):
    real = scene_edit.build_pptx
    monkeypatch.setattr(scene_edit, "build_pptx", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    env.post(SCENE, "edit", env.new_script())
    env.wait_edit()
    assert env.manager.wait_idle() and env.read(env.video / "video_result.json")["pptx"]["stale"] is True
    monkeypatch.setattr(scene_edit, "build_pptx", real)
    env.post(SCENE + 1, "edit", env.new_script(SCENE + 1))
    env.wait_edit()
    assert env.manager.wait_idle()
    assert "stale" not in env.read(env.video / "video_result.json")["pptx"]
    notes = [sl.notes_slide.notes_text_frame.text for sl in Presentation(str(env.video / "deck.pptx")).slides]
    assert TAIL.strip() in notes[SCENE - 1] and TAIL.strip() in notes[SCENE]


# ---------------------------------------------------------------- 실패와 겹침


def test_doc_failed_edit_returns_job_to_done_and_keeps_everything(tmp_path):
    render = EditRender(fail=True)
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    with TestClient(app) as c:
        e = approved(c, manager, settings, render)
        view = e.scenes()
        video = c.get(view["lectures"][0]["video_url"]).content
        script_before = (e.video / "2_script" / "scenes.json").read_bytes()
        pptx_before = (e.video / "deck.pptx").read_bytes()
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        body = e.wait_edit(("failed",))
        assert manager.wait_idle()
        assert body["state"] == "done" and body["edit"] == {"state": "failed", "scene": SCENE, "error": "render_failed"}
        assert all(s["state"] == "done" for s in body["stages"].values()) and set(body["stages"]) == set(DOC_STAGES)
        assert c.get(view["lectures"][0]["video_url"]).content == video
        assert (e.video / "2_script" / "scenes.json").read_bytes() == script_before  # 대본은 고치기 전으로
        assert (e.video / "deck.pptx").read_bytes() == pptx_before  # 실패하면 PPT 는 다시 만들지 않는다
        assert e.scenes()["scenes"][SCENE - 1]["edited"] is False and e.scenes()["edits"]["count"] == 0
        assert not (e.dir / EDIT_PENDING_NAME).exists() and not (e.video / "edits" / ".lock").exists()
        render.fail = False
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        assert e.wait_edit(("done",))["edit"]["error"] is None
        assert manager.wait_idle()


def test_doc_job_cannot_save_or_approve_outline_while_or_after_editing(tmp_path):
    """수정 중에도, 끝난 뒤에도 목차는 고칠 수도 다시 승인할 수도 없다 (not_in_review 409). 같은 approve_lock 으로 겹치지 않는다."""
    gate = threading.Event()
    render = EditRender(gate)
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    with TestClient(app) as c:
        e = approved(c, manager, settings, render)
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        for call in (lambda: c.put(f"/api/jobs/{e.job_id}/outline", json=PUT_BODY), lambda: c.post(f"/api/jobs/{e.job_id}/approve")):
            r = call()
            assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        other = e.post(SCENE + 1, "edit", e.scenes()["scenes"][SCENE]["script"] + TAIL)
        assert other.status_code == 409 and other.json()["error"] == "edit_busy"
        gate.set()
        e.wait_edit()
        assert manager.wait_idle()
        for call in (lambda: c.put(f"/api/jobs/{e.job_id}/outline", json=PUT_BODY), lambda: c.post(f"/api/jobs/{e.job_id}/approve")):
            r = call()
            assert r.status_code == 409 and r.json()["error"] == "not_in_review"


def test_doc_edit_is_not_allowed_before_approval_or_while_rendering(tmp_path):
    gate = threading.Event()
    render = FakeRender(gate)  # 승인 뒤 영상 만들기를 멈춰 둔다
    app, manager, settings, edit_render = build_doc(tmp_path, render=render)
    with TestClient(app) as c:
        job_id, body = make_review_job(c)
        assert body["state"] == "review"
        view = c.get(f"/api/jobs/{job_id}/scenes").json()
        assert view["editable"] is False and view["reason"] == "not_done" and view["scenes"] == []
        assert c.post(f"/api/jobs/{job_id}/scenes/1/edit", json={"script": "x"}).json()["error"] == "not_done"
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        running = c.get(f"/api/jobs/{job_id}/scenes").json()  # 승인 직후(영상 만드는 중)
        assert running["editable"] is False and running["reason"] == "not_done"
        for action in ("check", "edit"):
            r = c.post(f"/api/jobs/{job_id}/scenes/1/{action}", json={"script": "x"})
            assert r.status_code == 409 and r.json()["error"] == "not_done"
        gate.set()
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        assert edit_render.scenes == [] and not (settings.resolved_jobs_dir() / job_id / "video" / "edits").exists()


def test_doc_real_voice_result_is_not_editable(env):
    """WEB_REAL_AUTO 가 꺼진 서버(기본 설정)는 흐름 B 의 진짜 음성 결과도 고칠 수 없다 (켜진 서버는 test_api_scene_edit_real.py)."""
    path = env.video / "video_result.json"
    res = env.read(path)
    path.write_text(json.dumps({**res, "models": {**res["models"], "tts": "real"}}), encoding="utf-8")
    assert env.scenes()["reason"] == "real_edit_not_supported" and env.scenes()["scenes"] == []
    for action in ("check", "edit"):
        r = env.post(SCENE, action, "x")
        assert r.status_code == 409 and r.json()["error"] == "real_edit_not_supported"
    assert not (env.video / "edits").exists() and env.render.scenes == []


def test_doc_scene_number_out_of_range(env):
    n = len(env.scenes()["scenes"]) + 1
    for action in ("check", "edit"):
        assert env.post(n, action, "x").status_code == 404 and env.post(0, action, "x").status_code == 404


def test_doc_restart_during_edit_restores_script_and_state(tmp_path):
    gate = threading.Event()
    render = EditRender(gate)
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    with TestClient(app) as c:
        e = approved(c, manager, settings, render)
        script_before = (e.video / "2_script" / "scenes.json").read_bytes()
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        gate.set()
        assert manager.wait_idle()
    # 끊긴 수정을 흉내: 대본을 고친 채 edit 가 running 으로 남고 잠금 파일이 있다
    d = e.dir
    (d / EDIT_PENDING_NAME).write_bytes(script_before)
    (e.video / "2_script" / "scenes.json").write_bytes(b'{"scenes": []}')
    (e.video / "edits").mkdir(exist_ok=True)
    (e.video / "edits" / ".lock").write_text("")
    st = e.read(d / "status.json")
    (d / "status.json").write_text(json.dumps({**st, "state": "running", "edit": {"state": "running", "scene": SCENE}}), encoding="utf-8")
    app2, manager2, _, _ = build_doc(tmp_path)
    with TestClient(app2) as c2:
        # 서버가 다시 켜질 때(lifespan) sweep_interrupted 가 이미 돌았다
        st2 = e.read(d / "status.json")
        assert st2["state"] == "done" and st2["edit"]["error"] == "interrupted" and set(st2["stages"]) == set(DOC_STAGES)
        assert (e.video / "2_script" / "scenes.json").read_bytes() == script_before
        assert not (d / EDIT_PENDING_NAME).exists() and not (e.video / "edits" / ".lock").exists()
        assert c2.get(f"/api/jobs/{e.job_id}/deck.pptx").status_code == 200
