"""AI 도우미가 표의 행과 열에 같은 내용을 놓은 표(아무 정보 없는 표)를 만들면 한 번 다시 묻고, 그래도 같으면 거절한다.

가짜 LLM·가짜 렌더러만 쓴다. 실제 호출 없음.
"""

from test_api_scene_assist import SCENE, FakeLLM, ctx, names_free  # noqa: F401
from test_api_scene_assist_edit import apply, table_answer
from test_api_scene_assist_undo import finish

from api import scene_assist


def same_axes(a):
    good = table_answer(a)
    return {**good, "bullets": ["사용 제한과 기업 도입", "상업 이용 조건"], "columns": ["사용 제한", "기업 도입", "상업 이용"],
            "texts": None, "cells": [["check", "check", "none"], ["none", "none", "check"]]}  # fmt: skip


def test_overlap_rule():
    f = scene_assist.table_axes_overlap
    assert f(["사용 제한과 기업 도입", "상업 이용 조건"], ["사용 제한", "기업 도입", "상업 이용"])
    assert f(["A안", "B안"], ["A안", "B안"])
    assert not f(["A안", "B안"], ["가격", "속도"])
    assert not f(["비밀번호 길이", "변경 주기"], ["길이", "규칙"])  # 열 하나만 겹치면 그대로 둔다
    assert not f(["가", "나"], ["가", "나"])  # 한 글자는 보지 않는다


def test_same_axes_table_is_asked_again_with_the_reason(ctx):
    llm = ctx.use(FakeLLM(same_axes(ctx), table_answer(ctx)))
    r = ctx.ask(prompt="표로 만들어 줘")
    assert r.status_code == 200, r.text
    assert r.json()["after"]["fields"]["columns"] == ["기준", "내용"]  # 다시 물은 답
    assert len(llm.calls) == 2 and "행 이름과 열 이름이 같은" in llm.calls[1][1]


def test_same_axes_twice_is_refused(ctx):
    ctx.use(FakeLLM(same_axes(ctx)))
    r = ctx.ask(prompt="표로 만들어 줘")
    assert r.status_code == 422 and r.json()["error"] == "assist_invalid"


def test_prompt_tells_rows_and_columns_apart():
    assert "행(bullets)은 비교할 대상" in scene_assist.SYSTEM and "표로 바꾸지 말고" in scene_assist.SYSTEM


def test_people_can_still_name_rows_and_columns_alike(ctx):
    ctx.use(FakeLLM(table_answer(ctx)))
    pid = ctx.ask(prompt="표로 만들어 줘").json()["proposal_id"]
    r = apply(ctx, pid, {"bullets": ["기준 행", "내용 행"]})  # 사람이 고친 표는 이 규칙으로 막지 않는다
    assert r.status_code == 202, r.text
    finish(ctx)
