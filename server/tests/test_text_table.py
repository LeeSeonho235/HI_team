"""글 칸 표 (explain_table + texts): 칸에 O/X 대신 짧은 글이 든 표. 계약 검사, 대본 프롬프트, PPT 받기, AI 도우미. 외부 호출 없음."""

from pptx import Presentation

from api import scene_assist
from media.explainer import check_explainer
from pipeline import edit_scene as es
from pipeline import script_gen as sg
from pipeline.scenes_to_pptx import build_pptx

ROWS = ["GET", "POST", "PUT", "DELETE"]
COLS = ["하는 일", "예시"]
TEXTS = [["가져오기", "글 목록 보기"], ["새로 만들기", "글 쓰기"], ["바꾸기", "글 고치기"], ["지우기", ""]]
SCRIPT = ("요청 방법을 하나씩 볼게요. {{e1}}GET은 가져오기예요. {{e2}}POST는 새로 만들기예요. "
          "{{e3}}PUT은 바꾸기예요. {{e4}}DELETE는 지우기예요.")  # fmt: skip


def scene(**kw) -> dict:
    return {"section": "API", "title": "요청 방법 비교", "template": "explain_table", "bullets": list(ROWS), "columns": list(COLS),
            "texts": [list(r) for r in TEXTS], "theme": "navy", "script": SCRIPT, **kw}  # fmt: skip


def screen(sc: dict) -> dict:
    return {k: sc[k] for k in ("title", "bullets", "columns", "texts", "cells") if k in sc}


def test_check_accepts_texts_and_keeps_old_cells_tables_the_same():
    res = check_explainer("explain_table", screen(scene()))
    assert res.error is None and res.fields == {"columns": COLS, "texts": TEXTS}
    ox = check_explainer("explain_table", {"title": "t", "bullets": ["a", "b"], "columns": ["x", "y"], "cells": [["check", "x"], ["x", "none"]]})
    assert ox.error is None and ox.fields == {"columns": ["x", "y"], "cells": [["check", "x"], ["x", "none"]]}  # texts 키가 생기지 않는다


def test_check_rejects_both_fields_bad_shape_and_too_long_text():
    assert "함께 쓸 수 없습니다" in check_explainer("explain_table", screen(scene(cells=[["check", "x"]] * 4))).error
    assert "4행 x 2열" in check_explainer("explain_table", screen(scene(texts=TEXTS[:3]))).error
    long = [list(r) for r in TEXTS]
    long[0][0] = "가나다라 " * 9
    assert "두 줄" in check_explainer("explain_table", screen(scene(texts=long))).error
    assert "모두 비었" in check_explainer("explain_table", screen(scene(texts=[["", ""]] * 4))).error


def test_script_prompt_lists_cell_texts():
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [{k: v for k, v in scene().items() if k != "script"}]})[0])
    assert "e1: GET (하는 일: 가져오기, 예시: 글 목록 보기)" in user
    assert "e4: DELETE (하는 일: 지우기, 예시: -)" in user


def test_pptx_table_has_the_cell_texts_and_equal_columns(tmp_path):
    path = tmp_path / "deck.pptx"
    build_pptx([scene()], path)
    table = next(sh for sh in Presentation(str(path)).slides[0].shapes if sh.has_table).table
    assert [[table.cell(r, c).text for c in range(3)] for r in range(5)] == [["", *COLS], *([n, *t] for n, t in zip(ROWS, TEXTS, strict=True))]
    assert len({col.width for col in table.columns}) == 1  # 행 이름 칸과 열 칸이 같은 폭


def test_assist_keeps_texts_when_the_answer_also_has_cells():
    cur = scene()
    cur_in = {**{k: v for k, v in cur.items() if k != "script"}, "target_chars": es._clean_chars(SCRIPT), "role": "body"}
    raw = scene_assist.AssistOut(template="explain_table", title=cur["title"], bullets=ROWS, script=SCRIPT, columns=COLS, texts=TEXTS,
                                 cells=[["check", "x"]] * 4)  # fmt: skip
    b = scene_assist.build(raw, cur, cur_in)
    assert not b.hard, b.issues
    assert b.scene["texts"] == TEXTS and "cells" not in b.scene
    assert {"code": "field_dropped", "field": "cells"} in b.warnings
