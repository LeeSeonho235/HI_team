"""읽는 법을 저장만 하고(rebuild=false) 나중에 만드는 흐름: 고친 대본이 있어도 사전을 저장할 수 있고, 아직 안 만든 씬(낡은 씬)을 고른 씬만 다시 만든다.
mock 작업과 진짜 음성 작업(가짜 http 를 꽂은 ElevenLabsTTS). 실제 API·Remotion 호출 없음."""

import json

import pytest
from test_api_pronunciation import PEnv, env  # noqa: F401
from test_api_pronunciation_real import READING, RealEnv, real  # noqa: F401
from test_api_scene_edit import GOOD, NEW, OLD, SCENE
from test_api_scene_edit_real import no_real_calls, usage_of  # noqa: F401  (autouse: 키·캐시 폴더를 가짜로)

from media.cues import parse_markers
from media.speech import GLOSSARY_FILE, build_lexicon, check_glossary, to_speech
from pipeline.edit_scene import APPLIED_FILE

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")
WORD = "첫 번째 문장부터"  # 여러 씬에 있고 SCENE(6)에는 없는 한국어 구절
SAY = "새로등록한읽는법"
SAY2 = "또다른읽는법이에요"


def save_only(env, entries, **kw):
    return env.c.post(f"/api/jobs/{env.job_id}/pronunciation", json={"entries": entries, "rebuild": False}, **kw)


def stale(env, **params):
    return env.c.get(f"/api/jobs/{env.job_id}/pronunciation/stale", params=params).json()


def rebuild(env, scenes, **kw):
    return env.c.post(f"/api/jobs/{env.job_id}/pronunciation/rebuild", json={"scenes": scenes}, **kw)


def mock_stale_env(env):
    """WORD 를 저장만 해 둔 mock 작업. 낡은 씬 번호를 돌려준다."""
    changed = env.check({WORD: SAY}).json()["scenes"]
    assert len(changed) >= 2 and SCENE not in changed
    assert save_only(env, {WORD: SAY}).status_code == 200
    return changed


# ------------------------------------------------------------ mock: 저장만, 낡은 씬, 골라서 다시 만들기


def test_without_rebuild_field_the_save_is_unchanged(env):
    changed = env.check({WORD: SAY}).json()["scenes"]
    res = env.save({WORD: SAY})  # rebuild 를 안 보내면 예전과 같다 (202, 바로 다시 만든다)
    assert res.status_code == 202 and res.json() == {"job_id": env.job_id, "state": "running", "changed": True, "scenes": changed}
    env.wait_edit()
    assert stale(env) == {"job_id": env.job_id, "stale": []} and not (env.dir / APPLIED_FILE).exists()


def test_check_without_detail_has_no_reasons(env):
    assert "reasons" not in env.check({WORD: SAY}).json()
    assert env.c.post(f"/api/jobs/{env.job_id}/pronunciation/check", json={"entries": {WORD: SAY}, "detail": True}).json()["reasons"] == {}


def test_save_only_writes_the_glossary_but_renders_nothing(env):
    changed = mock_stale_env(env)
    assert env.render.scenes == [] and env.view()["glossary"] == {WORD: SAY}
    assert stale(env) == {"job_id": env.job_id, "stale": changed}  # mock 은 tts 계산이 없다
    assert (env.dir / APPLIED_FILE).is_file()
    assert env.scenes()["edits"]["history"] == []  # 저장만은 수정 기록·횟수에 들어가지 않는다


def test_rebuild_only_the_chosen_stale_scenes_then_the_rest(env):
    changed = mock_stale_env(env)
    first, rest = changed[:1], changed[1:]
    res = rebuild(env, first)
    assert res.status_code == 202 and res.json()["scenes"] == first
    assert env.wait_edit()["edit"]["state"] == "done"
    assert sorted(set(env.render.scenes)) == first and stale(env)["stale"] == rest
    assert rebuild(env, rest).status_code == 202
    env.wait_edit()
    assert sorted(set(env.render.scenes)) == changed and stale(env)["stale"] == [] and not (env.dir / APPLIED_FILE).exists()
    hist = env.scenes()["edits"]["history"]
    assert [h["scenes"] for h in hist if h.get("kind") == "glossary"] == [first, rest]


def test_rebuild_refuses_scenes_that_are_not_stale_or_bad_bodies(env):
    changed = mock_stale_env(env)
    for body in ({"scenes": [SCENE]}, {"scenes": []}, {"scenes": [1, 1]}, {"scenes": ["3"]}, {"scenes": [True]}, {"x": 1}, {"scenes": changed, "a": 1}):
        res = env.c.post(f"/api/jobs/{env.job_id}/pronunciation/rebuild", json=body)
        assert res.status_code == 400 and res.json()["error"] == "bad_request", body
    assert env.render.scenes == [] and stale(env)["stale"] == changed


def test_editing_another_scene_keeps_stale_scenes_stale(env):
    changed = mock_stale_env(env)
    assert env.post(SCENE, "edit", env.new_script()).status_code == 202  # 낡은 씬이 아닌 씬 고치기
    env.wait_edit()
    assert sorted(set(env.render.scenes)) == [SCENE]  # 낡은 씬은 건드리지 않는다
    assert stale(env)["stale"] == changed


def test_edited_stale_scene_gets_the_new_reading_and_other_stale_scenes_stay(env):
    changed = mock_stale_env(env)
    target, others = changed[0], changed[1:]
    script = env.scenes()["scenes"][target - 1]["script"]
    assert "천천히 하나씩 짚어 볼게요." in script
    assert env.post(target, "edit", script.replace("천천히 하나씩 짚어 볼게요.", "천천히 하나씩 차근차근 짚어 볼게요.")).status_code == 202
    env.wait_edit()
    assert sorted(set(env.render.scenes)) == [target]
    assert SAY in env.view()["scenes"][target - 1]["speech_text"] and stale(env)["stale"] == others


def test_stale_without_marker_file_needs_all_scenes(env):
    changed = mock_stale_env(env)
    (env.dir / APPLIED_FILE).unlink()  # 예전 방식의 작업: 씬을 골라 만들 수 없다
    assert rebuild(env, changed[:1]).status_code == 400
    assert rebuild(env, changed).status_code == 202
    env.wait_edit()
    assert stale(env)["stale"] == []


def test_save_only_again_back_to_the_old_reading_leaves_nothing_stale(env):
    mock_stale_env(env)
    assert save_only(env, {WORD: None}).status_code == 200  # 지우면 만들어진 그대로와 같다
    assert stale(env)["stale"] == [] and not (env.dir / APPLIED_FILE).exists()


def test_saving_with_a_normal_rebuild_after_save_only_finishes_everything(env):
    changed = mock_stale_env(env)
    assert env.save({"OSI": "오에스아이"}).status_code == 202  # rebuild 기본값: 다른 낱말을 바로 반영하면 낡은 씬도 함께 만든다
    env.wait_edit()
    assert set(changed) <= set(env.render.scenes) and stale(env)["stale"] == []


# ------------------------------------------------------------ 낱말이 안 걸리는 이유 (check detail)


def detail(env, entries):
    return env.c.post(f"/api/jobs/{env.job_id}/pronunciation/check", json={"entries": entries, "detail": True}).json()


def test_reasons_not_found_same_reading_not_registered(env):
    assert detail(env, {"없는낱말입니다": "없는읽기"})["reasons"] == {"없는낱말입니다": "not_found"}
    assert detail(env, {"ElevenLabs": "일레븐랩스"})["reasons"] == {"ElevenLabs": "not_found"}  # 대본에 없다
    assert detail(env, {WORD: SAY})["reasons"] == {}
    assert detail(env, {"OSI": None})["reasons"] == {"OSI": "not_registered"}
    assert save_only(env, {WORD: SAY}).status_code == 200
    assert detail(env, {WORD: SAY})["reasons"] == {WORD: "same_reading"}  # 이미 같은 읽는 법으로 등록했다


def test_native_numbers_do_not_count_as_finding_the_word(env):
    """대본에 고유어 숫자(12장면 -> 열두 장면)가 있어도, 대본에 없는 낱말은 not_found 다 (same_reading 이 아니다)."""
    script = env.scenes()["scenes"][SCENE - 1]["script"]
    assert env.post(SCENE, "edit", script.replace(OLD, "12장면 중 3개를 봐요. " + NEW)).status_code == 202
    env.wait_edit()
    assert detail(env, {"ElevenLabs": "일레븐랩스"})["reasons"] == {"ElevenLabs": "not_found"}


def test_a_word_only_in_the_reflected_script_is_found_after_the_edit(env):
    """반복 수정 (a): 낱말은 지금(반영된) 대본의 글자와 비교한다. 반영 전 초안이나 원래 대본이 아니다."""
    word = "쉬었다가"  # NEW 문장에만 있다
    assert detail(env, {word: SAY})["scenes"] == [] and detail(env, {word: SAY})["reasons"] == {word: "not_found"}  # 아직 반영 전 (초안은 서버에 없다)
    assert env.post(SCENE, "edit", env.new_script()).status_code == 202
    env.wait_edit()
    assert detail(env, {word: SAY})["scenes"] == [SCENE]  # 반영된 대본 기준
    assert env.scenes()["scenes"][SCENE - 1]["original_script"].count(word) == 0  # 원래 대본에는 없다
    assert env.save({word: SAY}).status_code == 202
    env.wait_edit()
    assert word in env.view()["scenes"][SCENE - 1]["text"] and SAY in env.view()["scenes"][SCENE - 1]["speech_text"]
    assert env.save({word: SAY2}).status_code == 202  # 사전만 다시 바꿔도 매번 새 읽는 법이 반영된다
    env.wait_edit()
    assert SAY2 in env.view()["scenes"][SCENE - 1]["speech_text"]


# ------------------------------------------------------------ 진짜 음성: 글자·횟수·한도 (가짜 http)


def speech_for(real, scenes, entries, script_of=None):
    lex = build_lexicon(check_glossary({"phrases": {k: v for k, v in entries.items() if v}}))
    cur = json.loads((real.dir / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    return [to_speech(parse_markers((script_of or {}).get(n, cur[n - 1]["script"])), lexicon=lex).text for n in scenes]


def real_stale(real, **params):
    return real.c.get(real.url + "/stale", params=params).json()


def real_save_only(real, entries):
    return real.c.post(real.url, json={"entries": entries, "rebuild": False})


def test_real_save_only_calls_nothing_and_plans_the_stale_scenes(real):
    changed = real.c.post(real.url + "/check", json={"entries": {WORD: SAY}}).json()["scenes"]
    res = real_save_only(real, {WORD: SAY})
    assert res.status_code == 200 and res.json()["changed"] is False
    assert real.http.texts == [] and usage_of(real.settings).used() == 0
    body = real_stale(real)
    chars = [len(t) for t in speech_for(real, changed, {WORD: SAY})]
    assert body["stale"] == changed and body["tts"]["mode"] == "real" and body["tts"]["new_chars"] == sum(chars)
    assert body["tts"]["edits_used"] == 0 and body["tts"]["edits_max"] == real.settings.real_edit_max_count
    assert [n for b in body["tts"]["batches"] for n in b["scenes"]] == changed
    assert all(b["new_chars"] <= real.settings.real_edit_max_chars for b in body["tts"]["batches"])


def test_real_edit_of_one_scene_charges_only_that_scene_and_counts_once(real):
    changed = real.c.post(real.url + "/check", json={"entries": {WORD: SAY}}).json()["scenes"]
    real_save_only(real, {WORD: SAY})
    cur = json.loads((real.dir / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    script = cur[SCENE - 1]["script"].replace(OLD, NEW)
    url = f"/api/jobs/{real.job_id}/scenes/{SCENE}"
    chk = real.c.post(url + "/check", json={"script": script}).json()
    assert chk["tts"]["new_chars"] == len(to_speech(parse_markers(script)).text)  # 낡은 씬의 글자는 이 수정에 들어가지 않는다
    assert real.c.post(url + "/edit", json={"script": script}).status_code == 202
    real.wait_edit()
    assert real.http.texts == [to_speech(parse_markers(script)).text]
    assert usage_of(real.settings).used() == len(real.http.texts[0]) and real_stale(real)["stale"] == changed


def test_real_preview_and_edit_use_the_same_reading(real):
    """반복 수정 (c): 저장된 사전을 초안 글에 적용하므로 [미리 듣기]의 읽는 글이 실제 만들 때 그 문장의 읽는 글과 같다."""
    real_save_only(real, {"쉬었다가": SAY})
    cur = json.loads((real.dir / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    script = cur[SCENE - 1]["script"].replace(OLD, NEW)
    base = f"/api/jobs/{real.job_id}/scenes/{SCENE}"
    assert real.c.post(base + "/speak", json={"text": NEW}).status_code == 200
    spoken = list(real.http.texts)
    assert len(spoken) == 1 and SAY in spoken[0] and "쉬었다가" not in spoken[0]
    assert real.c.post(base + "/edit", json={"script": script}).status_code == 202
    real.wait_edit()
    assert len(real.http.texts) == 2 and spoken[0] in real.http.texts[1]  # 같은 읽는 글 (장면 전체를 한 번에 읽는다)


def test_real_rebuild_runs_in_batches_and_each_batch_counts_as_one_edit(tmp_path):
    env = RealEnv(tmp_path, real_edit_max_chars=400)
    try:
        changed = env.c.post(env.url + "/check", json={"entries": {WORD: SAY}}).json()["scenes"]
        real_save_only(env, {WORD: SAY})
        body = real_stale(env)
        batches = body["tts"]["batches"]
        assert len(batches) >= 2 and [n for b in batches for n in b["scenes"]] == changed and body["tts"]["exceeded"] == []
        for b in batches:
            assert env.c.post(env.url + "/rebuild", json={"scenes": b["scenes"]}).status_code == 202
            env.wait_edit()
            assert env.http.texts[-len(b["scenes"]):] == speech_for(env, b["scenes"], {WORD: SAY})
        assert real_stale(env)["stale"] == [] and not (env.dir / APPLIED_FILE).exists()
        assert usage_of(env.settings).used() == sum(b["new_chars"] for b in batches)
        edits = json.loads((env.dir / "edits" / "history.json").read_text(encoding="utf-8"))["edits"]
        assert sum(1 for e in edits if e.get("tts_mode") == "real") == len(batches)  # 저장만은 세지 않고 다시 만들기만 센다
    finally:
        env.close()


def test_real_count_limit_is_checked_before_anything_starts(tmp_path):
    env = RealEnv(tmp_path, real_edit_max_chars=400, real_edit_max_count=1)
    try:
        real_save_only(env, {WORD: SAY})
        body = real_stale(env)
        assert len(body["tts"]["batches"]) >= 2 and "edit_count_exceeded" in body["tts"]["exceeded"]
        assert "edit_count_exceeded" in real_stale(env, extra_edits=1)["tts"]["exceeded"]  # 같이 고칠 씬의 횟수까지 합쳐서 본다
        first = body["tts"]["batches"][0]["scenes"]
        assert env.c.post(env.url + "/rebuild", json={"scenes": first}).status_code == 202  # 첫 묶음은 한도 안
        env.wait_edit()
        res = env.c.post(env.url + "/rebuild", json={"scenes": body["tts"]["batches"][1]["scenes"]})
        assert res.status_code == 400 and res.json()["error"] == "edit_count_exceeded"
    finally:
        env.close()


def test_real_daily_limit_and_scene_over_the_limit_are_reported_without_calling(tmp_path):
    env = RealEnv(tmp_path, real_daily_chars=50)
    try:
        real_save_only(env, {WORD: SAY})
        assert "daily_chars_exceeded" in real_stale(env)["tts"]["exceeded"]
        res = env.c.post(env.url + "/rebuild", json={"scenes": real_stale(env)["stale"]})
        assert res.status_code >= 400 and env.http.texts == [] and usage_of(env.settings).used() == 0
    finally:
        env.close()
    env = RealEnv(tmp_path / "b", real_edit_max_chars=1)
    try:
        real_save_only(env, {WORD: SAY})
        assert "edit_chars_exceeded" in real_stale(env)["tts"]["exceeded"] and env.http.texts == []
    finally:
        env.close()


def test_real_changing_the_reading_back_hits_the_voice_cache(real):
    """반복 수정 (b): 음성 캐시는 읽는 글 기준이라 읽는 법을 바꾸면 새로 만들고, 전에 쓴 읽는 법으로 돌아가면 캐시라 0자다."""
    first = real.c.post(real.url, json={"entries": {WORD: SAY}})
    assert first.status_code == 202
    real.wait_edit()
    spent = usage_of(real.settings).used()
    assert spent > 0
    assert real.c.post(real.url, json={"entries": {WORD: SAY2}}).status_code == 202
    real.wait_edit()
    spent2 = usage_of(real.settings).used()
    assert spent2 > spent  # 새 읽는 법은 새 글자
    chk = real.c.post(real.url + "/check", json={"entries": {WORD: SAY}}).json()
    assert chk["tts"]["new_chars"] == 0  # SAY 는 이미 만든 적이 있다
    assert real.c.post(real.url, json={"entries": {WORD: SAY}}).status_code == 202
    real.wait_edit()
    assert usage_of(real.settings).used() == spent2


def test_real_stale_has_no_secrets(real):
    real_save_only(real, {WORD: SAY})
    assert "el-" not in json.dumps(real_stale(real)) and GLOSSARY_FILE not in json.dumps(real_stale(real))


# ------------------------------------------------------------ timing.json 이 없는 예전 결과


def drop_timing(env):
    for f in env.dir.glob("4_lecture/scenes/*/timing.json"):
        f.unlink()


def test_old_mock_result_without_timing_shows_no_stale_and_still_works(env):
    drop_timing(env)
    assert save_only(env, {WORD: SAY}).status_code == 200
    assert stale(env) == {"job_id": env.job_id, "stale": []}  # 알 수 없으면 안내를 생략한다
    assert env.view()["glossary"] == {WORD: SAY} and env.render.scenes == []


def test_old_real_result_without_timing_uses_the_voice_cache_to_find_stale(real):
    drop_timing(real)
    changed = real.c.post(real.url + "/check", json={"entries": {WORD: SAY}}).json()["scenes"]
    assert real_save_only(real, {WORD: SAY}).status_code == 200
    body = real_stale(real)
    assert body["stale"] == changed and real.http.texts == []  # 음성 캐시에 없는 씬이 낡은 씬
    assert real.c.post(real.url + "/rebuild", json={"scenes": changed}).status_code == 202  # 표시 파일이 없으니 낡은 씬 전부만 고를 수 있다
    real.wait_edit()
    assert real_stale(real)["stale"] == []
