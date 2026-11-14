"""나만의 용어 사전의 "표시 글자": 치환 함수, 형식 호환, 계정 저장소·API, 작업 한 건(문서·PPT 흐름)의 대본·자막. 실제 호출 없음."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import upload, wait_state
from test_api_glossary import SAY, WORD, make, speech_and_text  # noqa: F401  (client 픽스처는 아래에서 다시 만든다)
from test_api_scene_edit import GOOD, no_real_calls  # noqa: F401  (autouse 픽스처)

from api.glossary_store import GlossaryStore
from media.speech import GLOSSARY_FILE, Lexicon, build_lexicon, check_glossary, glossary_json, job_display, to_speech
from media.cues import parse_markers
from pipeline.display_terms import apply_display, apply_display_terms

# ---------------------------------------------------------------- 치환 함수


def test_empty_display_returns_the_same_object():
    s = "AI 를 {{e1}}씁니다"
    assert apply_display(s, {}) is s
    assert apply_display(s, {"없는낱말": "x"}) == s


def test_longest_word_first_and_overlaps():
    d = {"삼성": "Samsung", "삼성전자": "Samsung Electronics"}
    assert apply_display("삼성전자는 삼성과 다릅니다", d) == "Samsung Electronics는 Samsung과 다릅니다"
    assert apply_display("AI 입니다", {"AI": "에이아이"}) == "에이아이 입니다"


def test_english_word_boundary():
    d = {"AI": "에이아이"}
    assert apply_display("MAIN 과 AIR 와 AI2 는 그대로, AI 는 바뀝니다", d) == "MAIN 과 AIR 와 AI2 는 그대로, 에이아이 는 바뀝니다"
    assert apply_display("(AI)와 AI.", d) == "(에이아이)와 에이아이."


def test_english_case_variants_follow_the_registered_word():
    d = {"ElevenLabs": "일레븐랩스"}
    assert apply_display("ElevenLabs elevenlabs ELEVENLABS Elevenlabs", d) == "일레븐랩스 일레븐랩스 일레븐랩스 일레븐랩스"
    assert apply_display("eLEVENlABS", d) == "eLEVENlABS"


def test_korean_matches_at_word_start_with_particles():
    d = {"엘지씨엔에스": "LG CNS"}
    assert apply_display("엘지씨엔에스는 회사입니다", d) == "LG CNS는 회사입니다"
    assert apply_display("대엘지씨엔에스", d) == "대엘지씨엔에스"  # 어절 첫머리가 아니면 그대로


def test_replaced_text_is_not_replaced_again():
    d = {"A1": "B1", "B1": "C1"}
    assert apply_display("A1 B1", d) == "B1 C1"  # A1 -> B1 이 다시 C1 이 되지 않는다
    d2 = {"삼성": "삼성전자"}
    assert apply_display("삼성 삼성", d2) == "삼성전자 삼성전자"


def test_markers_are_kept_and_never_matched():
    d = {"e1": "X", "1": "하나", "AI": "에이아이"}
    s = "{{e1}}AI 가 {{e2}}1 번 {{e3}}"
    out = apply_display(s, d)
    assert out == "{{e1}}에이아이 가 {{e2}}하나 번 {{e3}}"
    assert [m.id for m in parse_markers(out).markers] == ["e1", "e2", "e3"]


# ---------------------------------------------------------------- 형식 호환

OLD = {"words": {"ElevenLabs": "일레븐랩스"}, "phrases": {"1:1": "일대일"}}


def test_old_glossary_format_is_read_unchanged_and_written_unchanged():
    lex = check_glossary(OLD)
    assert lex == Lexicon(OLD["words"], OLD["phrases"]) and lex.display == {}
    assert glossary_json(lex) == OLD
    assert json.dumps(glossary_json(lex)) == json.dumps(OLD)  # 표시 글자가 없으면 키도 생기지 않는다 (바이트 동일)
    assert build_lexicon(lex).digest() == build_lexicon(check_glossary(OLD)).digest()


def test_display_format_rules():
    assert check_glossary({"display": {"AI": "ChatAI"}}).display == {"AI": "ChatAI"}  # 읽는 법 없이 표시 글자만
    assert check_glossary({"display": {"엘지씨엔에스": "LG CNS"}}).display  # 표시 글자만 있으면 영어 구절도 됨
    for bad in ({"display": []}, {"display": {"AI": ""}}, {"display": {"AI": " x"}}, {"display": {"AI": "x" * 61}},
                {"display": {"AI": "{{e1}}"}}, {"display": {"AI": 3}}, {"display": {"hello world": "x"}},
                {"words": {"AI": "에이"}, "display": {"AI": "LG CNS"}}, {"nope": {}}):  # 읽는 법과 같이 쓰는 표시 글자는 낱말 규칙
        with pytest.raises(Exception):  # noqa: B017, PT011
            check_glossary(bad)
    assert check_glossary({"display": {"AI": "x" * 60}}).display["AI"] == "x" * 60


def test_voice_follows_say_for_the_displayed_text_and_display_only_reads_as_written():
    lex = build_lexicon(check_glossary({"words": {"AI": "에이아이"}, "display": {"AI": "ChatAI", "삼성": "삼성전자"}}))
    assert to_speech(parse_markers("ChatAI 입니다 삼성전자"), lexicon=lex).text == "에이아이 입니다 삼성전자"  # 글자는 ChatAI, 목소리는 읽는 법
    assert to_speech(parse_markers("AI"), lexicon=lex).text == "에이아이"  # 사용자가 직접 쓴 원문도 읽는 법


# ---------------------------------------------------------------- 대본 단계 (마커·길이 검사)


def stage(tmp_path: Path, script: str, template="title_bullets", target=40, n_markers=0):
    (tmp_path / "scenes_input.json").write_text(json.dumps({"scenes": [{"target_chars": target, "bullets": [f"항목{i}" for i in range(1, n_markers + 1)], "template": template}]}), encoding="utf-8")
    (tmp_path / "scenes.json").write_text(json.dumps({"scenes": [{"script": script, "template": template}]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (tmp_path / "result.json").write_text(json.dumps({"scenes": [{"scene_index": 0, "clean_chars": len(script), "sentences": 1}]}, indent=2) + "\n", encoding="utf-8")
    return tmp_path


def test_stage_with_empty_display_touches_nothing(tmp_path):
    d = stage(tmp_path, "AI 입니다.")
    before = {f.name: f.read_bytes() for f in d.iterdir()}
    assert apply_display_terms(d, d / "scenes_input.json", {}) == {}
    assert {f.name: f.read_bytes() for f in d.iterdir()} == before  # 바이트 동일


def test_stage_applies_and_updates_result(tmp_path):
    script = "인공지능 서비스를 소개하는 짧은 대본이에요. 천천히 따라 오세요."
    d = stage(tmp_path, script, target=len(script))
    out = apply_display_terms(d, d / "scenes_input.json", {"천천히": "느긋하게"})
    assert out == {"changed": [0], "skipped": []}
    new = json.loads((d / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]
    assert new == script.replace("천천히", "느긋하게")
    res = json.loads((d / "result.json").read_text(encoding="utf-8"))
    assert res["display_terms"] == {"changed": [0], "skipped": []} and res["scenes"][0]["clean_chars"] == len(new)


def test_stage_skips_a_scene_that_would_break_length_rule(tmp_path):
    script = "인공지능 서비스를 소개하는 짧은 대본이에요."
    d = stage(tmp_path, script, target=len(script))
    long = "아주아주아주아주아주아주아주아주아주아주 긴 표시 글자입니다 입니다 입니다"[:60]
    out = apply_display_terms(d, d / "scenes_input.json", {"인공지능": long})
    assert out == {"changed": [], "skipped": [0]}
    assert json.loads((d / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"] == script  # 그 장면은 그대로


def test_stage_keeps_markers_and_marker_checks(tmp_path):
    script = "{{e1}}인공지능 서비스를 소개해요. {{e2}}천천히 따라 오세요."
    d = stage(tmp_path, script, target=len(script) - 10, n_markers=2)
    out = apply_display_terms(d, d / "scenes_input.json", {"천천히": "느긋하게"})
    new = json.loads((d / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]
    assert out["changed"] == [0] and new == script.replace("천천히", "느긋하게")


# ---------------------------------------------------------------- 계정 저장소·API


def test_store_reads_an_old_file_and_keeps_it_when_nothing_has_display(tmp_path):
    store = GlossaryStore(tmp_path)
    store.root.mkdir(exist_ok=True)
    store.path("a@x.com").write_text(json.dumps(OLD), encoding="utf-8")
    assert store.load("a@x.com") == OLD and store.display("a@x.com") == {}
    store.update("a@x.com", {"KPI": "케이피아이"})  # 옛 모양 요청
    assert "display" not in json.loads(store.path("a@x.com").read_text(encoding="utf-8"))


def test_store_update_forms(tmp_path):
    s = GlossaryStore(tmp_path)
    s.update("a@x.com", {"AI": {"say": "에이아이", "display": "ChatAI"}})
    assert s.load("a@x.com") == {"words": {"AI": "에이아이"}, "phrases": {}, "display": {"AI": "ChatAI"}}
    s.update("a@x.com", {"AI": "에이 아이"})  # 옛 모양: 읽는 법만 바뀌고 표시 글자는 그대로
    assert s.load("a@x.com")["display"] == {"AI": "ChatAI"} and s.flat("a@x.com") == {"AI": "에이 아이"}
    s.update("a@x.com", {"AI": {"say": None, "display": "ChatAI"}})  # 표시 글자만
    assert s.flat("a@x.com") == {} and s.display("a@x.com") == {"AI": "ChatAI"}
    s.update("a@x.com", {"AI": None})  # 지우면 통째로
    assert s.load("a@x.com") == {"words": {}, "phrases": {}}


def test_store_limits_count_each_word_once(tmp_path):
    s = GlossaryStore(tmp_path, max_entries=2)
    s.update(None, {"AI": {"say": "에이아이", "display": "ChatAI"}, "KPI": {"display": "핵심지표"}})
    with pytest.raises(Exception, match="glossary_too_large"):
        s.update(None, {"ML": "엠엘"})


def test_snapshot_writes_display_and_empty_dictionary_writes_nothing(tmp_path):
    s = GlossaryStore(tmp_path / "g")
    job = tmp_path / "job"
    job.mkdir()
    assert not s.snapshot_into("a@x.com", job) and not (job / GLOSSARY_FILE).exists()
    s.update("a@x.com", {"KPI": {"display": "핵심지표"}})  # 표시 글자만 있어도 복사
    assert s.snapshot_into("a@x.com", job) and job_display(job) == {"KPI": "핵심지표"}
    assert not s.snapshot_into("b@x.com", job)  # 다른 사용자는 비어 있다


@pytest.fixture
def client(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        c.settings, c.manager = settings, manager
        yield c
        assert manager.wait_idle()


def test_api_old_shape_and_new_shape(client):
    assert client.get("/api/glossary").json() == {"glossary": {}, "max_entries": 500}  # 표시 글자가 없으면 응답이 예전과 같다
    assert client.post("/api/glossary", json={"entries": {"KPI": "케이피아이"}}).json() == {"glossary": {"KPI": "케이피아이"}, "max_entries": 500}
    r = client.post("/api/glossary", json={"entries": {"AI": {"say": "에이아이", "display": "ChatAI"}, "삼성": {"display": "삼성전자"}}})
    assert r.status_code == 200 and r.json()["glossary"] == {"KPI": "케이피아이", "AI": "에이아이"} and r.json()["display"] == {"AI": "ChatAI", "삼성": "삼성전자"}
    assert client.get("/api/glossary").json()["display"] == {"AI": "ChatAI", "삼성": "삼성전자"}
    assert client.post("/api/glossary", json={"entries": {"AI": "에이"}}).status_code == 200  # 옛 화면의 요청도 그대로


@pytest.mark.parametrize("value", [{"display": "x" * 61}, {"say": "", "display": ""}, {"display": 3}, {"foo": "x"}, {"display": "{{e1}}"}, {}, {"say": "에이", "display": "LG CNS"}])
def test_api_rejects_bad_display(client, value):
    r = client.post("/api/glossary", json={"entries": {"AI": value}})
    assert r.status_code == 422 and r.json()["error"] == "glossary_invalid"


def test_job_pronunciation_endpoint_does_not_take_display(client):
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    r = client.post(f"/api/jobs/{job_id}/pronunciation", json={"entries": {"AI": {"display": "x"}}})
    assert r.status_code == 422


def test_each_user_has_their_own_display(tmp_path):
    from test_auth import ALICE, BOB, Env as AuthEnv

    e = AuthEnv(tmp_path)
    with e.client(ALICE) as c:
        assert c.post("/api/glossary", json={"entries": {"AI": {"display": "ChatAI"}}}).status_code == 200
    with e.client(BOB) as c:
        assert c.get("/api/glossary").json() == {"glossary": {}, "max_entries": 500}
    with e.client(ALICE) as c:
        assert c.get("/api/glossary").json()["display"] == {"AI": "ChatAI"}


# ---------------------------------------------------------------- 사전이 있는 작업 한 건 (대본·자막·목소리)

needs_samples = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


def script_file(job_dir):
    return next(job_dir.glob("*_script/scenes.json"))  # PPT 흐름 3_script, 문서 흐름 2_script


def scripts(job_dir):
    return [s["script"] for s in json.loads(script_file(job_dir).read_text(encoding="utf-8"))["scenes"]]


@needs_samples
def test_deck_flow_mock_job_script_and_subtitles_use_display_text(client):
    client.post("/api/glossary", json={"entries": {WORD: {"say": "찬찬히", "display": "느릿느릿"}}})
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    job_dir = client.settings.resolved_jobs_dir() / job_id
    assert any("느릿느릿" in s for s in scripts(job_dir)) and not any(WORD in s for s in scripts(job_dir))  # 대본 글자
    rows = speech_and_text(job_dir)
    assert any("느릿느릿" in tx and WORD not in tx for _, tx in rows)  # 자막은 대본에서 나온다
    assert not any("느릿느릿" in sp for sp, _ in rows) and any("찬찬히" in sp for sp, _ in rows)  # 목소리는 읽는 법
    assert job_display(job_dir) == {WORD: "느릿느릿"}


@needs_samples
def test_deck_flow_empty_dictionary_matches_before(client):
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    job_dir = client.settings.resolved_jobs_dir() / job_id
    assert not (job_dir / GLOSSARY_FILE).exists()
    assert "display_terms" not in json.loads(next(job_dir.glob("*_script/result.json")).read_text(encoding="utf-8"))
    assert any(WORD in s for s in scripts(job_dir))


@needs_samples
def test_a_scene_edited_by_the_user_is_not_replaced(client):
    client.post("/api/glossary", json={"entries": {WORD: {"display": "느릿느릿"}}})
    job_id = upload(client).json()["job_id"]
    wait_state(client, job_id, ("done",))
    job_dir = client.settings.resolved_jobs_dir() / job_id
    scene = client.get(f"/api/jobs/{job_id}/scenes").json()["scenes"][1]
    mine = scene["script"].replace("느릿느릿", f"{WORD} 제가 쓴 글자 {WORD}", 1)  # 사용자가 원문 낱말을 직접 써 넣었다
    assert mine != scene["script"]
    assert client.post(f"/api/jobs/{job_id}/scenes/2/edit", json={"script": mine}).status_code == 202
    assert client.manager.wait_idle()
    assert scripts(job_dir)[1].count(WORD) >= 2 and "제가 쓴 글자" in scripts(job_dir)[1]  # 사용자가 쓴 그대로 (치환하지 않는다)


@needs_samples
def test_doc_flow_mock_job_uses_display_text(tmp_path):
    from test_api_scene_edit_doc import approved, build_doc

    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        c.post("/api/glossary", json={"entries": {WORD: {"display": "느릿느릿"}}})
        env = approved(c, manager, settings, render)
        text = " ".join(scripts(env.video))
        assert "느릿느릿" in text and WORD not in text
        assert job_display(env.video) == {WORD: "느릿느릿"}
