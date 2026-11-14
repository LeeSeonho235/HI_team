"""계정(회사) 용어집: GET/POST /api/glossary, 업로드할 때 이 영상 용어집으로 복사, 발음 교정의 "내 모든 영상에도 저장".
TestClient + 가짜 렌더러만 (실제 API·Remotion 없음)."""

import json
from functools import partial

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender, pipeline_run_fn, upload, wait_state
from test_api_scene_edit import GOOD, EditRender, no_real_calls  # noqa: F401  (autouse 픽스처)

from api.glossary_store import SHARED, GlossaryStore, account_key
from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from media.speech import GLOSSARY_FILE
from pipeline.edit_scene import apply_glossary_edit, apply_scene_edit

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")
WORD, SAY = "천천히", "찬찬히"  # 웹 mock 대본에 늘 나오는 낱말 ("천천히 하나씩 짚어 볼게요")


def make(tmp_path, **kw):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", upload_rate_per_min=0, **kw)
    r = EditRender()
    rk = {"render": r, "probe": r.probe, "concat": r.concat}
    manager = JobManager(settings, pipeline_run_fn(FakeRender()), edit_fn=partial(apply_scene_edit, **rk),
                         glossary_fn=partial(apply_glossary_edit, **rk))  # fmt: skip
    return create_app(settings, manager=manager), manager, settings


@pytest.fixture
def client(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        c.settings, c.manager = settings, manager
        yield c
        assert manager.wait_idle()


def speech_and_text(job_dir):
    out = []
    for f in sorted((job_dir / "4_lecture" / "scenes").glob("*/timing.json")):
        t = json.loads(f.read_text(encoding="utf-8"))
        out.append((t["speech_text"], t["clean_text"]))
    return out


def test_store_keys_and_default_folder_stay_out_of_the_repo(tmp_path):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs")
    assert settings.resolved_glossary_dir() == tmp_path / "glossary"  # 테스트는 저장소 storage/ 를 건드리지 않는다
    assert account_key(None) == SHARED and account_key("A@x.com") == account_key("a@x.com ")
    assert "@" not in account_key("a@x.com") and len(account_key("a@x.com")) == 24  # 파일 이름에 이메일을 쓰지 않는다
    store = GlossaryStore(tmp_path / "g", max_entries=2)
    assert store.update(None, {"ElevenLabs": "일레븐랩스", "1:1": "일대일"}) == {"ElevenLabs": "일레븐랩스", "1:1": "일대일"}
    assert store.load(None) == {"words": {"ElevenLabs": "일레븐랩스"}, "phrases": {"1:1": "일대일"}}


def test_get_save_remove_and_limits(client):
    assert client.get("/api/glossary").json() == {"glossary": {}, "max_entries": 500}
    r = client.post("/api/glossary", json={"entries": {"ElevenLabs": "일레븐랩스", "KPI": "케이피아이"}})
    assert r.status_code == 200 and r.json()["glossary"] == {"ElevenLabs": "일레븐랩스", "KPI": "케이피아이"}
    assert client.post("/api/glossary", json={"entries": {"KPI": None}}).json()["glossary"] == {"ElevenLabs": "일레븐랩스"}
    assert client.post("/api/glossary", json={"entries": {"KPI": "{{e1}}"}}).status_code == 422
    assert client.post("/api/glossary", json={"entries": {"KPI": "x"}, "account": True}).status_code == 400  # 계정 저장에는 account 키 없음
    assert client.get("/api/glossary").json()["glossary"] == {"ElevenLabs": "일레븐랩스"}


def test_entry_limit(tmp_path):
    app, manager, _ = make(tmp_path, glossary_max_entries=2)
    with TestClient(app) as c:
        assert c.post("/api/glossary", json={"entries": {"A1": "에이원", "B1": "비원"}}).status_code == 200
        r = c.post("/api/glossary", json={"entries": {"C1": "씨원"}})
        assert r.status_code == 413 and r.json()["error"] == "glossary_too_large"


def test_new_upload_uses_the_account_glossary_from_the_start(client):
    client.post("/api/glossary", json={"entries": {WORD: SAY}})
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    job_dir = client.settings.resolved_jobs_dir() / job_id
    assert json.loads((job_dir / GLOSSARY_FILE).read_text(encoding="utf-8")) == {"words": {}, "phrases": {WORD: SAY}}
    rows = speech_and_text(job_dir)
    assert any(SAY in sp and WORD not in sp and WORD in tx for sp, tx in rows)  # 목소리만 처음부터 바뀐 읽기, 자막 글은 그대로
    assert client.get(f"/api/jobs/{job_id}/pronunciation").json()["glossary"] == {WORD: SAY}


def test_without_account_glossary_the_job_folder_is_as_before(client):
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    assert not (client.settings.resolved_jobs_dir() / job_id / GLOSSARY_FILE).exists()


def test_later_account_changes_do_not_touch_existing_videos(client):
    client.post("/api/glossary", json={"entries": {WORD: SAY}})
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    client.post("/api/glossary", json={"entries": {WORD: "다른읽기"}})
    assert client.get(f"/api/jobs/{job_id}/pronunciation").json()["glossary"] == {WORD: SAY}


@pytest.mark.parametrize("account", [True, False])
def test_pronunciation_save_can_also_save_to_the_account(client, account):
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    r = client.post(f"/api/jobs/{job_id}/pronunciation", json={"entries": {"ElevenLabs": "일레븐랩스"}, "account": account})
    assert r.status_code == 200  # 지금 대본에 없는 낱말: 이 영상에는 저장만
    assert client.get("/api/glossary").json()["glossary"] == ({"ElevenLabs": "일레븐랩스"} if account else {})
    assert client.post(f"/api/jobs/{job_id}/pronunciation", json={"entries": {"A": "에이"}, "account": "yes"}).status_code == 400


def test_doc_flow_video_uses_the_account_glossary(tmp_path):
    from test_api_scene_edit_doc import approved, build_doc

    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        c.post("/api/glossary", json={"entries": {"ElevenLabs": "일레븐랩스"}})
        env = approved(c, manager, settings, render)
        assert json.loads((env.video / GLOSSARY_FILE).read_text(encoding="utf-8"))["words"] == {"ElevenLabs": "일레븐랩스"}


def test_each_user_has_their_own_glossary(tmp_path):
    from test_auth import ALICE, BOB, Env as AuthEnv

    e = AuthEnv(tmp_path)
    with e.client(ALICE) as c:
        assert c.post("/api/glossary", json={"entries": {"ElevenLabs": "일레븐랩스"}}).status_code == 200
    with e.client(BOB) as c:
        assert c.get("/api/glossary").json()["glossary"] == {}
    with e.client(ALICE) as c:
        assert c.get("/api/glossary").json()["glossary"] == {"ElevenLabs": "일레븐랩스"}


def test_glossary_hints(client):
    """[새 용어 추가]의 추천 읽는 법: 발음 교정과 같은 추천 목록. 저장하지 않는다."""
    r = client.get("/api/glossary/hints", params={"word": " CNS "})
    assert r.status_code == 200
    assert r.json() == {"word": "CNS", "hints": ["씨엔에스"]}
    assert client.get("/api/glossary").json()["glossary"] == {}  # 저장하지 않음
    for bad in ["", "   ", "x" * 41, "a{b}"]:
        assert client.get("/api/glossary/hints", params={"word": bad}).json()["error"] == "glossary_invalid"
