"""PPT 변환 보강 4건 (합성 슬라이드만 쓴다): 1x2 카드(#라벨), URL 출처 슬라이드, 좌우 비교 행, 대본 실패 장면 안내."""

import json

from fastapi.testclient import TestClient

from pipeline import slides_to_scenes as s2s
from tests.test_api import KEY, make, upload, wait_state


def el(text, x, y, pt, w=900, h=40, bullet=False):
    return s2s._El(x, y, [s2s._Para(text, bullet, 0, None, pt)], w, h)


def extract(els, canvas_w=1920):
    return s2s._extract_items(els, canvas_w)[0]


# ---------------------------------------------------------------- #2 1x2 카드


def label_cards(label=True, lines=2):
    out = []
    for x, name in ((150, "가"), (1038, "나")):
        if label:
            out.append(el(f"# 라벨{name}", x, 501, 12.0, w=747, h=226))
        out.append(el(f"제목{name}", x, 573, 16.5, h=45))
        for k in range(lines - 1):
            out.append(el(f"설명{name}{k}.", x, 636 + k * 50, 13.5, h=36))
    return out


def test_one_by_two_cards_with_hash_label_read_both_columns():
    items = extract(label_cards())
    assert [i.kw_source for i in items] == ["제목가", "제목나"]  # '#' 라벨은 제목이 아니다
    assert items[0].parts == ["# 라벨가", "제목가", "설명가0."] and items[1].parts[0] == "# 라벨나"
    assert all(i.origin == "column" and i.label_head for i in items)


def test_one_by_two_cards_without_label():
    items = extract(label_cards(label=False))
    assert [i.kw_source for i in items] == ["제목가", "제목나"] and not items[0].label_head


def test_short_cards_not_misread():
    assert s2s._short_cards(label_cards(lines=4), [0, 0, 0, 0, 1, 1, 1, 1]) is None  # 줄 수 상한(3) 초과
    # 라벨이 한쪽 열에만 있다
    els = label_cards()
    del els[3]
    assert all(i.origin != "column" for i in extract(els))
    # 제목과 설명 글자 크기가 같다 (이름 | 값 표)
    els = label_cards(label=False)
    assert all(i.origin != "column" for i in extract([el(e.text, e.x, e.y, 13.5, e.w, e.h) for e in els]))
    # 글자 크기를 모른다
    assert all(i.origin != "column" for i in extract([el(e.text, e.x, e.y, None, e.w, e.h) for e in els]))
    # 열의 요소 수가 다르다
    els = label_cards(label=False)
    els.append(el("설명가1.", 150, 690, 13.5, h=36))
    assert all(i.origin != "column" for i in extract(els))
    # 제목과 설명이 멀다
    els = label_cards(label=False)
    els = [el(e.text, e.x, e.y + (200 if e.text.startswith("설명") else 0), e.paras[0].font_pt, e.w, e.h) for e in els]
    assert all(i.origin != "column" for i in extract(els))


def test_hash_label_after_title_is_not_a_label_card():
    els = [el("제목가", 150, 500, 16.5, h=45), el("# 설명", 150, 560, 13.5, h=36),
           el("제목나", 1038, 500, 16.5, h=45), el("# 설명2", 1038, 560, 13.5, h=36)]
    assert all(i.origin != "column" for i in extract(els))


def test_two_by_two_grid_and_name_value_rows_unchanged():
    # 2x2 격자(8요소)는 기존 _two_column_cards, 이름|값 행은 기존 행 배치
    els = [el(f"{n}", 100, 300 + i * 80, 15.0, w=300) for i, n in enumerate(["가", "나"])]
    els += [el(f"{n}값", 900, 300 + i * 80, 15.0, w=300) for i, n in enumerate(["가", "나"])]
    assert [i.origin for i in extract(els)] == ["row", "row"]


# ---------------------------------------------------------------- #1 좌우 비교 행


def compare(rows=4):
    out = [el("Free Plan", 144, 511, 16.5, w=976), el("Claude Pro", 1032, 511, 16.5, w=888)]
    for r in range(rows - 1):
        out += [el(f"왼쪽{r}: 값", 144, 574 + r * 54, 13.5, w=930, h=36), el(f"오른쪽{r}: 값", 1032, 574 + r * 54, 13.5, w=888, h=36)]
    return out


def test_compare_rows_join_left_and_right():
    items = extract(compare())
    assert items[0].kw_source == "Free Plan | Claude Pro" and items[1].kw_source == "왼쪽0: 값 | 오른쪽0: 값"
    assert items[1].parts == ["왼쪽0: 값", "오른쪽0: 값"] and all(i.joined and i.origin == "row" for i in items) and len(items) == 4


def test_compare_rows_not_misread():
    narrow = [el(f"이름{i}", 100, 300 + i * 80, 15.0, w=300) for i in range(3)] + [el(f"값{i}", 900, 300 + i * 80, 15.0, w=900) for i in range(3)]
    assert not any(i.joined for i in extract(narrow))  # 한쪽이 좁다: 이름 | 값
    steps = [el(f"STEP {i}", 100, 300 + i * 80, 15.0, w=900) for i in range(3)] + [el(f"제목{i}", 1000, 300 + i * 80, 15.0, w=900) for i in range(3)]
    assert not any(i.joined for i in extract(steps))  # 왼쪽이 순서 라벨
    assert not any(i.joined for i in extract(compare(rows=2)))  # 행이 모자란다
    els = compare()
    els.append(el("왼쪽만", 144, 790, 13.5, w=930, h=36))
    assert not any(i.joined for i in extract(els))  # 한 행에 요소가 하나
    els = compare()
    els[2] = el("가", 144, 574, 13.5, w=930, h=36, bullet=True)
    assert not any(i.joined for i in extract(els))  # 글머리


def test_compare_keyword_uses_left_when_over_limit_and_joined_when_short():
    items = extract(compare())
    kws, _, _ = s2s._group_keywords(items[1:2], "title_bullets")
    short = [el("A", 144, 511, 16.5, w=976), el("B", 1032, 511, 16.5, w=888)] + compare()[2:]
    assert s2s._group_keywords(extract(short)[:1], "title_bullets")[0] == ["A | B"]
    assert kws == ["왼쪽0: 값"]  # 한도를 넘으면 왼쪽 글만 줄인다 (예전 결과 그대로)


# ---------------------------------------------------------------- #3 URL 슬라이드


URL = "https://img. magnific. com/premium-vector/mobile-smartphone-app-ai-virtual-assistant_1162612-6176. jpg? semt=ais_hybrid&w=740&q=80"


def test_url_slide_detected_with_sentence_split_spaces():
    body = [el(URL, 262, 154, 9.75, w=1500), el("Source: www. magnific. com", 262, 207, 12.0), el(URL, 262, 290, 9.75, w=1500), el("Source: www. istockphoto. com", 262, 320, 12.0)]
    assert s2s._is_url_slide(body)


def test_normal_slides_with_a_link_are_not_url_slides():
    body = [el("Claude 는 긴 문서를 읽고 요약해 줍니다", 100, 300, 15.0), el("자세한 내용은 https://example.com 에서 볼 수 있어요", 100, 360, 15.0),
            el("질문과 피드백을 반복하며 개선합니다", 100, 420, 15.0)]
    assert not s2s._is_url_slide(body)
    assert not s2s._is_url_slide([])


def slide(index, elements):
    return {"index": index, "notes": "", "elements": elements, "stats": {}}


def txt(i, text, box, pt):
    return {"id": f"e{i}", "type": "text", "name": f"T{i}", "box": box, "paragraphs": [{"text": text, "level": 0, "bullet": False, "bullet_kind": None, "font_pt": pt}],
            "text": text, "min_font_pt": pt, "placeholder": None}


def test_url_slide_has_no_url_marker_scene(tmp_path):
    raw = "https://img.magnific.com/premium-vector/mobile-smartphone-app-ai-virtual-assistant-user-interface_1162612-6176.jpg?semt=ais_hybrid&w=740&q=80"
    good = [txt(1, "내용 슬라이드", [96, 84, 800, 60], 24.0), txt(2, "첫 번째 핵심 내용 문장입니다", [96, 200, 900, 40], 16.0),
            txt(3, "두 번째 핵심 내용 문장입니다", [96, 260, 900, 40], 16.0)]
    src = [txt(1, "Image Sources", [90, 90, 336, 42], 18.0), txt(2, raw, [262, 154, 1582, 45], 9.75), txt(3, "Source: www.magnific.com", [262, 207, 360, 27], 12.0),
           txt(4, raw, [262, 290, 1658, 22], 9.75), txt(5, "Source: www.istockphoto.com", [262, 320, 400, 27], 12.0)]
    cover = [txt(1, "표지 제목", [96, 300, 900, 80], 40.0), txt(2, "부제", [96, 400, 900, 40], 18.0)]
    data = {"source": "x", "slide_size": {"canvas": [1920, 1080]}, "slides": [slide(1, cover), slide(2, good), slide(3, src)]}
    (tmp_path / "slides.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    plan = s2s.run_slides_to_scenes(tmp_path / "slides.json", tmp_path / "out", llm=None, model_label="mock", max_calls=None, style="classic", icon_llm=None)
    by = {s["index"]: s for s in plan["slides"]}
    assert by[3]["action"] == "skipped" and by[3]["reason"] == "trailing_divider_skipped"
    scenes = json.loads((tmp_path / "out" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    assert all("https" not in b and "Source" not in b for sc in scenes for b in sc["bullets"])
    assert all("https" not in sc["source_text"] for sc in scenes)


def test_shorten_never_leaves_scheme_only():
    for text in (URL, "참고 자료: " + URL, "Source: www. magnific. com/very-long-path-name-here/x"):
        kw, _ = s2s.shorten(text)
        assert kw not in ("https", "http") and len(kw) >= 2 and kw in s2s.norm(text)
    assert s2s.shorten("참고 자료: " + URL)[0] == "참고 자료"  # URL 앞의 말이 있으면 그것이 키워드


def test_shorten_without_url_unchanged():
    assert s2s.shorten("가나다")[1] == "as_is"
    assert s2s.shorten("현 상황: 매우 긴 설명이 계속 이어지는 문장입니다 정말로", 15) == ("이어지는 문장입니다 정말로", "tail_window")
    assert s2s.shorten("첫 번째, 필요한 도구를 미리 준비해 두기 그리고 점검") == ("준비해 두기 그리고 점검", "tail_window")


# ---------------------------------------------------------------- #5 대본 실패 장면


def fail_job(tmp_path, *, doc=False, errors=None, plan=None, error="script_gen_failed"):
    def boom(*a, **k):
        raise RuntimeError("x")

    app, manager, settings = make(tmp_path, boom)
    c = TestClient(app)
    c.__enter__()
    job_id = upload(c).json()["job_id"]
    wait_state(c, job_id, ("failed",))
    manager.wait_idle()
    d = settings.jobs_dir / job_id
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    st["stages"]["script"] = {**(st["stages"].get("script") or {}), "state": "failed", "error": error}
    (d / "status.json").write_text(json.dumps(st), encoding="utf-8")
    if doc:
        (d / "job.json").write_text(json.dumps({**json.loads((d / "job.json").read_text(encoding="utf-8")), "flow": "doc"}), encoding="utf-8")
    sdir = d / ("video/2_script" if doc else "3_script")
    sdir.mkdir(parents=True, exist_ok=True)
    if errors is not None:
        (sdir / "errors.json").write_text(json.dumps({"errors": errors}), encoding="utf-8")
    if plan is not None:
        (d / "2_scenes").mkdir(exist_ok=True)
        (d / "2_scenes" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return c, job_id


def test_failed_scene_is_slide_number_for_ppt_job(tmp_path):
    plan = {"slides": [{"index": 1, "scene_indexes": [0]}, {"index": 2, "action": "skipped"}, {"index": 4, "scene_indexes": [1, 2]}]}
    errs = [{"scene_index": 2, "error": f"비밀 {KEY}", "violations": [{"kind": "sentence_count", "found": 6}], "attempts": 2}]
    c, job_id = fail_job(tmp_path, errors=errs, plan=plan)
    with c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert body["failed_scene"] == {"scene_index": 2, "slide": 4}
        assert KEY not in json.dumps(body) and "sentence_count" not in json.dumps(body) and "비밀" not in json.dumps(body)


def test_failed_scene_is_scene_number_for_doc_job(tmp_path):
    c, job_id = fail_job(tmp_path, doc=True, errors=[{"scene_index": 3, "violations": []}])
    with c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert body["failed_scene"] == {"scene_index": 3, "slide": None}


def test_failed_scene_absent_when_not_script_failure_or_unreadable(tmp_path):
    for kw in ({"errors": [{"scene_index": 1}], "error": "render_failed"}, {"errors": None}, {"errors": []}, {"errors": [{"scene_index": "3"}]},
               {"errors": [{"scene_index": True}]}, {"errors": [{"scene_index": -1}]}):
        sub = tmp_path / str(abs(hash(json.dumps(kw, default=str))))
        sub.mkdir()
        c, job_id = fail_job(sub, **kw)
        with c:
            assert "failed_scene" not in c.get(f"/api/jobs/{job_id}").json()


def test_failed_scene_without_plan_match_falls_back_to_scene_number(tmp_path):
    c, job_id = fail_job(tmp_path, errors=[{"scene_index": 9}], plan={"slides": [{"index": 1, "scene_indexes": [0]}]})
    with c:
        assert c.get(f"/api/jobs/{job_id}").json()["failed_scene"] == {"scene_index": 9, "slide": None}


def test_compare_not_applied_to_uneven_pitch_card_like_grid():
    els = []
    for r, y in enumerate((400, 452, 600, 652)):
        els += [el(f"왼{r}", 138, y, 13.5, w=900), el(f"오{r}", 1020, y, 13.5, w=900)]
    assert not any(i.joined for i in extract(els))
