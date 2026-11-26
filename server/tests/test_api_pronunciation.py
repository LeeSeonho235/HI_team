"""웹 API 읽는 법(발음) 수정: GET pronunciation, POST check, POST 저장. TestClient + 가짜 렌더러만 (실제 API·Remotion 없음)."""

import json
from functools import partial

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender, pipeline_run_fn, upload, wait_state
from test_api_scene_edit import GOOD, EditRender, Env, no_real_calls  # noqa: F401  (autouse 픽스처를 이 파일에도 건다)

from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from media.speech import GLOSSARY_FILE
from pipeline.edit_scene import apply_glossary_edit, apply_scene_edit

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


class PEnv(Env):
    def view(self):
        return self.c.get(f"/api/jobs/{self.job_id}/pronunciation").json()

    def check(self, entries, **kw):
        return self.c.post(f"/api/jobs/{self.job_id}/pronunciation/check", json={"entries": entries}, **kw)

    def save(self, entries, **kw):
        return self.c.post(f"/api/jobs/{self.job_id}/pronunciation", json={"entries": entries}, **kw)

    def unsure_word(self) -> str:
        unsure = self.view()["unsure"]
        assert unsure, "mock 대본에 영어 낱말이 하나는 있어야 한다"
        return unsure[0]["word"]


@pytest.fixture
def env(tmp_path):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", upload_rate_per_min=0)
    r = EditRender()
    kw = {"render": r, "probe": r.probe, "concat": r.concat}
    manager = JobManager(settings, pipeline_run_fn(FakeRender()), edit_fn=partial(apply_scene_edit, **kw),
                         glossary_fn=partial(apply_glossary_edit, **kw))  # fmt: skip
    with TestClient(create_app(settings, manager=manager)) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        yield PEnv(c, manager, settings, job_id, r)
        assert manager.wait_idle()


def test_view_shows_speech_preview_and_unsure_words(env):
    body = env.view()
    assert set(body) == {"job_id", "editable", "reason", "glossary", "added", "before", "scenes", "unsure"}
    assert body["editable"] is True and body["glossary"] == {} and body["added"] == [] and body["before"] == {}
    s = body["scenes"][0]
    assert set(s) == {"n", "text", "speech_text", "replacements"} and s["n"] == 1
    assert all(set(u) == {"word", "kind", "hint", "hints", "count", "scenes"} for u in body["unsure"])
    for sc in body["scenes"]:  # 바꾼 낱말의 위치는 대본 글자와 음성 글자 양쪽에서 그 낱말·읽는 법을 가리킨다
        for rp in sc["replacements"]:
            assert sc["text"][rp["text"][0]:rp["text"][1]] == rp["word"] and sc["speech_text"][rp["speech"][0]:rp["speech"][1]] == rp["say"]


def test_check_lists_changed_scenes_and_writes_nothing(env):
    word = env.unsure_word()
    body = env.check({word: "읽는법"}).json()
    assert body["ok"] is True and body["scenes"] and body["errors"] == []
    assert env.check({word: "{{e1}}"}).json() == {"ok": False, "scenes": [], "errors": [{"kind": "glossary_invalid"}]}
    assert not (env.dir / GLOSSARY_FILE).exists() and env.render.scenes == []


LONG = "새로등록한읽는법"  # mock 음성은 글자 수로 길이가 정해져 길이가 달라야 소리·영상이 바뀐다 (같으면 렌더 캐시 적중)


def test_save_rerenders_only_scenes_with_the_word(env):
    word = env.unsure_word()
    expected = env.check({word: LONG}).json()["scenes"]
    res = env.save({word: LONG})
    assert res.status_code == 202 and res.json() == {"job_id": env.job_id, "state": "running", "changed": True, "scenes": expected}
    job = env.wait_edit()
    assert job["edit"]["state"] == "done" and job["edit"]["scene"] is None and job["state"] == "done"
    assert sorted(set(env.render.scenes)) == expected  # 그 낱말이 든 씬만 다시 렌더
    body = env.view()
    assert body["glossary"] == {word: LONG} and body["added"] == [word] and word not in [u["word"] for u in body["unsure"]]
    n = expected[0]
    assert LONG in body["scenes"][n - 1]["speech_text"] and word in body["scenes"][n - 1]["text"]  # 대본(자막)은 그대로
    hist = env.scenes()["edits"]["history"]
    assert hist[-1]["kind"] == "glossary" and hist[-1]["scenes"] == expected and hist[-1]["scene"] is None
    # 지우면 원래대로
    assert env.save({word: None}).status_code == 202
    env.wait_edit()
    assert env.view()["glossary"] == {} and env.view()["added"] == []


def test_added_lists_only_words_added_in_this_video(env):
    """용어 사전에서 복사해 온 낱말(업로드 때 glossary.json)은 glossary 에만, 이 영상에서 추가한 낱말은 added 에도. 지우면 added 에서도 빠진다."""
    (env.dir / GLOSSARY_FILE).write_text(json.dumps({"words": {"Claude": "클로드"}}, ensure_ascii=False), encoding="utf-8")
    body = env.view()
    assert body["glossary"] == {"Claude": "클로드"} and body["added"] == []
    assert env.save({"ElevenLabs": "일레븐랩스"}).status_code == 200
    body = env.view()
    assert body["glossary"] == {"Claude": "클로드", "ElevenLabs": "일레븐랩스"} and body["added"] == ["ElevenLabs"]
    assert env.save({"ElevenLabs": None}).status_code == 200
    assert env.view()["added"] == []


def test_changing_a_copied_word_keeps_its_first_reading_for_undo(env):
    """용어 사전에서 복사해 온 낱말을 이 영상에서 고치면 added 에 들고 before 에 처음 읽는 법이 남는다.
    그 값으로 되돌리면(✕) added·before 에서 빠진다 (용어 사전에서 온 낱말로 돌아간다)."""
    (env.dir / GLOSSARY_FILE).write_text(json.dumps({"words": {"Claude": "클로드"}}, ensure_ascii=False), encoding="utf-8")
    assert env.save({"Claude": "클라우드"}).status_code == 200
    body = env.view()
    assert body["glossary"] == {"Claude": "클라우드"} and body["added"] == ["Claude"] and body["before"] == {"Claude": "클로드"}
    assert env.save({"Claude": "클로오드"}).status_code == 200  # 다시 고쳐도 처음 값은 그대로
    assert env.view()["before"] == {"Claude": "클로드"}
    assert env.save({"Claude": "클로드"}).status_code == 200
    body = env.view()
    assert body["glossary"] == {"Claude": "클로드"} and body["added"] == [] and body["before"] == {}


def test_saving_the_same_reading_as_before_is_not_an_addition(env):
    (env.dir / GLOSSARY_FILE).write_text(json.dumps({"words": {"Claude": "클로드"}}, ensure_ascii=False), encoding="utf-8")
    assert env.save({"Claude": "클로드"}).status_code == 200
    assert env.view()["added"] == []
    assert env.save({"ElevenLabs": "일레븐랩스"}).status_code == 200  # 원래 없던 낱말은 before 에 없다
    body = env.view()
    assert body["added"] == ["ElevenLabs"] and body["before"] == {}


def test_native_numbers_are_not_listed_as_replaced_words(env):
    """고유어 숫자(12장면 -> 열두 장면)는 음성 글자에는 보이지만 replacements(파란 글)에는 없다."""
    from test_api_scene_edit import NEW, OLD, SCENE

    script = env.scenes()["scenes"][SCENE - 1]["script"]
    assert env.post(SCENE, "edit", script.replace(OLD, "12장면 중 3개를 봐요. " + NEW)).status_code == 202
    env.wait_edit()
    sc = env.view()["scenes"][SCENE - 1]
    assert "열두 장면 중 세 개를" in sc["speech_text"]
    assert all(rp["word"] not in ("12", "3") for rp in sc["replacements"])


def test_word_not_in_script_is_saved_without_rendering(env):
    res = env.save({"ElevenLabs": "일레븐랩스"})
    assert res.status_code == 200 and res.json() == {"job_id": env.job_id, "state": "done", "changed": False, "scenes": []}
    assert env.render.scenes == [] and env.view()["glossary"] == {"ElevenLabs": "일레븐랩스"}


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"entries": {"OSI": "오에스아이"}, "llm": "real"}, 400, "bad_request"),  # entries 외의 필드
        ({"entries": {}}, 400, "bad_request"),
        ({"entries": {"OSI": ""}}, 422, "glossary_invalid"),
        ({"entries": {"OSI": 3}}, 422, "glossary_invalid"),
        ({"entries": {f"W{i}": "더블유" for i in range(51)}}, 413, "glossary_too_large"),
    ],
)
def test_bad_bodies_are_rejected(env, body, status, code):
    for path in ("/pronunciation", "/pronunciation/check"):
        res = env.c.post(f"/api/jobs/{env.job_id}{path}", json=body)
        assert res.status_code == status and res.json()["error"] == code
    assert not (env.dir / GLOSSARY_FILE).exists()


def test_query_and_non_json_are_rejected(env):
    url = f"/api/jobs/{env.job_id}/pronunciation"
    assert env.c.post(url + "?tts=real", json={"entries": {"OSI": "오"}}).status_code == 400
    assert env.c.post(url, content=b'{"entries": {"OSI": "x"}}', headers={"content-type": "text/plain"}).status_code == 400


def test_unknown_job_is_not_found(env):
    assert env.c.get("/api/jobs/" + "0" * 32 + "/pronunciation").status_code == 404


def test_glossary_file_is_valid_json_in_result_folder(env):
    env.save({"ElevenLabs": "일레븐랩스"})
    assert json.loads((env.dir / GLOSSARY_FILE).read_text(encoding="utf-8")) == {"words": {"ElevenLabs": "일레븐랩스"}, "phrases": {}}


def test_only_owner_and_admin_can_open_or_change_readings(tmp_path):
    """로그인이 켜진 서버: 읽는 법 화면은 대본 글자를 보여 주므로 대본 수정과 같이 소유자·관리자만 (남의 작업은 404). 전체 공개한 영상은 보기만 된다."""
    from test_auth import ADMIN, ALICE, BOB, Env as AuthEnv, made_by

    e = AuthEnv(tmp_path)
    job_id = made_by(e)
    url = f"/api/jobs/{job_id}/pronunciation"
    with e.client(BOB) as c:
        assert c.get(url).status_code == 404 and c.get(url).json()["error"] == "job_not_found"
        assert c.post(url + "/check", json={"entries": {"OSI": "오에스아이"}}).status_code == 404
        assert c.post(url, json={"entries": {"OSI": "오에스아이"}}).status_code == 404
    e.set_owner(job_id, "PUBLIC")
    with e.client(BOB) as c:
        assert c.get(url).status_code == 200  # 전체 공개는 읽는 법도 본다 (docs/visibility/README.md)
        assert c.post(url, json={"entries": {"OSI": "오에스아이"}}).status_code == 404  # 바꾸기는 소유자와 관리자만
    with e.client(ADMIN) as c:
        assert c.get(url).status_code == 200
    e.set_owner(job_id, ALICE)
    with e.client(ALICE) as c:
        assert c.get(url).json()["editable"] is True
