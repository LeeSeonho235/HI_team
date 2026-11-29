"""AI 도우미 [적용] 때 미리보기에서 사람이 고친 대본·제목·화면 글·표 칸(edit)을 함께 보낸다: 제안을 만들 때와 같은 검사(build)를 통과해야 쓴다.

가짜 LLM·가짜 렌더러만 쓴다. 실제 호출 없음. 기존 도우미 테스트의 fixture 를 그대로 가져다 쓴다.
"""

import json
import re

import pytest
from test_api_scene_assist import SCENE, FakeLLM, ctx, names_free  # noqa: F401
from test_api_scene_assist_undo import finish, paths

from api import scene_assist
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from providers.llm.assist_mock import AssistMockLLM, _markers_reinserted


def apply(a, pid, edit=None, n=SCENE):
    body = {"proposal_id": pid} if edit is None else {"proposal_id": pid, "edit": edit}
    return a.c.post(a.url(n, "assist/apply"), json=body)


def saved(a, n=SCENE):
    return a.env.scenes()["scenes"][n - 1]


def table_answer(a):
    scene = saved(a)
    return {"template": "explain_table", "title": scene["title"][:20], "bullets": ["첫 행", "둘째 행"], "columns": ["기준", "내용"],
            "texts": [["가", "나"], ["다", "라"]], "script": _markers_reinserted(scene["script"], 2)}  # fmt: skip


def test_error_code_has_a_message():
    assert STATUS_CODES["assist_edit_invalid"] == 422 and "assist_edit_invalid" in ERROR_MESSAGES


def test_edited_script_is_what_gets_built(ctx):
    ctx.use(AssistMockLLM())
    body = ctx.ask(prompt="문장으로 바꿔 주세요").json()
    after = body["after"]["script"]
    edited = re.sub(r"([.!?])(\s|$)", r" 고쳐 쓴 말이에요\1\2", after, count=1)
    assert edited != after
    r = apply(ctx, body["proposal_id"], {"script": edited})
    assert r.status_code == 202, r.text
    finish(ctx)
    assert saved(ctx)["script"] == edited


def test_bad_script_edit_is_refused_and_nothing_changes(ctx):
    ctx.use(AssistMockLLM())
    body = ctx.ask(prompt="문장으로 바꿔 주세요").json()
    before = saved(ctx)
    no_marks = re.sub(r"\{\{e\d+\}\}", "", body["after"]["script"])  # 강조 표시를 모두 지웠다
    for bad in (no_marks, body["after"]["script"] + " https://example.com 을 보세요."):
        r = apply(ctx, body["proposal_id"], {"script": bad})
        assert r.status_code == 422 and r.json()["error"] == "assist_edit_invalid"
    assert saved(ctx) == before and ctx.env.render.scenes == []
    assert apply(ctx, body["proposal_id"]).status_code == 202  # 제안은 그대로 남아 고치지 않고 적용할 수 있다
    finish(ctx)


def test_table_cells_row_and_column_names_can_be_edited(ctx):
    ctx.use(FakeLLM(table_answer(ctx)))
    body = ctx.ask(prompt="표로 바꿔 주세요").json()
    assert body["after"]["template"] == "explain_table"
    edit = {"bullets": ["바꾼 행", "둘째 행"], "columns": ["기준", "바꾼 열"], "texts": [["가", "바꾼 칸"], ["다", "라"]]}
    r = apply(ctx, body["proposal_id"], edit)
    assert r.status_code == 202, r.text
    finish(ctx)
    scene = json.loads(paths(ctx.env)[0].read_text(encoding="utf-8"))["scenes"][SCENE - 1]  # 영상에 쓰인 장면 파일
    assert scene["bullets"] == edit["bullets"] and scene["columns"] == edit["columns"] and scene["texts"] == edit["texts"]


@pytest.mark.parametrize("edit", [
    {"bullets": ["한 행만"]},  # 행 개수는 그대로
    {"columns": ["기준", "내용", "더한 열"]},  # 열 개수는 그대로
    {"texts": [["가"], ["다", "라"]]},  # 칸 개수는 그대로
    {"texts": [["가", "아주 긴 글 " * 30], ["다", "라"]]},  # 칸 줄 수 한도
])
def test_table_shape_and_limits_are_kept(ctx, edit):
    ctx.use(FakeLLM(table_answer(ctx)))
    pid = ctx.ask(prompt="표로 바꿔 주세요").json()["proposal_id"]
    r = apply(ctx, pid, edit)
    assert r.status_code == 422 and r.json()["error"] == "assist_edit_invalid"
    assert ctx.env.render.scenes == []


def test_title_and_screen_text_can_be_edited_outside_tables(ctx):
    ctx.use(AssistMockLLM())
    body = ctx.ask(prompt="문장으로 바꿔 주세요").json()
    n = len(body["after"]["bullets"])
    edit = {"title": "고친 제목", "bullets": [f"고친 글 {i + 1}" for i in range(n)]}
    r = apply(ctx, body["proposal_id"], edit)
    assert r.status_code == 202, r.text
    finish(ctx)
    scene = saved(ctx)
    assert scene["title"] == edit["title"] and scene["items"] == edit["bullets"]  # 화면 글은 scenes 보기에서 items


@pytest.mark.parametrize("make", [
    lambda b: {"bullets": ["바꾼 글"] * (len(b) + 1)},  # 화면 글 개수는 그대로
    lambda b: {"title": "아주 긴 제목 " * 20},  # 제목 글자 한도
    lambda b: {"columns": ["기준", "내용"]},  # 표가 아닌 화면에는 열이 없다
])
def test_outside_tables_count_and_limits_are_kept(ctx, make):
    ctx.use(AssistMockLLM())
    body = ctx.ask(prompt="문장으로 바꿔 주세요").json()
    r = apply(ctx, body["proposal_id"], make(body["after"]["bullets"]))
    assert r.status_code == 422 and r.json()["error"] == "assist_edit_invalid"
    assert ctx.env.render.scenes == []


@pytest.mark.parametrize("body", [
    {"proposal_id": "0" * 32, "edit": {}},
    {"proposal_id": "0" * 32, "edit": {"hub": "가운데"}},  # 고칠 수 없는 칸
    {"proposal_id": "0" * 32, "edit": {"title": 3}},
    {"proposal_id": "0" * 32, "edit": {"script": 3}},
    {"proposal_id": "0" * 32, "edit": {"texts": ["가"]}},
    {"proposal_id": "0" * 32, "edit": "대본"},
    {"proposal_id": "0" * 32, "script": "x"},
])
def test_apply_body_shape(ctx, body):
    r = ctx.c.post(ctx.url(SCENE, "assist/apply"), json=body)
    assert r.status_code == 400 and names_free(r.text)


def test_parse_apply_request():
    pid = "a" * 32
    assert scene_assist.parse_apply_request(f'{{"proposal_id": "{pid}"}}'.encode()) == (pid, None)
    assert scene_assist.parse_apply_request(f'{{"proposal_id": "{pid}", "edit": {{"script": "x"}}}}'.encode()) == (pid, {"script": "x"})
