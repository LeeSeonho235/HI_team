"""AI 도우미 API (제안 -> 미리보기 -> 적용): TestClient + 가짜 렌더러 + 가짜 LLM 만 쓴다. 실제 API 호출 없음.

흐름 B(문서로 만든 영상) 결과로 확인한다. 키 문자열은 코드에 그대로 쓰지 않고 실행 중에 이어 붙인다 (키 패턴 검사에 걸리지 않게).
"""

import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender
from test_api_doc import MD
from test_api_scene_edit import EditRender, _NoSubprocess
from test_api_scene_edit_doc import approved, build_doc

from api import scene_assist
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from core.config import Settings
from providers.llm.assist_mock import AssistMockLLM, _markers_reinserted
from providers.llm.claude import LLMError

pytestmark = pytest.mark.skipif(not MD.exists(), reason="samples/ missing")

SCENE = 2
FAKE_KEY = "sk-" + "or-" + "TESTONLYFAKE1234567890"
BANNED = ("claude", "anthropic", "openrouter", "gpt", "openai", "sk-or")


@pytest.fixture(autouse=True)
def no_real_calls(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    for target in ("providers.llm.claude._urllib_post", "providers.llm.openrouter._urllib_post", "providers.tts.elevenlabs._urllib_post"):
        monkeypatch.setattr(target, boom)
    monkeypatch.setattr("pipeline.scene.subprocess", _NoSubprocess())


class FakeLLM:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, core):  # llm_factory(settings)
        return self

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        self.calls.append((system, prompt))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return schema.model_validate(a)


class Assist:
    def __init__(self, env):
        self.env, self.c = env, env.c
        env.c.app.state.assist_settings_fn = lambda: Settings(_env_file=None, assist_provider="mock")

    def use(self, llm):
        self.c.app.state.assist_llm_fn = llm if callable(llm) else (lambda core, _l=llm: _l)
        return llm

    def url(self, n, action="assist"):
        return f"/api/jobs/{self.env.job_id}/scenes/{n}/{action}"

    def ask(self, n=SCENE, prompt="단계로 바꿔 주세요"):
        return self.c.post(self.url(n), json={"prompt": prompt})

    def apply(self, pid, n=SCENE):
        return self.c.post(self.url(n, "assist/apply"), json={"proposal_id": pid})


@pytest.fixture
def ctx(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    app.state.usage.root = tmp_path / "real"  # 하루 카운터가 저장소의 tmp/ 를 건드리지 않게
    with TestClient(app) as c:
        env = approved(c, manager, settings, render)
        yield Assist(env)
        assert manager.wait_idle()


def tree(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and not p.is_symlink()}


def names_free(text: str) -> bool:
    low = text.lower()
    return not any(w in low for w in BANNED)


def title_bullets_answer(env, n=SCENE):
    scene = env.scenes()["scenes"][n - 1]
    return {"template": "title_bullets", "title": scene["title"][:20], "bullets": ["첫째 항목", "둘째 항목"], "script": _markers_reinserted(scene["script"], 2)}


# ---------------------------------------------------------------- 미리보기


def test_suggest_returns_preview_and_changes_nothing(ctx):
    before = tree(ctx.env.dir)
    ctx.use(AssistMockLLM())
    r = ctx.ask()
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"proposal_id", "scene", "before", "after", "template_changed", "warnings", "notes", "rerender"}
    assert body["after"]["template"] == "explain_flow" and body["template_changed"] is True
    assert set(body["before"]) == {"template", "title", "bullets", "fields", "script", "chars"}
    assert body["rerender"] == {"scenes": 1, "neighbors": 0, "estimate_sec": 30}  # 설명형끼리 바꾸면 이웃은 그대로
    assert ctx.env.render.scenes == []  # 영상은 만들지 않는다
    after = tree(ctx.env.dir)
    new = set(after) - set(before)
    assert all(k.startswith(scene_assist.PROPOSAL_DIR + "/") for k in new) and len(new) == 1
    assert {k: v for k, v in after.items() if k not in new} == before  # 나머지는 바이트까지 같다
    assert names_free(r.text)


def test_prompt_context_is_one_scene_only(ctx):
    llm = ctx.use(AssistMockLLM())
    other = ctx.env.scenes()["scenes"][0]["title"]
    assert ctx.ask().status_code == 200
    system, user = llm.calls[0]
    assert other not in user and "<scene>" in user and "<request>" in user
    assert "이미지" in system and len(system) + len(user) < 6000


@pytest.mark.parametrize("body", [{"prompt": ""}, {"prompt": "가" * 201}, {"prompt": "x", "llm": "y"}, {"text": "x"}, {"prompt": 3}])
def test_bad_prompt_is_rejected_before_calling_the_llm(ctx, body):
    llm = ctx.use(FakeLLM({}))
    r = ctx.c.post(ctx.url(SCENE), json=body)
    assert r.status_code == 400 and not llm.calls
    assert names_free(r.text)


def test_prompt_exactly_200_chars_is_accepted(ctx):
    ctx.use(AssistMockLLM())
    assert ctx.ask(prompt="가" * 200).status_code == 200


# ---------------------------------------------------------------- 키 없음 / 오류 문구


def test_not_configured_is_polite_and_the_app_still_works(ctx):
    ctx.c.app.state.assist_settings_fn = lambda: Settings(_env_file=None, assist_provider="auto", openrouter_api_key=None)
    ctx.c.app.state.assist_llm_fn = None  # 진짜 factory (키 없음)
    r = ctx.ask()
    assert r.status_code == 503 and r.json()["error"] == "assist_not_configured"
    assert r.json()["message"] == ERROR_MESSAGES["assist_not_configured"] and names_free(r.text)
    assert ctx.c.get(f"/api/jobs/{ctx.env.job_id}/scenes").status_code == 200  # 앱의 나머지는 정상


def test_llm_failure_gives_generic_message_and_hides_provider_and_key(ctx, caplog):
    boom = LLMError(f"도우미 응답 오류 401 openrouter anthropic {FAKE_KEY}", status=401)
    ctx.use(FakeLLM(boom))
    r = ctx.ask()
    assert r.status_code == 502 and r.json() == {"error": "assist_unavailable", "message": ERROR_MESSAGES["assist_unavailable"]}
    assert names_free(r.text) and FAKE_KEY not in r.text


def test_assist_error_messages_never_name_a_provider_or_model():
    codes = [c for c in ERROR_MESSAGES if c.startswith("assist_") or c.startswith("proposal_")]
    assert len(codes) >= 8
    for c in codes:
        assert names_free(ERROR_MESSAGES[c]) and c in STATUS_CODES


def test_invalid_answer_after_one_retry_is_rejected(ctx):
    bad = {"template": "explain_flow", "title": "제목", "bullets": ["하나", "둘"], "script": "마커가 없는 대본이에요."}
    llm = ctx.use(FakeLLM(bad))
    r = ctx.ask()
    assert r.status_code == 422 and r.json()["error"] == "assist_invalid" and names_free(r.text)
    assert len(llm.calls) == 2  # 처음 + 어긴 규칙을 알려 준 한 번
    assert "어겼습니다" in llm.calls[1][1]
    assert not (ctx.env.dir / scene_assist.PROPOSAL_DIR).exists()


def test_retry_fixes_a_first_bad_answer(ctx):
    scene = ctx.env.scenes()["scenes"][SCENE - 1]
    bad = {"template": "explain_flow", "title": "제목", "bullets": ["하나", "둘"], "script": "마커 없음."}
    good = {"template": "explain_flow", "title": scene["title"][:20], "bullets": ["하나", "둘"], "script": _markers_reinserted(scene["script"], 2)}
    llm = ctx.use(FakeLLM(bad, good))
    r = ctx.ask()
    assert r.status_code == 200 and len(llm.calls) == 2


def test_unknown_template_and_image_templates_are_refused(ctx):
    scene = ctx.env.scenes()["scenes"][SCENE - 1]
    for t in ("image_focus", "slide_image", "evil_template"):
        ctx.use(FakeLLM({"template": t, "title": "제목", "bullets": [], "script": scene["script"]}))
        assert ctx.ask().status_code == 422


def test_unsafe_text_and_unknown_keys_are_not_used(ctx):
    scene = ctx.env.scenes()["scenes"][SCENE - 1]
    script = _markers_reinserted(scene["script"], 2)
    ctx.use(FakeLLM({"template": "explain_flow", "title": "링크 http://x.example", "bullets": ["하나", "둘"], "script": script}))
    assert ctx.ask().status_code == 422
    ok = {"template": "explain_flow", "title": scene["title"][:20], "bullets": ["하나", "둘"], "script": script, "image": "x.png", "code": "rm -rf"}
    ctx.use(FakeLLM(ok))
    r = ctx.ask()
    assert r.status_code == 200 and "image" not in json.dumps(r.json()["after"]) and "rm -rf" not in r.text


# ---------------------------------------------------------------- 적용


def test_apply_writes_both_jsons_and_rebuilds_only_that_scene(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    body = ctx.ask().json()
    scenes_path, input_path = env.video / "2_script" / "scenes.json", env.video / "1_scenes" / "scenes_input.json"
    before_other = [s for i, s in enumerate(env.read(scenes_path)["scenes"], 1) if i != SCENE]
    r = ctx.apply(body["proposal_id"])
    assert r.status_code == 202 and r.json() == {"job_id": env.job_id, "state": "running"}
    done = env.wait_edit()
    assert done["edit"] == {"state": "done", "scene": SCENE, "error": None}
    assert env.manager.wait_idle()
    new, new_in = env.read(scenes_path)["scenes"], env.read(input_path)["scenes"]
    assert new[SCENE - 1]["template"] == new_in[SCENE - 1]["template"] == "explain_flow"  # 두 파일이 함께 바뀐다
    assert [s for i, s in enumerate(new, 1) if i != SCENE] == before_other
    assert new[SCENE - 1]["script"] == body["after"]["script"]
    assert sorted(set(env.render.scenes)) == [SCENE]
    view = env.scenes()["scenes"][SCENE - 1]
    assert view["template"] == "explain_flow" and view["edited"] is True
    history = env.read(env.video / "edits" / "history.json")["edits"][-1]
    assert history["kind"] == "scene" and history["state"] == "done" and history["template"] == {"before": body["before"]["template"], "after": "explain_flow"}
    assert not (env.video / "edits" / scene_assist.PENDING_INPUT).exists()
    assert not (env.dir / scene_assist.PROPOSAL_DIR / f"{body['proposal_id']}.json").exists()  # 쓴 제안은 지운다
    assert ctx.c.get(env.scenes()["lectures"][0]["video_url"]).status_code == 200


def test_template_change_to_basic_rerenders_explainer_neighbors_and_says_so(tmp_path):
    render = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, render))
        env = a.env
        scenes = env.scenes()["scenes"]
        assert 1 < SCENE < len(scenes) and all(s["template"].startswith("explain_") for s in scenes[SCENE - 2 : SCENE + 1])
        a.use(FakeLLM(title_bullets_answer(env)))
        body = a.ask().json()
        assert body["rerender"] == {"scenes": 3, "neighbors": 2, "estimate_sec": 90}  # 앞·뒤 설명형 장면의 전환 효과가 바뀐다
        assert a.apply(body["proposal_id"]).status_code == 202
        env.wait_edit()
        assert manager.wait_idle()
        assert sorted(set(render.scenes)) == [SCENE - 1, SCENE, SCENE + 1]
        assert env.scenes()["scenes"][SCENE - 1]["template"] == "title_bullets"


def test_failed_rebuild_restores_both_jsons_byte_for_byte(tmp_path):
    ok = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=ok)
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, ok))
        env = a.env
        a.use(AssistMockLLM())
        body = a.ask().json()
        paths = [env.video / "2_script" / "scenes.json", env.video / "1_scenes" / "scenes_input.json"]
        before = [p.read_bytes() for p in paths]
        bad = EditRender(fail=True)
        manager.edit_fn.keywords["render"] = bad  # 다시 만들 때 렌더가 실패한다
        assert a.apply(body["proposal_id"]).status_code == 202
        done = env.wait_edit(states=("failed",))
        assert done["edit"]["state"] == "failed" and done["state"] == "done"
        assert [p.read_bytes() for p in paths] == before
        assert not (env.video / "edits" / scene_assist.PENDING_INPUT).exists()
        assert c.get(f"/api/jobs/{env.job_id}/scenes").json()["scenes"][SCENE - 1]["edited"] is False


def test_apply_only_takes_a_proposal_id_and_checks_it(ctx):
    ctx.use(AssistMockLLM())
    assert ctx.c.post(ctx.url(SCENE, "assist/apply"), json={"proposal_id": "0" * 32, "script": "x"}).status_code == 400
    assert ctx.apply("not-hex").status_code == 404
    r = ctx.apply("0" * 32)
    assert r.status_code == 404 and r.json()["error"] == "proposal_not_found" and names_free(r.text)
    pid = ctx.ask().json()["proposal_id"]
    assert ctx.apply(pid, n=SCENE + 1).status_code == 404  # 다른 장면에는 쓸 수 없다


def test_apply_after_scene_changed_is_stale(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    pid = ctx.ask().json()["proposal_id"]
    other = env.new_script(SCENE + 1)
    assert env.post(SCENE + 1, "edit", other).status_code == 202  # 기존 수정 기능은 그대로 동작한다
    env.wait_edit()
    assert env.manager.wait_idle()
    r = ctx.apply(pid)
    assert r.status_code == 409 and r.json()["error"] == "proposal_stale" and names_free(r.text)


def test_proposal_is_removed_when_old_and_capped(ctx, monkeypatch):
    ctx.use(AssistMockLLM())
    for _ in range(scene_assist.MAX_PROPOSALS + 3):
        assert ctx.ask().status_code == 200
    files = list((ctx.env.dir / scene_assist.PROPOSAL_DIR).glob("*.json"))
    assert len(files) <= scene_assist.MAX_PROPOSALS


# ---------------------------------------------------------------- 하루 한도 (기본은 꺼짐)


def test_limits_are_off_by_default_and_write_no_counter_file(ctx):
    assert ctx.env.manager.settings.assist_daily_calls == 0 and ctx.env.manager.settings.assist_user_daily_calls == 0
    ctx.use(AssistMockLLM())
    for _ in range(3):
        assert ctx.ask().status_code == 200
    assert not list(ctx.c.app.state.usage.root.glob("assist-usage-*.json"))


def test_daily_limit_when_turned_on(tmp_path):
    render = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=render)
    app.state.usage.root = tmp_path / "real"
    manager.settings.assist_daily_calls = 2
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, render))
        a.use(AssistMockLLM())
        assert a.ask().status_code == 200 and a.ask().status_code == 200
        r = a.ask()
        assert r.status_code == 429 and r.json()["error"] == "assist_limit_exceeded" and names_free(r.text)
        a.use(FakeLLM(LLMError("x")))  # 실패한 호출은 횟수를 돌려준다
        manager.settings.assist_daily_calls = 3
        assert a.ask().status_code == 502 and a.ask().status_code == 502


# ---------------------------------------------------------------- 검증 함수 (build)


def scene_pair():
    cur = {"section": "s", "title": "제목", "bullets": ["하나", "둘"], "template": "explain_lines", "script": "{{e1}}첫 문장이에요. {{e2}}둘째 문장이에요.",
           "voice_id": "mock", "theme": "navy"}
    return cur, {"section": "s", "title": "제목", "bullets": ["하나", "둘"], "template": "explain_lines", "theme": "navy", "role": "body", "target_chars": 22}


def out(**kw):
    base = {"template": "explain_flow", "title": "제목", "bullets": ["하나", "둘"], "script": "{{e1}}첫 문장이에요. {{e2}}둘째 문장이에요."}
    return scene_assist.AssistOut.model_validate({**base, **kw})


def test_build_accepts_a_valid_answer_and_drops_foreign_fields():
    cur, cur_in = scene_pair()
    b = scene_assist.build(out(hub="중심", badge="라벨"), cur, cur_in)
    assert b.ok and b.scene["template"] == b.scene_in["template"] == "explain_flow"
    assert "hub" not in b.scene and "badge" not in b.scene and {"code": "field_dropped", "field": "hub"} in b.warnings
    assert b.scene["theme"] == "navy" and b.scene["voice_id"] == "mock"


@pytest.mark.parametrize("kw, kind", [
    ({"template": "explain_table"}, "screen"),  # columns 없음
    ({"bullets": ["하나"]}, "shape"),  # explain_flow 는 2~4개
    ({"bullets": ["하나", "둘", "셋", "넷", "다섯"]}, "shape"),
    ({"template": "title_bullets", "bullets": ["열다섯글자를넘기는아주긴항목입니다", "둘"]}, "item_chars"),
    ({"script": "마커 없는 대본."}, "marker_set"),
    ({"template": "image_focus", "script": "{{e2}}둘째. {{e1}}첫째."}, "template"),  # 그림 템플릿은 도우미가 고를 수 없다 (순서 거절 전에)
    ({"title": ""}, "title"),
    ({"bullets": ["하나", " "]}, "bullets"),
    ({"template": "slide_image", "bullets": []}, "template"),
])
def test_build_rejects_rule_breaking_answers(kw, kind):
    cur, cur_in = scene_pair()
    b = scene_assist.build(out(**kw), cur, cur_in)
    assert not b.ok and kind in b.hard and b.issues


def test_build_follows_the_marker_order_rule_of_check_script():
    """도우미가 순서를 바꾼 제안: 저장 검사(check_script)와 같은 규칙.
    title_bullets·cards 는 통과 (경고 없음), explain_* 는 통과하고 경고 (다시 묻지 않는다), 번호가 틀리면 거절."""
    cur, cur_in = scene_pair()
    swapped = "{{e2}}둘째 문장이에요. {{e1}}첫 문장이에요."
    for template in ("title_bullets", "cards"):
        b = scene_assist.build(out(template=template, script=swapped), cur, cur_in)
        assert b.ok and b.hard == [] and "marker_order" not in [w.get("kind") for w in b.warnings], template
        assert b.scene["script"] == swapped  # 마커 번호·자리 그대로
    b = scene_assist.build(out(script=swapped), cur, cur_in)  # explain_flow
    assert b.ok and b.hard == [] and {"kind": "marker_order"} in b.warnings
    assert not any("순서" in i for i in b.issues)  # 순서 경고로는 다시 묻지 않는다 (issues 는 분량 경고뿐)
    assert "marker_set" in scene_assist.build(out(template="title_bullets", script="{{e2}}둘째. {{e3}}첫째."), cur, cur_in).hard


def test_build_applies_display_terms_like_the_original_pipeline():
    cur, cur_in = scene_pair()
    plain = "{{e1}}엘지씨엔에스는 좋아요. {{e2}}둘째 문장이에요."
    b = scene_assist.build(out(script=plain), cur, cur_in, {"엘지씨엔에스": "LG CNS"})
    assert b.ok and "LG CNS는" in b.scene["script"] and "display_terms_applied" in b.notes
    assert "{{e1}}" in b.scene["script"] and "엘지씨엔에스" not in b.scene["script"]
    long_name = "{{e1}}" + "가" * 20 + ". {{e2}}둘째 문장이에요."  # 바꾸면 한 문장이 50자를 넘어 새로 걸린다
    c = scene_assist.build(out(script=long_name), cur, cur_in, {"가" * 20: "다" * 55})
    assert c.ok and "display_terms_skipped" in c.notes and "다" not in c.scene["script"]  # 처음 만들 때와 같이 적용하지 않는다
    assert scene_assist.build(out(), cur, cur_in, {}).notes == []  # 용어집이 없으면 아무것도 안 한다


def test_rerender_info_counts_only_neighbors_whose_transition_changes():
    ex = [{"template": "explain_lines"}] * 4
    assert scene_assist.rerender_info(ex, 2, "explain_flow") == {"scenes": 1, "neighbors": 0, "estimate_sec": 30}
    assert scene_assist.rerender_info(ex, 2, "cards")["neighbors"] == 2
    assert scene_assist.rerender_info(ex, 1, "cards")["neighbors"] == 1  # 끝 장면은 이웃이 하나
    basic = [{"template": "cards"}] * 3
    assert scene_assist.rerender_info(basic, 2, "title_bullets")["neighbors"] == 0
    assert scene_assist.rerender_info(basic, 2, "explain_lines")["neighbors"] == 0  # 이웃이 설명형이 아니면 영향 없음


def test_system_prompt_lists_only_allowed_templates_and_no_names():
    assert "image_focus" not in scene_assist._template_lines() and "slide_image" not in scene_assist._template_lines()
    assert all(t in scene_assist.SYSTEM for t in scene_assist.ALLOWED_TEMPLATES)


def test_assist_does_not_touch_protected_prompts():
    root = Path(__file__).resolve().parents[1]
    assert not any("assist" in p.name for p in (root / "prompts").iterdir())
