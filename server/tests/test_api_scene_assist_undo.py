"""AI 도우미 되돌리기 (POST .../assist/undo), 답이 잘렸을 때 오류 코드, 관련 없는 사진 알림(photo_note). 가짜 LLM·가짜 렌더러만 쓴다. 실제 호출 없음.

기존 도우미 테스트의 fixture 를 그대로 가져다 쓰고, 거기 있는 테스트는 건드리지 않는다.
"""

import json
import shutil

import pytest
from fastapi.testclient import TestClient
from test_api_scene_assist import SCENE, Assist, FakeLLM, ctx, names_free, title_bullets_answer, tree  # noqa: F401
from test_api_scene_assist_image import ask_photo, media_dir, pic
from test_api_scene_edit import EditRender
from test_api_scene_edit_doc import approved, build_doc

from api import assist_undo, scene_assist
from pipeline import edit_scene as es
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from providers.llm.assist_mock import AssistMockLLM
from providers.llm.claude import LLMTruncatedError


def paths(env):
    return env.video / "2_script" / "scenes.json", env.video / "1_scenes" / "scenes_input.json"


def snap_file(env, n=SCENE):
    return env.video / "edits" / assist_undo.UNDO_DIR / f"scene_{n:03d}.json"


def undo(a, n=SCENE, body=None):
    return a.c.post(a.url(n, "assist/undo"), json={} if body is None else body)


def finish(a):
    a.env.wait_edit()
    assert a.env.manager.wait_idle()


def do_apply(a, llm=None, n=SCENE):
    a.use(llm or AssistMockLLM())
    body = a.ask(n=n).json()
    assert a.apply(body["proposal_id"], n=n).status_code == 202
    finish(a)
    return body


def view_undo(a):
    return a.env.scenes().get("assist_undo")


# ---------------------------------------------------------------- 되돌리기 성공


def test_undo_restores_both_jsons_and_rebuilds_only_that_scene(ctx):
    env = ctx.env
    sp, ip = paths(env)
    before = [p.read_bytes() for p in (sp, ip)]
    scene_view = env.scenes()["scenes"][SCENE - 1]
    assert view_undo(ctx) is None  # 도우미를 쓰기 전: 응답 모양은 예전과 같다
    do_apply(ctx)
    assert env.read(sp)["scenes"][SCENE - 1]["template"] == "explain_flow" and snap_file(env).is_file()
    assert view_undo(ctx) == [{"n": SCENE, "changed": False}]
    env.render.scenes.clear()
    r = undo(ctx)
    assert r.status_code == 202 and r.json() == {"job_id": env.job_id, "state": "running"}
    done = env.wait_edit()
    assert done["edit"] == {"state": "done", "scene": SCENE, "error": None}
    assert env.manager.wait_idle()
    assert [p.read_bytes() for p in (sp, ip)] == before  # 두 json 이 바이트까지 처음과 같다
    assert sorted(set(env.render.scenes)) == []  # 보관한 클립·지문을 제자리에 두므로 다시 렌더하지 않는다 (클립 보관 전에는 [SCENE]이었음)
    assert env.scenes()["scenes"][SCENE - 1]["template"] == scene_view["template"]
    assert not snap_file(env).exists() and view_undo(ctx) is None  # 저장본은 1단계: 쓰고 나면 없다
    history = env.read(env.video / "edits" / "history.json")["edits"]
    assert history[-1]["assist_undo"] is True and history[-1]["state"] == "done" and history[-1]["scene"] == SCENE
    assert history[-1]["scenes_sha_after"] == scene_assist._sha(before[0])  # 기록의 지문 사슬이 이어진다
    assert not (env.video / "edits" / scene_assist.PENDING_INPUT).exists()
    assert ctx.c.get(env.scenes()["lectures"][0]["video_url"]).status_code == 200
    assert undo(ctx).status_code == 409  # 한 번 되돌렸으면 더 되돌릴 것이 없다


def test_undo_keeps_other_scenes_edits(ctx):
    env = ctx.env
    sp, _ = paths(env)
    do_apply(ctx)
    other = env.new_script(SCENE + 1)
    assert env.post(SCENE + 1, "edit", other).status_code == 202  # 다른 장면은 직접 고쳐도 이 장면 되돌리기와 상관없다
    finish(ctx)
    assert view_undo(ctx) == [{"n": SCENE, "changed": False}]
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert env.read(sp)["scenes"][SCENE]["script"] == other  # 다른 장면의 고침은 그대로


def test_second_apply_keeps_only_the_latest_one_step(ctx):
    env = ctx.env
    sp, ip = paths(env)
    do_apply(ctx)
    first = [p.read_bytes() for p in (sp, ip)]
    do_apply(ctx, FakeLLM(title_bullets_answer(env)))
    assert env.read(sp)["scenes"][SCENE - 1]["template"] == "title_bullets"
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert [p.read_bytes() for p in (sp, ip)] == first  # 두 번째 적용 직전으로만 (처음으로 가지 않는다)
    assert undo(ctx).status_code == 409


def test_undo_sends_the_original_speech_text_for_that_scene_only(ctx, monkeypatch):
    """목소리: 되돌릴 때 새로 만드는 글은 되돌려진 원래 대본뿐이다 (가짜 TTS 호출 기록)."""
    from providers.tts.mock import MockTTS

    env = ctx.env
    original = env.scenes()["scenes"][SCENE - 1]["script"]
    do_apply(ctx)
    texts = []
    real_synth = MockTTS.synthesize

    def spy(self, text, voice, options=None):
        texts.append(text)
        return real_synth(self, text, voice, options)

    monkeypatch.setattr(MockTTS, "synthesize", spy)
    assert undo(ctx).status_code == 202
    finish(ctx)
    from media.cues import parse_markers

    assert parse_markers(original).clean_text in texts and len(texts) == len(env.scenes()["scenes"])  # 모든 장면을 같은 방식으로 훑되, 바뀐 글은 원래 대본 하나


# ---------------------------------------------------------------- 사진이 있던 장면

def test_undo_photo_apply_removes_photo_from_scene(ctx):
    env = ctx.env
    sp, ip = paths(env)
    before = [p.read_bytes() for p in (sp, ip)]
    ctx.use(AssistMockLLM())
    body = ask_photo(ctx).json()
    assert ctx.apply(body["proposal_id"]).status_code == 202
    finish(ctx)
    assert env.read(sp)["scenes"][SCENE - 1]["image"]
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert [p.read_bytes() for p in (sp, ip)] == before and "image" not in env.read(sp)["scenes"][SCENE - 1]


def test_undo_of_photo_replacement_restores_previous_photo_even_if_file_was_lost(ctx):
    env = ctx.env
    sp, _ = paths(env)
    ctx.use(AssistMockLLM())
    first = ask_photo(ctx, pic(color=(10, 200, 10))).json()
    assert ctx.apply(first["proposal_id"]).status_code == 202
    finish(ctx)
    old_ref = env.read(sp)["scenes"][SCENE - 1]["image"]["path"]
    second = ask_photo(ctx, pic(color=(10, 10, 200))).json()  # 사진 바꾸기
    assert ctx.apply(second["proposal_id"]).status_code == 202
    finish(ctx)
    new_ref = env.read(sp)["scenes"][SCENE - 1]["image"]["path"]
    assert new_ref != old_ref
    (media_dir(env) / old_ref.removeprefix("media/")).unlink()  # 이전 사진 파일이 사라졌어도 저장본 사본으로 되살린다
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert env.read(sp)["scenes"][SCENE - 1]["image"]["path"] == old_ref
    assert (media_dir(env) / old_ref.removeprefix("media/")).is_file()


# ---------------------------------------------------------------- 실패 시 롤백

def test_failed_undo_restores_both_jsons_byte_for_byte_and_keeps_the_snapshot(tmp_path):
    ok = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=ok)
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, ok))
        env = a.env
        do_apply(a)
        after = [p.read_bytes() for p in paths(env)]
        shutil.rmtree(assist_undo.clips_dir(es.ResultDir(env.video, es.LAYOUT_DOC), SCENE))  # 클립 보관 이전의 옛 저장본처럼: 되돌릴 때 다시 렌더한다
        manager.edit_fn.keywords["render"] = EditRender(fail=True)  # 다시 만들 때 렌더가 실패한다
        assert undo(a).status_code == 202
        done = env.wait_edit(states=("failed",))
        assert done["edit"]["state"] == "failed" and done["state"] == "done"
        assert [p.read_bytes() for p in paths(env)] == after  # 둘 다 바이트 그대로
        assert not (env.video / "edits" / scene_assist.PENDING_INPUT).exists()
        assert snap_file(env).is_file()  # 저장본은 남아 다시 시도할 수 있다
        manager.edit_fn.keywords["render"] = ok
        assert undo(a).status_code == 202
        finish(a)
        assert env.read(paths(env)[0])["scenes"][SCENE - 1]["template"] != "explain_flow"


# ---------------------------------------------------------------- 직접 고친 뒤 / 저장본 없음 / 요청 모양

def test_undo_after_manual_edit_is_refused_unless_forced(ctx):
    env = ctx.env
    sp, ip = paths(env)
    original = [p.read_bytes() for p in (sp, ip)]
    do_apply(ctx)
    mine = env.new_script(SCENE)
    assert env.post(SCENE, "edit", mine).status_code == 202  # 도우미 적용 뒤에 직접 고침
    finish(ctx)
    assert view_undo(ctx) == [{"n": SCENE, "changed": True}]
    now = [p.read_bytes() for p in (sp, ip)]
    for body in (None, {}, {"force": False}):
        r = undo(ctx, body=body)
        assert r.status_code == 409 and r.json()["error"] == "assist_undo_changed" and names_free(r.text)
    assert [p.read_bytes() for p in (sp, ip)] == now and snap_file(env).is_file()  # 거절은 아무것도 바꾸지 않는다
    assert undo(ctx, body={"force": True}).status_code == 202
    finish(ctx)
    assert [p.read_bytes() for p in (sp, ip)] == original  # 그 뒤에 고친 내용도 사라지고 도우미 적용 전으로


def test_undo_without_snapshot_is_refused(ctx):
    env = ctx.env
    before = tree(env.dir)
    r = undo(ctx)
    assert r.status_code == 409 and r.json() == {"error": "assist_undo_none", "message": ERROR_MESSAGES["assist_undo_none"]}
    assert undo(ctx, body={"force": True}).status_code == 409  # force 로도 저장본이 없으면 안 된다
    assert tree(env.dir) == before and env.render.scenes == []
    do_apply(ctx)
    assert undo(ctx, n=SCENE + 1).status_code == 409  # 다른 장면의 저장본은 없다


@pytest.mark.parametrize("body", [{"force": "yes"}, {"force": 1}, {"other": True}, {"force": True, "x": 1}, [True]])
def test_undo_body_shape_is_strict(ctx, body):
    do_apply(ctx)
    r = undo(ctx, body=body)
    assert r.status_code == 400 and snap_file(ctx.env).is_file()


def test_undo_out_of_range_and_empty_body(ctx):
    do_apply(ctx)
    assert undo(ctx, n=99).status_code == 404
    assert ctx.c.post(ctx.url(SCENE, "assist/undo"), content=b"", headers={"content-type": "application/json"}).status_code == 202  # 본문이 비어도 된다
    finish(ctx)


def test_corrupt_or_foreign_snapshot_is_treated_as_missing(ctx):
    env = ctx.env
    do_apply(ctx)
    snap_file(env).write_text("{not json", encoding="utf-8")
    assert undo(ctx).status_code == 409 and view_undo(ctx) is None
    snap_file(env).write_text(json.dumps({"version": 1, "scene": SCENE + 1, "before": {"scene": {}, "input": {}}, "after_sha": "x"}), encoding="utf-8")
    assert undo(ctx).status_code == 409


def test_undo_codes_are_registered_and_never_name_a_provider(ctx):
    for c in ("assist_undo_none", "assist_undo_changed", "assist_too_long"):
        assert c in ERROR_MESSAGES and c in STATUS_CODES and names_free(ERROR_MESSAGES[c])


def test_snapshot_does_not_change_the_apply_response_or_history_shape(ctx):
    env = ctx.env
    body = do_apply(ctx)
    entry = env.read(env.video / "edits" / "history.json")["edits"][-1]
    assert "assist_undo" not in entry and set(body) == {"proposal_id", "scene", "before", "after", "template_changed", "warnings", "notes", "rerender"}


# ---------------------------------------------------------------- 사용자 격리

def test_other_users_cannot_undo_or_see_the_snapshot(tmp_path):
    import test_auth as ta

    e = ta.Env(tmp_path)
    job_id = ta.made_by(e, ta.ALICE)
    with e.client(ta.BOB) as c:
        r = c.post(f"/api/jobs/{job_id}/scenes/1/assist/undo", json={"force": True})
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"  # 남의 작업은 있는지도 알려 주지 않는다
    with e.client(ta.ALICE) as c:
        r = c.post(f"/api/jobs/{job_id}/scenes/1/assist/undo", json={})
        assert r.status_code == 409 and r.json()["error"] == "assist_undo_none"  # 내 작업은 접근되고(저장본만 없다)
    with e.client(ta.OUTSIDER) as c:
        assert c.post(f"/api/jobs/{job_id}/scenes/1/assist/undo", json={}).status_code == 403


def test_snapshot_listing_is_per_job_folder(tmp_path):
    """저장본은 그 작업의 edits 폴더 안에만 있다 (다른 작업 폴더·작업 밖에는 아무것도 쓰지 않는다)."""
    ok = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=ok)
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, ok))
        before = {str(p) for p in tmp_path.rglob("*")}
        do_apply(a)
        new = {str(p) for p in tmp_path.rglob("*")} - before
        assert any("assist_undo" in p for p in new)
        assert all(str(a.env.dir) in p or "real" in p for p in new)


# ---------------------------------------------------------------- 답이 잘렸을 때

def test_truncated_answer_gets_its_own_message(ctx):
    ctx.use(FakeLLM(LLMTruncatedError("cut at max_tokens openrouter anthropic")))
    r = ctx.ask()
    assert r.status_code == 502 and r.json() == {"error": "assist_too_long", "message": ERROR_MESSAGES["assist_too_long"]}
    assert ERROR_MESSAGES["assist_too_long"] == "도우미 답이 너무 길어서 완성하지 못했어요. 한 번 더 시도해 주세요."
    assert names_free(r.text) and "max_tokens" not in r.text and not (ctx.env.dir / scene_assist.PROPOSAL_DIR).exists()


def test_truncated_answer_refunds_the_daily_count(ctx):
    ctx.env.manager.settings.assist_daily_calls = 1  # 하루 1번만: 잘린 답이 횟수를 먹으면 두 번째는 assist_limit_exceeded 가 된다
    ctx.use(FakeLLM(LLMTruncatedError("cut")))
    assert ctx.ask().json()["error"] == "assist_too_long"
    assert ctx.ask().json()["error"] == "assist_too_long"
    ctx.use(AssistMockLLM())
    assert ctx.ask().status_code == 200  # 환불돼서 성공한 호출은 아직 가능
    assert ctx.ask().json()["error"] == "assist_limit_exceeded"


def test_other_llm_errors_keep_their_messages(ctx):
    from providers.llm.claude import LLMError, LLMResponseError

    for exc in (LLMError("x", status=500), LLMResponseError("not json")):
        ctx.use(FakeLLM(exc))
        assert ctx.ask().json()["error"] == "assist_unavailable"


# ---------------------------------------------------------------- 관련 없는 사진 알림 (막지 않는다)

class NoteLLM(AssistMockLLM):
    def __init__(self, note):
        super().__init__()
        self.note, self.systems = note, []

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        self.systems.append(system)
        out = super().generate_json(system, prompt, schema, images, timeout)
        return out.model_copy(update={"photo_note": self.note}) if self.note is not None else out


def test_photo_note_is_passed_through_and_does_not_block_apply(ctx):
    llm = ctx.use(NoteLLM("사진이 고양이라서 장면 주제와 달라 보여요"))
    r = ask_photo(ctx)
    assert r.status_code == 200
    body = r.json()
    assert body["photo_note"] == "사진이 고양이라서 장면 주제와 달라 보여요" and body["after"]["template"] == "image_focus"
    assert "photo_note" in llm.systems[0] and "그래도 요청대로" in llm.systems[0]  # 지시문: 알리되 요청대로
    assert ctx.apply(body["proposal_id"]).status_code == 202  # 막지 않는다
    finish(ctx)
    assert ctx.env.read(paths(ctx.env)[0])["scenes"][SCENE - 1]["template"] == "image_focus"
    assert "photo_note" not in json.dumps(ctx.env.read(paths(ctx.env)[0]))  # 장면 파일에는 쓰지 않는다


@pytest.mark.parametrize("note", [None, "", "   ", 5, "http://x.example 보세요", "<b>x</b>", "{{e1}}"])
def test_missing_empty_or_unsafe_photo_note_shows_nothing(ctx, note):
    ctx.use(NoteLLM(note) if not isinstance(note, int) else NoteLLM(None))
    body = ask_photo(ctx).json()
    assert "photo_note" not in body


def test_photo_note_is_clipped_and_text_only_requests_never_have_it(ctx):
    ctx.use(NoteLLM("가" * 500))
    assert len(ask_photo(ctx).json()["photo_note"]) == 120
    ctx.use(NoteLLM("사진이 달라요"))
    assert "photo_note" not in ctx.ask().json()  # 사진 없는 요청은 알림을 쓰지 않는다


def test_photo_note_rule_lives_outside_protected_prompts():
    from pathlib import Path

    import api.assist_photo_note as m

    assert "photo_note" in m.RULE
    root = Path(__file__).resolve().parents[1]
    assert not any("photo_note" in p.read_text(encoding="utf-8", errors="ignore") for p in (root / "prompts").rglob("*") if p.is_file())
