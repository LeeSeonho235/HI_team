"""AI 도우미 [부탁하기]의 고친 대본(base_script): 아직 만들지 않은 수정을 바탕으로 제안하고, 적용 뒤 [되돌리기]하면 그 글을 돌려준다.

가짜 LLM(AssistMockLLM: 지금 대본을 그대로 두고 마커만 다시 넣는다)·가짜 렌더러·가짜 http TTS 만 쓴다. 실제 호출 없음.
기존 도우미 테스트의 fixture 를 그대로 가져다 쓰고, 거기 있는 테스트는 건드리지 않는다.
"""

import json
import re

import pytest
from test_api_scene_assist import SCENE, FakeLLM, ctx, names_free  # noqa: F401
from test_api_scene_assist_image import ask_photo
from test_api_scene_assist_undo import finish, paths, snap_file, undo

from api import assist_undo, scene_assist
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from core.config import Settings
from pipeline import edit_scene as es
from providers.llm.assist_mock import AssistMockLLM

KEYS = {"proposal_id", "scene", "before", "after", "template_changed", "warnings", "notes", "rerender"}


def ask(a, base=None, n=SCENE, prompt="단계로 바꿔 주세요"):
    body = {"prompt": prompt} if base is None else {"prompt": prompt, "base_script": base}
    return a.c.post(a.url(n), json=body)


def proposal_file(a, pid):
    return json.loads((a.env.dir / scene_assist.PROPOSAL_DIR / f"{pid}.json").read_text(encoding="utf-8"))


def scene_in_prompt(user: str) -> dict:
    return json.loads(re.search(r"<scene>(.*?)</scene>", user, re.DOTALL).group(1))


def saved_script(a, n=SCENE):
    return a.env.scenes()["scenes"][n - 1]["script"]


# ---------------------------------------------------------------- 미리보기


def test_base_script_is_the_ai_context_and_the_before_column(ctx):
    llm = ctx.use(AssistMockLLM())
    base = ctx.env.new_script()
    r = ask(ctx, base)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == KEYS  # 응답 모양은 그대로
    assert scene_in_prompt(llm.calls[0][1])["script"] == base
    assert body["before"]["script"] == base and body["before"]["chars"] == es._clean_chars(base)
    assert scene_assist._clean_text(body["after"]["script"]) == scene_assist._clean_text(base)  # 가짜 LLM 은 받은 대본을 그대로 쓴다
    assert proposal_file(ctx, body["proposal_id"])["base_script"] == base
    assert ctx.env.render.scenes == [] and saved_script(ctx) != base  # 영상도 저장된 대본도 그대로


def test_without_base_script_nothing_changes(ctx):
    llm = ctx.use(AssistMockLLM())
    saved = saved_script(ctx)
    plain = ask(ctx).json()
    same = ask(ctx, saved).json()  # 저장된 대본과 같은 글은 보내지 않은 것과 같다
    assert set(plain) == KEYS
    assert {k: v for k, v in plain.items() if k != "proposal_id"} == {k: v for k, v in same.items() if k != "proposal_id"}
    assert plain["before"]["script"] == saved
    for pid in (plain["proposal_id"], same["proposal_id"]):
        assert "base_script" not in proposal_file(ctx, pid)
    assert llm.calls[0] == llm.calls[1]


def _bad_bases(saved):
    return [
        "",
        "   ",
        saved + " <b>굵게</b> 말해요.",
        saved + " https://example.com 을 보세요.",
        saved + " {{x}} 이상한 표시예요.",
        re.sub(r"\{\{e\d+\}\}", "", saved),  # 강조 표시를 모두 지웠다 (마커 규칙 위반)
        saved + " 짧게 덧붙인 문장이에요." * 80,  # 목표 글자 수의 두 배를 넘는다
    ]  # 문장 50자 초과는 직접 고치기처럼 경고라 거절하지 않는다 (WARNABLE_KINDS)


@pytest.mark.parametrize("k", range(7))
def test_bad_base_script_is_refused_before_calling_the_llm(ctx, k):
    llm = ctx.use(FakeLLM({}))
    bad = _bad_bases(saved_script(ctx))[k]
    r = ask(ctx, bad)
    assert r.status_code == 422 and r.json()["error"] == "assist_base_invalid", (k, r.text)
    assert not llm.calls and names_free(r.text)
    assert not (ctx.env.dir / scene_assist.PROPOSAL_DIR).exists()


def test_base_script_over_8192_bytes_is_too_large(ctx):
    llm = ctx.use(FakeLLM({}))
    r = ask(ctx, "가" * (es.MAX_SCRIPT_BYTES // 3 + 1))
    assert r.status_code == 413 and r.json()["error"] == "script_too_large" and not llm.calls


@pytest.mark.parametrize("value", [3, None, ["글"], {"a": 1}])
def test_base_script_must_be_a_string(ctx, value):
    llm = ctx.use(FakeLLM({}))
    r = ctx.c.post(ctx.url(SCENE), json={"prompt": "단계로 바꿔 주세요", "base_script": value})
    assert r.status_code == 400 and r.json()["error"] == "bad_request" and not llm.calls


def test_check_base_unit():
    cur = {"template": "explain_lines", "title": "제목", "bullets": ["하나", "둘"], "script": "{{e1}}첫 문장이에요. {{e2}}둘째 문장이에요."}
    cur_in = {"template": "explain_lines", "title": "제목", "bullets": ["하나", "둘"], "role": "body", "target_chars": 22}
    assert scene_assist.check_base(None, cur, cur_in) is None
    assert scene_assist.check_base("  " + cur["script"] + "\n", cur, cur_in) is None  # 앞뒤 공백만 다르면 저장된 대본
    changed = "{{e1}}첫 문장을 고쳤어요. {{e2}}둘째 문장이에요."
    assert scene_assist.check_base(" " + changed + " ", cur, cur_in) == changed
    swapped = "{{e2}}둘째 문장이에요. {{e1}}첫 문장이에요."  # 설명형은 순서를 바꿔도 경고만 (저장 검사와 같다)
    assert scene_assist.check_base(swapped, cur, cur_in) == swapped
    with pytest.raises(scene_assist.ApiError):
        scene_assist.check_base("{{e2}}둘째. 첫째.", cur, cur_in)  # 마커가 빠짐


def test_error_code_has_message_and_status():
    assert STATUS_CODES["assist_base_invalid"] == 422 and names_free(ERROR_MESSAGES["assist_base_invalid"])


# ---------------------------------------------------------------- 적용과 되돌리기


def test_apply_with_base_then_undo_returns_the_draft(ctx):
    env = ctx.env
    sp, ip = paths(env)
    before = [p.read_bytes() for p in (sp, ip)]
    ctx.use(AssistMockLLM())
    base = env.new_script()
    pid = ask(ctx, base).json()["proposal_id"]
    assert ctx.apply(pid).status_code == 202
    finish(ctx)
    applied = env.read(sp)["scenes"][SCENE - 1]
    assert scene_assist._clean_text(applied["script"]) == scene_assist._clean_text(base) and applied["template"] == "explain_flow"
    assert json.loads(snap_file(env).read_text(encoding="utf-8"))["draft"] == base
    r = undo(ctx)
    assert r.status_code == 202 and r.json() == {"job_id": env.job_id, "state": "running", "draft": base}
    finish(ctx)
    assert [p.read_bytes() for p in (sp, ip)] == before  # 서버 대본은 적용 전 그대로 (고친 대본은 화면이 다시 살린다)
    assert not snap_file(env).exists()


def test_apply_without_base_keeps_the_old_snapshot_and_undo_response(ctx):
    ctx.use(AssistMockLLM())
    pid = ask(ctx).json()["proposal_id"]
    assert ctx.apply(pid).status_code == 202
    finish(ctx)
    assert "draft" not in json.loads(snap_file(ctx.env).read_text(encoding="utf-8"))
    r = undo(ctx)
    assert r.status_code == 202 and r.json() == {"job_id": ctx.env.job_id, "state": "running"}
    finish(ctx)


def test_apply_with_base_is_still_stale_after_another_edit(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    pid = ask(ctx, env.new_script()).json()["proposal_id"]
    assert env.post(SCENE + 1, "edit", env.new_script(SCENE + 1)).status_code == 202
    finish(ctx)
    r = ctx.apply(pid)
    assert r.status_code == 409 and r.json()["error"] == "proposal_stale"


def test_tampered_base_script_in_proposal_is_not_found(ctx):
    ctx.use(AssistMockLLM())
    pid = ask(ctx, ctx.env.new_script()).json()["proposal_id"]
    path = ctx.env.dir / scene_assist.PROPOSAL_DIR / f"{pid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, "base_script": 3}), encoding="utf-8")
    r = ctx.apply(pid)
    assert r.status_code == 404 and r.json()["error"] == "proposal_not_found"


@pytest.mark.parametrize("bad", [3, "", "   ", "가" * (es.MAX_SCRIPT_BYTES // 3 + 1)])
def test_bad_draft_in_snapshot_is_dropped_but_undo_still_works(ctx, bad):
    ctx.use(AssistMockLLM())
    pid = ask(ctx, ctx.env.new_script()).json()["proposal_id"]
    assert ctx.apply(pid).status_code == 202
    finish(ctx)
    f = snap_file(ctx.env)
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "draft": bad}), encoding="utf-8")
    assert "draft" not in assist_undo.load(es.ResultDir(ctx.env.video, es.LAYOUT_DOC), SCENE)
    r = undo(ctx)
    assert r.status_code == 202 and "draft" not in r.json()
    finish(ctx)


# ---------------------------------------------------------------- 사진과 함께 (multipart)


def test_photo_request_takes_base_script_and_compares_voice_with_the_saved_script(ctx):
    ctx.use(AssistMockLLM())
    base = ctx.env.new_script()
    r = ask_photo(ctx, extra={"base_script": base})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["before"]["script"] == base
    assert body["voice_kept"] is False  # 목소리는 실제 음성이 있는 저장된 대본과 비교한다 (고친 문장은 새로 만든다)
    assert proposal_file(ctx, body["proposal_id"])["base_script"] == base


def test_photo_request_with_bad_base_script_is_refused(ctx):
    r = ask_photo(ctx, extra={"base_script": "   "})
    assert r.status_code == 422 and r.json()["error"] == "assist_base_invalid"


def test_photo_request_still_refuses_other_fields(ctx):
    r = ask_photo(ctx, extra={"base_script": ctx.env.new_script(), "llm": "y"})
    assert r.status_code == 400  # 필드가 셋이면 받지 않는다


# ---------------------------------------------------------------- 진짜 음성 결과 (가짜 http TTS)


def test_real_voice_counts_new_chars_against_the_saved_audio(tmp_path):
    from test_api_scene_edit_real import Real

    r = Real(tmp_path, "doc").open()
    try:
        r.app.state.assist_settings_fn = lambda: Settings(_env_file=None, assist_provider="mock")
        r.app.state.assist_llm_fn = lambda core: AssistMockLLM()
        url = r.url("assist")
        plain = r.c.post(url, json={"prompt": "단계로 바꿔 주세요"}).json()
        based = r.c.post(url, json={"prompt": "단계로 바꿔 주세요", "base_script": r.new_script()}).json()
        assert plain["tts"]["mode"] == "real" and plain["tts"]["new_chars"] == 0  # 글이 같으면 모두 캐시
        assert based["tts"]["new_chars"] > 0  # 고친 문장은 저장된 음성에 없다
        assert r.http.texts == [] and r.reserved() == 0  # 미리보기는 부르지도, 예약하지도 않는다
    finally:
        r.close()
