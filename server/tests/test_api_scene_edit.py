"""웹 API 대본 수정 (GET scenes, POST check, POST edit): TestClient + 가짜 렌더러만. 실제 API·실제 Remotion 렌더 없음."""

import json
import threading
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, KEY, FakeRender, pipeline_run_fn, strings, upload, wait_state

from api.jobs import EDIT_PENDING_NAME, JobManager
from api.main import create_app
from api.settings import ApiSettings
from pipeline.edit_scene import apply_scene_edit

OLD = "잠깐 숨을 고르고 이어 갈게요."
NEW = "잠시 쉬었다가 다음 내용으로 넘어갈게요."  # 길이가 달라야 mock 음성(글자 수로 길이)과 영상이 바뀐다
# 웹 mock 은 설명형(explainer)이다. 이 씬(image_focus)과 다음 씬(8)의 대본 끝에 OLD 문장이 있다. 스타일이 바뀌면 이 두 상수만 맞춘다
# (6번 표 슬라이드가 글 칸 표 explain_table 이 되면서 대본이 짧아져 7로 옮겼다)
SCENE = 7
pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


class _NoSubprocess:
    def run(self, *a, **k):
        raise AssertionError("진짜 Remotion(subprocess) 호출 시도")

    Popen = run


@pytest.fixture(autouse=True)
def no_real_calls(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setattr("pipeline.scene.subprocess", _NoSubprocess())  # 진짜 렌더(npx remotion)가 뜨면 테스트가 실패한다
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")


class EditRender(FakeRender):
    """수정에 쓰는 가짜 렌더러: 렌더한 씬 폴더 번호를 기록한다."""

    def __init__(self, gate=None, fail=False):
        super().__init__(gate, fail)
        self.scenes: list[int] = []

    def __call__(self, props_path, public_dir, out_mp4):
        self.scenes.append(int(Path(out_mp4).parent.name))
        super().__call__(props_path, public_dir, out_mp4)


class Env:
    def __init__(self, client, manager, settings, job_id, render):
        self.c, self.manager, self.job_id, self.render = client, manager, job_id, render
        self.dir = settings.resolved_jobs_dir() / job_id

    def scenes(self):
        return self.c.get(f"/api/jobs/{self.job_id}/scenes").json()

    def url(self, n, action):
        return f"/api/jobs/{self.job_id}/scenes/{n}/{action}"

    def post(self, n, action, script, **kw):
        return self.c.post(self.url(n, action), json={"script": script}, **kw)

    def new_script(self, n=SCENE):
        script = self.scenes()["scenes"][n - 1]["script"]
        assert OLD in script
        return script.replace(OLD, NEW)

    def wait_edit(self, states=("done", "failed"), timeout=30):
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            body = self.c.get(f"/api/jobs/{self.job_id}").json()
            if (body.get("edit") or {}).get("state") in states and body["state"] in ("done", "failed"):
                return body
            time.sleep(0.02)
        raise AssertionError(f"timeout: {body}")


def build(tmp_path, render=None, edit_render=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, **kw)
    edit_render = edit_render or EditRender()
    edit_fn = partial(apply_scene_edit, render=edit_render, probe=edit_render.probe, concat=edit_render.concat)
    manager = JobManager(settings, pipeline_run_fn(render or FakeRender()), edit_fn=edit_fn)
    return create_app(settings, manager=manager), manager, settings, edit_render


@pytest.fixture
def env(tmp_path):
    app, manager, settings, render = build(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()  # done 직후 결과 파일이 쓰이기 전에 수정 요청이 가지 않게
        yield Env(c, manager, settings, job_id, render)
        assert manager.wait_idle()


# ---------------------------------------------------------------- GET scenes


def test_scenes_view_has_the_documented_shape(env):
    body = env.scenes()
    assert set(body) == {"job_id", "editable", "reason", "lectures", "scenes", "edits", "limits"}
    assert body["editable"] is True and body["reason"] is None and body["job_id"] == env.job_id
    assert body["limits"] == {"length_tolerance": 0.1, "max_length_ratio": 2.0, "sentence_max_chars": 50}
    assert body["edits"] == {"count": 0, "history": []}
    lec = body["lectures"][0]
    assert lec["n"] == 1 and lec["video_url"] == f"/api/jobs/{env.job_id}/lectures/1/video?v={lec['video_version']}" and lec["duration_sec"] > 0
    assert env.c.get(lec["video_url"]).status_code == 200
    scenes = body["scenes"]
    assert [s["n"] for s in scenes] == list(range(1, len(scenes) + 1)) and len(scenes) >= 5
    keys = {"n", "lecture", "title", "template", "items", "script", "original_script", "edited", "chars", "target_chars",
            "start_sec", "duration_sec", "cues", "cue_remove", "placeable"}  # fmt: skip  (no_cue 는 강조를 뺀 장면만, placeable 은 화면 배치)
    # placeable_reason: v4 설명형·표지만 ("v4_pending", 화면 배치 준비 중, media/placement.py)
    assert all(set(s) - {"placeable_reason"} == keys and s.get("placeable_reason", "v4_pending") == "v4_pending" for s in scenes)
    assert scenes[0]["start_sec"] == 0 and scenes[1]["start_sec"] == pytest.approx(scenes[0]["duration_sec"])  # 강의 안에서 이어 붙인다
    assert all(s["script"] == s["original_script"] and s["edited"] is False for s in scenes)
    with_items = next(s for s in scenes if s["items"])
    assert "{{e1}}" in with_items["script"] and [c["marker"] for c in with_items["cues"]] == [f"e{i}" for i in range(1, len(with_items["items"]) + 1)]
    ts = [c["t"] for c in with_items["cues"]]  # 설명형은 첫 큐가 0초가 아닐 수 있다 (앞 문장을 먼저 말한다)
    assert all(isinstance(t, int | float) for t in ts) and ts[0] >= 0 and ts == sorted(ts) and ts[-1] < with_items["duration_sec"]
    image = [s for s in scenes if s["template"] == "image_focus"]
    assert image and image[0]["items"][0] == "그림"  # 그림이 있는 화면은 첫 항목이 "그림"


# ---------------------------------------------------------------- 대본 본문 규칙: GET .../scenes 에서만


def script_strings(env) -> list[str]:
    data = json.loads((env.dir / "3_script" / "scenes.json").read_text(encoding="utf-8"))
    return [s for sc in data["scenes"] for s in (sc["script"], *sc["script"].replace("}}", "{{").split("{{")) if len(s) >= 12]


def test_script_text_is_only_in_the_scenes_response(env):
    texts = script_strings(env)
    assert len(texts) > 20
    others = [env.c.get("/api/jobs").text, env.c.get(f"/api/jobs/{env.job_id}").text, env.c.get("/api/config").text,
              env.c.get("/api/health").text, env.c.get(f"/api/jobs/{env.job_id}/scenes/99/check").text,
              env.post(99, "check", "x").text, env.post(SCENE, "check", "").text, env.c.get(f"/api/jobs/{'0' * 32}/scenes").text]  # fmt: skip
    check = env.post(SCENE, "check", env.new_script())
    assert check.status_code == 200
    others.append(check.text)  # 검사 응답에도 대본 문장은 없다 (숫자와 코드만)
    bad = env.post(SCENE, "check", "{{e1}}" + "가" * 500)
    others.append(bad.text)
    res = env.post(SCENE, "edit", env.new_script())
    assert res.status_code == 202
    others.append(res.text)
    body = env.wait_edit()  # 수정 중과 수정 뒤의 상태·목록 응답에도 없다
    others += [json.dumps(body, ensure_ascii=False), env.c.get("/api/jobs").text, env.c.get(f"/api/jobs/{env.job_id}").text]
    blob = "\n".join(others)
    assert [t for t in texts if t in blob] == []
    assert NEW not in blob
    view = json.dumps(env.scenes(), ensure_ascii=False)  # 본문은 이 응답에만 있다
    assert NEW in view and sum(t in view for t in texts) > 10


def test_job_and_error_responses_have_no_script_or_paths_after_edit(env, tmp_path):
    env.post(SCENE, "edit", env.new_script())
    body = env.wait_edit()
    assert set(body["edit"]) == {"state", "scene", "error"} and body["edit"] == {"state": "done", "scene": SCENE, "error": None}
    blob = json.dumps(body, ensure_ascii=False)
    for forbidden in (str(tmp_path), "/home", "3_script", "edits/", EDIT_PENDING_NAME, "scenes.json", KEY):
        assert forbidden not in blob, forbidden


# ---------------------------------------------------------------- check

def snapshot(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def test_check_does_not_save_or_render(env):
    before = snapshot(env.dir)
    r = env.post(SCENE, "check", env.new_script())
    body = r.json()
    assert r.status_code == 200 and set(body) == {"ok", "changed", "chars", "target_chars", "errors", "warnings"}
    assert body["ok"] is True and body["changed"] is True and body["errors"] == [] and body["target_chars"] > 0
    same = env.post(SCENE, "check", env.scenes()["scenes"][SCENE - 1]["script"]).json()
    assert same["changed"] is False
    assert snapshot(env.dir) == before and env.render.scenes == []


@pytest.mark.parametrize("make,kind", [
    (lambda s: "", "empty_script"),
    (lambda s: s.replace("{{e2}}", "{{e2"), "marker_"),  # 닫히지 않음 (빠진 마커는 저장 전에 보정된다: 아래 테스트)
    (lambda s: s + "{{e9}}", "marker_"),
    (lambda s: "{{e1}}" + "가" * 900, "too_long"),
])  # fmt: skip
def test_check_reports_rejections_as_numbers_and_codes(env, make, kind):
    r = env.post(SCENE, "check", make(env.scenes()["scenes"][SCENE - 1]["script"]))
    body = r.json()
    assert r.status_code == 200 and body["ok"] is False and body["errors"]
    assert any(e["kind"].startswith(kind) for e in body["errors"]), body
    assert all(isinstance(v, int | float | str | bool) for e in body["errors"] for v in e.values())
    assert set(body) == {"ok", "changed", "chars", "target_chars", "errors", "warnings"}


def test_check_too_long_has_numbers(env):
    body = env.post(SCENE, "check", "{{e1}}" + "가" * 900).json()
    err = next(e for e in body["errors"] if e["kind"] == "too_long")
    assert err["chars"] > err["max"] == 2 * err["target"]


def test_check_warns_on_long_sentence_but_passes(env):
    script = env.scenes()["scenes"][SCENE - 1]["script"]
    long = script.replace(OLD, "가" * 55 + "에 대해 천천히 설명을 이어서 해 볼게요.")
    body = env.post(SCENE, "check", long).json()
    assert any(w["kind"] == "sentence_too_long" and w["max"] == 50 for w in body["warnings"])
    assert not [e for e in body["errors"] if e["kind"] == "too_long"]


# ---------------------------------------------------------------- edit 흐름

def _slow_thumb_setup(tmp_path):
    """썸네일 생성이 끝나지 않게 붙잡아 둔 서버: status 는 done 인데 렌더 스레드는 썸네일 단계에 있는 틈을 만든다."""
    thumb_started, thumb_gate = threading.Event(), threading.Event()

    def slow_thumb(d):
        thumb_started.set()
        assert thumb_gate.wait(30)

    app, manager, settings, _ = build(tmp_path, edit_render=EditRender())
    manager.thumb_fn = slow_thumb
    return app, manager, settings, thumb_started, thumb_gate


def test_next_edit_starts_right_after_done_even_while_thumbnail_runs(tmp_path):
    """끝난 직후 곧바로 다음 장면을 시작해도 통과한다 (예전: 썸네일이 끝나기 전까지 _active 가 남아 409 edit_busy)."""
    app, manager, settings, thumb_started, thumb_gate = _slow_thumb_setup(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert thumb_started.wait(30)  # 처음 영상의 썸네일이 붙잡혀 있다: status 는 done 이고 슬롯은 비었다
        e = Env(c, manager, settings, job_id, None)
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        e.wait_edit()
        assert not manager.is_active(job_id) and manager.wait_stopped(job_id, 0.05) is False  # 썸네일은 아직 돈다
        second = e.post(SCENE + 1, "edit", e.scenes()["scenes"][SCENE]["script"].replace(OLD, NEW))
        assert second.status_code == 202 and second.json()["state"] == "running"
        thumb_gate.set()
        e.wait_edit()
        assert manager.wait_idle()


def test_still_running_edit_is_refused_and_logged(tmp_path, caplog):
    """진짜로 작업 중이면 거절하고, 로그 한 줄에 job_id 앞 8자·장면·이유만 남는다 (대본·경로·비밀 값 없음)."""
    import logging

    gate = threading.Event()
    app, manager, settings, _ = build(tmp_path, edit_render=EditRender(gate))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        e = Env(c, manager, settings, job_id, None)
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        with caplog.at_level(logging.INFO, logger="api.scene_edit"):
            other = e.post(SCENE + 1, "edit", e.scenes()["scenes"][SCENE]["script"].replace(OLD, NEW))
        assert other.status_code == 409 and other.json()["error"] == "edit_busy"
        lines = [r.getMessage() for r in caplog.records if "edit refused" in r.getMessage()]
        assert lines == [f"job {job_id[:8]} scene {SCENE + 1} edit refused: edit_busy (status_running=True, active=True)"]
        gate.set()
        e.wait_edit()
        assert manager.wait_idle()


def test_wait_stopped_also_waits_for_thumbnail_after_slot_is_released(tmp_path):
    """슬롯은 썸네일 전에 비지만 wait_stopped 는 썸네일이 끝나야 True 다 (삭제가 지운 폴더에 파일을 만들게 두지 않는 방어.
    다 만든 영상은 원래 삭제할 수 없어서 지금은 겹칠 일이 없다)."""
    app, manager, settings, thumb_started, thumb_gate = _slow_thumb_setup(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        assert thumb_started.wait(30)
        wait_state(c, job_id, ("done",))
        assert not manager.is_active(job_id)
        assert manager.wait_stopped(job_id, 0.05) is False  # 썸네일이 아직 돈다
        thumb_gate.set()
        assert manager.wait_stopped(job_id, 10) is True
        assert manager.wait_stopped(job_id, 0.05) is True


def test_edit_rebuilds_only_that_scene(tmp_path):
    gate = threading.Event()
    render = EditRender(gate)
    app, manager, settings, _ = build(tmp_path, edit_render=render)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        e = Env(c, manager, settings, job_id, render)
        before_view = e.scenes()
        new = e.new_script()
        r = e.post(SCENE, "edit", new)
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running"}
        first = c.get(f"/api/jobs/{job_id}").json()  # 202 직후 첫 폴링에서 edit 가 running
        assert first["edit"] == {"state": "running", "scene": SCENE, "error": None}
        # 렌더 중 겹치는 요청은 거절: 같은 작업의 다른 수정은 edit_busy, 다른 업로드는 busy, 목차 저장은 흐름 B 전용이라 not_in_review
        other = e.post(SCENE + 1, "edit", e.scenes()["scenes"][SCENE]["script"].replace(OLD, NEW))
        assert other.status_code == 409 and other.json()["error"] == "edit_busy"
        assert upload(c).status_code == 429
        put = c.put(f"/api/jobs/{job_id}/outline", json={})
        assert put.status_code == 409 and put.json()["error"] == "not_in_review"
        gate.set()
        done = e.wait_edit()
        assert done["state"] == "done" and done["edit"] == {"state": "done", "scene": SCENE, "error": None}
        assert manager.wait_idle()
        assert sorted(set(render.scenes)) == [SCENE]  # 고친 씬만 렌더
        view = e.scenes()
        assert view["scenes"][SCENE - 1]["script"] == new and view["scenes"][SCENE - 1]["edited"] is True
        assert view["scenes"][SCENE - 1]["original_script"] == before_view["scenes"][SCENE - 1]["script"]
        assert view["scenes"][SCENE - 1]["chars"] == before_view["scenes"][SCENE - 1]["chars"] - len(OLD) + len(NEW)
        assert view["edits"]["count"] == 1 and view["edits"]["history"][0]["scene"] == SCENE
        assert view["edits"]["history"][0]["rendered_scenes"] == [SCENE] and view["edits"]["history"][0]["state"] == "done"
        assert [s["script"] for i, s in enumerate(view["scenes"]) if i != SCENE - 1] == \
            [s["script"] for i, s in enumerate(before_view["scenes"]) if i != SCENE - 1]  # fmt: skip
        assert view["lectures"][0]["duration_sec"] != before_view["lectures"][0]["duration_sec"]
        assert c.get(view["lectures"][0]["video_url"]).status_code == 200
        assert not (env_dir(settings, job_id) / EDIT_PENDING_NAME).exists()
        again = e.post(SCENE, "edit", new)  # 끝난 뒤 같은 대본: 바뀐 게 없으면 다시 만들지 않는다
        assert again.status_code == 200 and again.json() == {"job_id": job_id, "state": "done", "changed": False}


def env_dir(settings, job_id) -> Path:
    return settings.resolved_jobs_dir() / job_id


def test_edit_changes_script_only_not_screen_text(env):
    folder = env.dir / "3_script" / "scenes.json"
    before = json.loads(folder.read_text(encoding="utf-8"))["scenes"]
    env.post(SCENE, "edit", env.new_script())
    env.wait_edit()
    after = json.loads(folder.read_text(encoding="utf-8"))["scenes"]
    assert after[SCENE - 1]["script"] != before[SCENE - 1]["script"]
    strip = lambda scenes: [{k: v for k, v in s.items() if k != "script"} for s in scenes]  # noqa: E731
    assert strip(after) == strip(before)  # 제목, 화면 글(bullets), 템플릿은 그대로


def test_missing_marker_without_no_cue_is_put_back_on_save(env):
    """no_cue 없이 마커가 빠진 대본(실수): 검사는 보정된 대본으로 통과하고, 저장하면 그 마커가 다시 들어가 있다."""
    script = env.scenes()["scenes"][SCENE - 1]["script"]
    dropped = script.replace("{{e2}}", "").replace(OLD, NEW)
    assert env.post(SCENE, "check", dropped).json()["ok"] is True
    assert env.post(SCENE, "edit", dropped).status_code == 202
    env.wait_edit(("done",))
    assert env.manager.wait_idle()
    saved = env.scenes()["scenes"][SCENE - 1]
    assert saved["script"].count("{{e2}}") == 1 and "no_cue" not in saved


def test_cue_removal_over_the_api_is_blocked_on_explainer_and_image_scenes(env):
    """GET scenes 의 cue_remove 로 화면이 확인창·안내를 고른다. 설명형·그림 화면에 no_cue 를 보내면 검사·저장 모두 거절."""
    scenes = env.scenes()["scenes"]
    assert {s["template"]: s["cue_remove"] for s in scenes}["explain_lines"] == "blocked"
    assert all(s["cue_remove"] == "blocked" for s in scenes if s["template"].startswith("explain_") or s["template"] == "image_focus")
    n = next(i for i, s in enumerate(scenes, 1) if s["template"] == "explain_lines")
    script = scenes[n - 1]["script"].replace("{{e2}}", "")
    check = env.c.post(env.url(n, "check"), json={"script": script, "no_cue": ["e2"]}).json()
    assert check["ok"] is False and "cue_remove_not_allowed" in [e["kind"] for e in check["errors"]]
    r = env.c.post(env.url(n, "edit"), json={"script": script, "no_cue": ["e2"]})
    assert r.status_code == 422 and r.json()["error"] == "script_invalid"
    for bad in ({"script": script, "no_cue": "e2"}, {"script": script, "no_cue": ["e2", "e2"]}, {"script": script, "no_cue": ["x"]},
                {"script": script, "no_cue": ["e2"], "llm": "x"}):  # fmt: skip
        assert env.c.post(env.url(n, "edit"), json=bad).status_code == 400
    assert env.render.scenes == [] and not (env.dir / "edits").exists()


def test_edit_refuses_what_check_refuses(env):
    r = env.post(SCENE, "edit", "{{e1}}" + "가" * 900)
    assert r.status_code == 422 and r.json()["error"] == "script_invalid"
    assert env.post(SCENE, "edit", "").status_code == 422
    assert env.post(SCENE, "edit", env.scenes()["scenes"][SCENE - 1]["script"].replace("{{e2}}", "{{e9}}")).json()["error"] == "script_invalid"
    assert env.render.scenes == [] and not (env.dir / "edits").exists()


# ---------------------------------------------------------------- 실패와 재시작: 영상과 PPT 받기가 그대로 나간다

def test_failed_edit_returns_job_to_done_and_keeps_video(tmp_path):
    render = EditRender(fail=True)
    app, manager, settings, _ = build(tmp_path, edit_render=render)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        e = Env(c, manager, settings, job_id, render)
        view = e.scenes()
        video = c.get(view["lectures"][0]["video_url"]).content
        script_before = (e.dir / "3_script" / "scenes.json").read_bytes()
        new = e.new_script()
        assert e.post(SCENE, "edit", new).status_code == 202
        body = e.wait_edit(("failed",))
        assert manager.wait_idle()
        assert body["state"] == "done" and body["edit"] == {"state": "failed", "scene": SCENE, "error": "render_failed"}
        assert body["result"]["lecture_count"] >= 1 and all(s["state"] == "done" for s in body["stages"].values())
        assert c.get(view["lectures"][0]["video_url"]).status_code == 200  # 영상 API 그대로
        assert c.get(view["lectures"][0]["video_url"]).content == video
        assert (e.dir / "3_script" / "scenes.json").read_bytes() == script_before  # 대본은 고치기 전으로
        assert e.scenes()["scenes"][SCENE - 1]["edited"] is False and e.scenes()["edits"]["count"] == 0
        assert not (e.dir / EDIT_PENDING_NAME).exists() and not (e.dir / "edits" / ".lock").exists()
        render.fail = False  # 같은 작업을 다시 고칠 수 있다
        assert e.post(SCENE, "edit", new).status_code == 202
        assert e.wait_edit(("done",))["edit"]["error"] is None
        assert manager.wait_idle()


def test_failed_edit_never_writes_or_shows_a_failed_job_state(tmp_path, monkeypatch):
    """장면 수정이 실패해도 작업 status.json 의 state 는 running -> done 으로만 바뀐다 (failed 를 거치지 않는다).
    화면은 state 가 failed 면 끝난 것으로 보고 폴링을 멈춘다(App.jsx WAIT_STATES). 예전에는 edit_scene 이 failed 를 쓰고
    finish_edit_failed 가 수 ms 뒤 done 으로 되돌려, 그 사이에 폴링하면 실패 화면에서 멈췄다."""
    import api.jobs as jobs_mod
    import pipeline.edit_scene as es_mod

    written = []  # 작업 status.json 에 쓴 (state, edit.state) 차례대로

    def recorder(orig):
        def write(path, data):
            if Path(path).name == "status.json" and Path(path).parent.parent == settings.resolved_jobs_dir():
                written.append((data.get("state"), (data.get("edit") or {}).get("state")))
            return orig(path, data)

        return write

    render = EditRender(fail=True)
    app, manager, settings, _ = build(tmp_path, edit_render=render)
    monkeypatch.setattr(es_mod, "_write_json_atomic", recorder(es_mod._write_json_atomic))
    monkeypatch.setattr(jobs_mod, "write_json_atomic", recorder(jobs_mod.write_json_atomic))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        e = Env(c, manager, settings, job_id, render)
        written.clear()
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        seen = []  # 화면처럼 쉬지 않고 폴링한 응답의 state
        while True:
            body = c.get(f"/api/jobs/{job_id}").json()
            seen.append(body["state"])
            if (body.get("edit") or {}).get("state") in ("done", "failed") and not manager.is_active(job_id):
                break
        assert manager.wait_idle()
        final = c.get(f"/api/jobs/{job_id}").json()
    assert written and all(state != "failed" for state, _ in written), written
    assert written[-1] == ("done", "failed")
    assert "failed" not in seen, seen
    assert final["state"] == "done" and final["edit"] == {"state": "failed", "scene": SCENE, "error": "render_failed"}


def _reversed_ids(script):
    """마커 자리는 그대로 두고 번호만 거꾸로 (e1 e2 e3 -> e3 e2 e1): 항목을 거꾸로 말하는 대본과 같은 마커 차례."""
    import re

    ids = re.findall(r"\{\{(e[0-9]+)\}\}", script)
    it = iter(reversed(ids))
    return re.sub(r"\{\{e[0-9]+\}\}", lambda _m: "{{" + next(it) + "}}", script), ids


def test_reordered_markers_on_an_explainer_scene_warn_save_and_cue_by_id(env):
    """설명형(explain_lines) 장면에서 강조 순서를 바꾸면: 검사는 경고만, 저장되고, 큐는 마커 id 로 그 항목에 붙는다."""
    n = next(i for i, s in enumerate(env.scenes()["scenes"], 1) if s["template"] == "explain_lines" and s["script"].count("{{e") >= 3)
    script, ids = _reversed_ids(env.scenes()["scenes"][n - 1]["script"])
    check = env.post(n, "check", script).json()
    assert check["ok"] is True and check["errors"] == [] and "marker_order" in [w["kind"] for w in check["warnings"]]
    assert env.post(n, "edit", script).status_code == 202
    assert env.wait_edit(("done",))["edit"]["error"] is None
    assert env.manager.wait_idle()
    assert env.scenes()["scenes"][n - 1]["script"] == script  # 바꾼 순서 그대로 저장
    props = json.loads((env.dir / "4_lecture" / "scenes" / f"{n:02d}" / "props.json").read_text(encoding="utf-8"))
    cues = props["cues"]
    assert [c["target"] for c in cues] == list(reversed(ids))  # 말하는 차례대로 en … e1
    assert [c["t"] for c in cues] == sorted(c["t"] for c in cues)
    from media.cues import parse_markers

    by_id = {m.id: m.char_index for m in parse_markers(script).markers}
    assert by_id[ids[-1]] < by_id[ids[0]]  # 마지막 항목의 마커가 대본 앞에 있고, 그 큐가 먼저 온다
    t = {c["target"]: c["t"] for c in cues}
    assert all((by_id[a] < by_id[b]) == (t[a] < t[b]) for a in ids for b in ids if a != b)  # 큐 시각은 그 id 마커의 자리 순서 그대로


def test_reordered_markers_on_an_image_scene_are_still_refused(env):
    """그림 e1 이 있는 image_focus 는 예전처럼 순서를 바꾸면 거절 (저장 안 됨)."""
    script, _ = _reversed_ids(env.scenes()["scenes"][SCENE - 1]["script"])
    assert env.scenes()["scenes"][SCENE - 1]["template"] == "image_focus"
    check = env.post(SCENE, "check", script).json()
    assert check["ok"] is False and [e["kind"] for e in check["errors"]] == ["marker_order"]
    assert env.post(SCENE, "edit", script).status_code == 422


def test_pptx_download_survives_failed_edit_on_doc_style_state(tmp_path):
    """흐름 B 의 PPT 받기는 상태가 done 일 때 나간다: 같은 되돌림(finish_edit_failed)이 그 상태를 지키는지 확인한다."""
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app):
        d = settings.resolved_jobs_dir() / ("a" * 32)
        (d / "video").mkdir(parents=True)
        (d / "video" / "deck.pptx").write_bytes(b"PK\x03\x04x")
        (d / "job.json").write_text(json.dumps({"flow": "doc", "display_name": "x", "created_at": "2026-10-30T00:00:00+00:00"}), encoding="utf-8")
        st = {"flow": "doc", "state": "running", "stage": "lecture", "stages": {"lecture": {"state": "failed", "error": "x"}},
              "edit": {"state": "running", "scene": 1}}
        (d / "status.json").write_text(json.dumps(st), encoding="utf-8")
        manager.store.finish_edit_failed(d, None, "interrupted")
        assert json.loads((d / "status.json").read_text())["state"] == "done"
        r = TestClient(app).get(f"/api/jobs/{'a' * 32}/deck.pptx")
        assert r.status_code == 200 and r.content[:4] == b"PK\x03\x04"


def test_restart_during_edit_returns_job_to_done(tmp_path):
    gate = threading.Event()
    render = EditRender(gate)
    app, manager, settings, _ = build(tmp_path, edit_render=render)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        e = Env(c, manager, settings, job_id, render)
        view = e.scenes()
        url = view["lectures"][0]["video_url"]
        original = (e.dir / "3_script" / "scenes.json").read_bytes()
        assert e.post(SCENE, "edit", e.new_script()).status_code == 202
        import time
        end = time.monotonic() + 10
        while (e.dir / "3_script" / "scenes.json").read_bytes() == original and time.monotonic() < end:
            time.sleep(0.02)  # edit_scene 이 새 대본을 쓰고 렌더에서 멈춘 상태 (서버가 끊긴 순간)
        assert (e.dir / "edits" / ".lock").exists() and (e.dir / EDIT_PENDING_NAME).exists()
        # 서버를 다시 켠다 (새 앱의 lifespan 이 sweep_interrupted 를 부른다). 옛 스레드는 끝까지 풀어 주고 아래에서 정리한다
        app2, manager2, _, _ = build(tmp_path)
        with TestClient(app2) as c2:
            body = c2.get(f"/api/jobs/{job_id}").json()
            assert body["state"] == "done" and body["edit"] == {"state": "failed", "scene": SCENE, "error": "interrupted"}
            assert c2.get(url).status_code == 200  # 영상 API 그대로
            assert (e.dir / "3_script" / "scenes.json").read_bytes() == original
            assert not (e.dir / "edits" / ".lock").exists() and not (e.dir / EDIT_PENDING_NAME).exists()
        gate.set()
        assert manager.wait_idle()


def test_restart_still_marks_plain_running_jobs_interrupted(tmp_path):
    app, manager, settings, _ = build(tmp_path)
    with TestClient(app):
        pass
    d = settings.resolved_jobs_dir() / ("b" * 32)
    d.mkdir(parents=True)
    st = {"state": "running", "stage": "lecture", "stages": {"lecture": {"state": "running"}}}
    (d / "status.json").write_text(json.dumps(st), encoding="utf-8")
    app2, *_ = build(tmp_path)
    with TestClient(app2) as c:
        assert c.get(f"/api/jobs/{'b' * 32}").json()["state"] == "failed"


# ---------------------------------------------------------------- 고칠 수 없는 작업

def test_real_voice_result_is_not_editable(env):
    """WEB_REAL_AUTO 가 꺼진 서버(기본 설정)는 진짜 음성 결과를 고칠 수 없다 (켜진 서버는 test_api_scene_edit_real.py)."""
    res = env.dir / "deck_result.json"
    data = json.loads(res.read_text(encoding="utf-8"))
    data["models"]["tts"] = "real"
    res.write_text(json.dumps(data), encoding="utf-8")
    body = env.scenes()
    assert body["editable"] is False and body["reason"] == "real_edit_not_supported" and body["scenes"] == [] and body["lectures"] == []
    for action in ("check", "edit"):
        r = env.post(SCENE, action, "x")
        assert r.status_code == 409 and r.json()["error"] == "real_edit_not_supported", action
    assert not (env.dir / "edits").exists() and env.render.scenes == []


def test_doc_flow_job_is_not_editable(env):
    """흐름 B 는 이제 고칠 수 있다 (editable: true). flow 표시만 doc 으로 바꾼 가짜 작업이 아니라 진짜 B 작업(승인 뒤 완성)으로 확인한다."""
    from test_api_doc import MD, make, review_job

    if not MD.exists():
        pytest.skip("samples/ missing")
    app, manager, settings = make(env.dir.parent.parent / "doc_b")
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        body = c.get(f"/api/jobs/{job_id}/scenes").json()
        assert body["editable"] is True and body["reason"] is None and body["scenes"] and body["lectures"]


def test_example_job_is_not_editable(env):
    meta = json.loads((env.dir / "job.json").read_text(encoding="utf-8"))
    (env.dir / "job.json").write_text(json.dumps({**meta, "kind": "example"}), encoding="utf-8")
    assert env.scenes()["reason"] == "real_edit_not_supported"
    assert env.post(SCENE, "edit", "x").json()["error"] == "real_edit_not_supported"


def test_unfinished_job_is_not_editable(tmp_path):
    gate = threading.Event()
    app, manager, settings, render = build(tmp_path, render=FakeRender(gate))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        e = Env(c, manager, settings, job_id, render)
        body = e.scenes()
        assert body["editable"] is False and body["reason"] == "not_done" and body["scenes"] == []
        r = e.post(SCENE, "edit", "x")
        assert r.status_code == 409 and r.json()["error"] == "not_done"
        gate.set()
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()


# ---------------------------------------------------------------- 입력 검사

@pytest.mark.parametrize("n", ["0", "99", "abc", "-1", "1.5", "٣"])
def test_scene_number_out_of_range(env, n):
    for action in ("check", "edit"):
        r = env.post(n, action, "x")
        assert r.status_code == 404 and r.json()["error"] == "scene_out_of_range", (n, action, r.text)


def test_bad_requests(env):
    url = env.url(SCENE, "check")
    assert env.c.post(url, content=b"not json", headers={"Content-Type": "application/json"}).json()["error"] == "bad_request"
    assert env.c.post(url, json={"script": 5}).json()["error"] == "bad_request"
    assert env.c.post(url, json={"script": "x", "tts": "real"}).json()["error"] == "bad_request"  # 다른 필드는 무시하지 않고 거절
    assert env.c.post(url, json=["x"]).json()["error"] == "bad_request"
    assert env.c.post(url, data={"script": "x"}).json()["error"] == "bad_request"  # JSON 이 아님
    assert env.c.post(url + "?llm=real", json={"script": "x"}).json()["error"] == "unsupported_param"
    big = env.c.post(url, json={"script": "가" * 9000})
    assert big.status_code == 413 and big.json()["error"] == "script_too_large"
    assert env.c.post(f"/api/jobs/{'0' * 32}/scenes/1/check", json={"script": "x"}).status_code == 404
    assert env.c.post(f"/api/jobs/nope/scenes/1/edit", json={"script": "x"}).status_code == 404
    assert env.c.get(f"/api/jobs/{env.job_id}/scenes/1/check").status_code in (404, 405)
    assert env.render.scenes == [] and not (env.dir / "edits").exists()


def test_new_error_codes_are_registered():
    from api.uploads import ERROR_MESSAGES, STATUS_CODES

    for code, status in {"scene_out_of_range": 404, "script_invalid": 422, "script_too_large": 413, "edit_busy": 409, "not_done": 409,
                         "real_edit_not_supported": 409, "flow_not_supported": 409}.items():  # fmt: skip
        assert STATUS_CODES[code] == status and ERROR_MESSAGES[code]


def test_web_edit_is_always_mock(env):
    """수정 요청에 llm/tts/voice 를 실을 방법이 없고, mock 작업의 결과 폴더는 mock 음성 그대로다 (진짜 음성 수정은 서버 설정으로만 열린다)."""
    assert env.post(SCENE, "edit", env.new_script()).status_code == 202
    env.wait_edit()
    models = json.loads((env.dir / "deck_result.json").read_text(encoding="utf-8"))["models"]
    assert models["tts"] == "mock"
    assert env.c.post(env.url(SCENE, "edit") + "?tts=real", json={"script": "x"}).json()["error"] == "unsupported_param"
