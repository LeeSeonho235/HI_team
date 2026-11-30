"""AI 도우미 [대본도 맞추기]: 미리보기에서 고친 표에 맞게 대본만 다시 써서 돌려준다 (제안·영상은 바꾸지 않는다).

가짜 LLM·가짜 렌더러만 쓴다. 실제 호출 없음. 기존 도우미 테스트의 fixture 를 그대로 가져다 쓴다.
"""

import json

from test_api_scene_assist import SCENE, FakeLLM, ctx, names_free  # noqa: F401
from test_api_scene_assist_edit import apply, saved, table_answer
from test_api_scene_assist_undo import finish, paths

from providers.llm.assist_mock import AssistMockLLM

EDIT = {"bullets": ["바꾼 행", "둘째 행"], "columns": ["기준", "바꾼 열"]}


def sync(a, pid, edit, n=SCENE):
    return a.c.post(a.url(n, "assist/sync-script"), json={"proposal_id": pid, "edit": edit})


def table_proposal(a, *more):
    answer = table_answer(a)
    llm = a.use(FakeLLM(answer, *more)) if more else a.use(FakeLLM(answer))
    body = a.ask(prompt="표로 바꿔 주세요").json()
    assert body["after"]["template"] == "explain_table"
    return llm, body, answer


def test_script_is_rewritten_for_the_edited_table_and_can_be_applied(ctx):
    answer = table_answer(ctx)
    new_script = answer["script"].replace("{{e1}}", "{{e1}}바꾼 행을 보면, ", 1)
    llm, body, _ = table_proposal(ctx, {"script": new_script})
    before = saved(ctx)
    r = sync(ctx, body["proposal_id"], EDIT)
    assert r.status_code == 200, r.text
    script = r.json()["script"]
    assert script == new_script
    system, prompt = llm.calls[-1]
    assert "<before>" in prompt and "바꾼 열" in prompt and "{{e1}}" in prompt  # 고치기 전·뒤 표와 대본이 간다
    assert saved(ctx) == before and ctx.env.render.scenes == []  # 영상·장면 파일은 그대로
    r = apply(ctx, body["proposal_id"], {**EDIT, "script": script})  # 화면은 받은 대본을 [적용] 때 함께 보낸다
    assert r.status_code == 202, r.text
    finish(ctx)
    scene = json.loads(paths(ctx.env)[0].read_text(encoding="utf-8"))["scenes"][SCENE - 1]
    assert scene["script"] == new_script and scene["columns"] == EDIT["columns"]


def test_unchanged_table_does_not_call_the_ai(ctx):
    llm, body, answer = table_proposal(ctx)
    calls = len(llm.calls)
    r = sync(ctx, body["proposal_id"], {"bullets": answer["bullets"]})
    assert r.status_code == 200 and r.json()["script"] == answer["script"]
    assert len(llm.calls) == calls


def test_answer_that_only_reorders_the_marks_is_accepted(ctx):
    """[대본도 맞추기]가 마커 순서만 바꾼 대본(번호·개수 그대로)을 돌려주면 받는다 (표는 설명형이라 저장 때 경고만)."""
    import re

    answer = table_answer(ctx)
    ids = re.findall(r"\{\{(e[0-9]+)\}\}", answer["script"])
    it = iter(reversed(ids))
    reordered = re.sub(r"\{\{e[0-9]+\}\}", lambda _m: "{{" + next(it) + "}}", answer["script"])
    assert reordered != answer["script"]
    llm, body, _ = table_proposal(ctx, {"script": reordered})
    calls = len(llm.calls)
    r = sync(ctx, body["proposal_id"], EDIT)
    assert r.status_code == 200, r.text
    assert re.findall(r"\{\{(e[0-9]+)\}\}", r.json()["script"]) == list(reversed(ids))
    assert len(llm.calls) == calls + 1  # 순서 때문에 다시 묻지 않았다


def test_answer_that_drops_a_mark_is_asked_again_then_refused(ctx):
    answer = table_answer(ctx)
    broken = answer["script"].replace("{{e1}}", "")  # 마커를 지움 (개수·번호가 다름)
    llm, body, _ = table_proposal(ctx, {"script": broken})
    calls = len(llm.calls)
    r = sync(ctx, body["proposal_id"], EDIT)
    assert r.status_code == 422 and r.json()["error"] == "assist_invalid"
    assert len(llm.calls) == calls + 2  # 한 번 더 물었다
    assert "마커" in llm.calls[-1][1]


def test_bad_table_edit_is_refused_before_the_ai(ctx):
    llm, body, _ = table_proposal(ctx)
    calls = len(llm.calls)
    r = sync(ctx, body["proposal_id"], {"bullets": ["한 행만"]})
    assert r.status_code == 422 and r.json()["error"] == "assist_edit_invalid"
    assert len(llm.calls) == calls


def test_only_table_proposals_and_table_edits(ctx):
    ctx.use(AssistMockLLM())
    body = ctx.ask(prompt="문장으로 바꿔 주세요").json()
    if body["after"]["template"] != "explain_table":
        r = sync(ctx, body["proposal_id"], {"bullets": body["after"]["bullets"]})
        assert r.status_code == 422 and r.json()["error"] == "assist_edit_invalid"
    r = sync(ctx, body["proposal_id"], {"script": body["after"]["script"]})  # 표 칸이 없다
    assert r.status_code == 400
    r = ctx.c.post(ctx.url(SCENE, "assist/sync-script"), json={"proposal_id": body["proposal_id"]})  # edit 이 없다
    assert r.status_code == 400


def test_mock_assistant_swaps_the_renamed_rows_into_the_script(ctx):
    answer = table_answer(ctx)
    answer = {**answer, "script": answer["script"].replace("{{e1}}", "{{e1}}첫 행부터 봅니다. ", 1)}
    ctx.use(FakeLLM(answer))
    table_proposal_body = ctx.ask(prompt="표로 바꿔 주세요").json()
    ctx.use(AssistMockLLM())  # 로컬에서 띄울 때 쓰는 가짜 도우미
    r = sync(ctx, table_proposal_body["proposal_id"], {"bullets": ["바꾼 행", "둘째 행"]})
    assert r.status_code == 200, r.text
    assert "바꾼 행부터 봅니다" in r.json()["script"] and "첫 행부터" not in r.json()["script"]
