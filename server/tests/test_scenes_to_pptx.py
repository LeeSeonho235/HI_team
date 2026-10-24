"""pipeline.scenes_to_pptx, media.pptx_icons: 설명형 장면 -> 고칠 수 있는 PPTX. 외부 호출·LibreOffice 없음."""

import json
import zipfile

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn

from media import pptx_icons as pi
from media.explainer import icon_names
from media.pptx_parse import parse_pptx
from pipeline import scenes_to_pptx as s2p
from pipeline.scenes_to_pptx import DEFAULT_FONT, ScenesPptxError, build_pptx, notes_text

PX = 6350


def script(n: int) -> str:
    return " ".join(f"{{{{e{i + 1}}}}}항목 {i + 1} 을 설명해요." for i in range(n))


def scenes() -> list[dict]:
    """설명형 5종 하나씩 + 아이콘 4개 fanout (빈 도형이 가장 많은 경우)."""
    out = [
        {"title": "API가 뭐예요", "template": "explain_lines", "bullets": ["API는 프로그램끼리 정해진 규칙대로 주고받는 창구예요", "열쇠는 남에게 주지 않아요"],
         "icons": ["plug", None], "marks": ["창구", "열쇠"], "tones": ["normal", "warn"]},
        {"title": "결제 API", "template": "explain_fanout", "hub": "결제 API", "bullets": ["카드", "계좌", "간편결제", "포인트"],
         "icons": ["credit-card", "landmark", "smartphone", "coins"], "tones": ["normal", "normal", "normal", "warn"]},
        {"title": "요청과 응답", "template": "explain_flow", "bullets": ["요청", "처리", "응답"], "icons": ["send", "server", None],
         "tones": ["normal", "warn", "normal"]},
        {"title": "방식 비교", "template": "explain_table", "columns": ["빠름", "쉬움"], "bullets": ["REST", "GraphQL"],
         "cells": [["check", "x"], ["x", "none"]], "tones": ["normal", "warn"]},
        {"title": "API 키", "template": "explain_callout", "badge": "주의", "bullets": ["키는 코드에 적지 않아요"], "marks": ["코드"], "tone": "warn"},
    ]  # fmt: skip
    for sc in out:
        sc.update(section="API", theme="navy", script=script(len(sc["bullets"])))
    return out


@pytest.fixture
def deck(tmp_path):
    path = tmp_path / "deck.pptx"
    res = build_pptx(scenes(), path)
    return path, res


def test_icons_all_convert_one_path_list_each():
    nodes = pi.icon_nodes()
    assert set(nodes) == set(icon_names()) and len(nodes) == 226
    for name in nodes:
        xml = pi.cust_geom_xml(name)
        assert xml.count("<a:pathLst>") == 1 and xml.count("<a:moveTo>") >= 1


def test_arc_flags_without_separators():
    # "a2 2 0 012-2": 큰 호 0, 방향 1, 끝점 (2, -2) (lucide 의 contact 아이콘)
    (sub,) = pi.parse_path("M7 21a2 2 0 012-2")
    assert sub[0] == ("M", (7.0, 21.0))
    assert sub[-1][0] == "C" and sub[-1][1][-2:] == pytest.approx((9.0, 19.0))


def test_relative_and_shorthand_commands():
    (sub,) = pi.parse_path("M1 1h2v3l-1 1zm5 5c1 0 2 1 2 2s1 2 2 2")[:1]
    assert [op for op, _ in sub] == ["M", "L", "L", "L", "Z"]
    second = pi.parse_path("M1 1h2v3l-1 1zm5 5c1 0 2 1 2 2s1 2 2 2")[1]
    assert second[0] == ("M", (6.0, 6.0))  # z 뒤 상대 m 은 하위 경로 시작점(1, 1) 기준
    assert second[1] == ("C", (7.0, 6.0, 8.0, 7.0, 8.0, 8.0))
    assert second[2] == ("C", (8.0, 9.0, 9.0, 10.0, 10.0, 10.0))  # s 의 첫 제어점 = 2 x (8, 8) - 앞 제어점 (8, 7)


def test_circle_bounds():
    (sub,) = [s for _, s in pi.icon_subpaths("clock")][:1]
    pts = [v[-2:] for op, v in sub if op in ("M", "C")]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((2, 22, 2, 22))


def test_filled_nodes_keep_fill():
    filled = [f for f, _ in pi.icon_subpaths("key-round")]
    assert True in filled and False in filled
    xml = pi.cust_geom_xml("key-round")
    assert xml.count('fill="none"') == len(filled) - filled.count(True)


def test_one_slide_per_scene_notes_without_markers(deck):
    path, res = deck
    assert res["slides"] == 5 and res["notes_chars"] > 0
    data = parse_pptx(path).data
    for sc, sl in zip(scenes(), data["slides"], strict=True):
        assert sl["notes"] == notes_text(sc) and "{{" not in sl["notes"] and sl["notes"].startswith("항목 1")


def test_reparse_title_first_and_all_screen_text(deck):
    path, _ = deck
    for sc, sl in zip(scenes(), parse_pptx(path).data["slides"], strict=True):
        texts = sorted((e for e in sl["elements"] if e["type"] == "text"), key=lambda e: (e["box"][1], e["box"][0]))
        assert texts[0]["text"] == sc["title"]  # 제목이 맨 위 글 (slides_to_scenes 가 제목으로 읽는 자리)
        got = [p["text"] for e in texts[1:] for p in e["paragraphs"]]
        got += [c for t in sl["elements"] if t["type"] == "table" for row in t["rows"] for c in row if c]
        exp = [*sc["bullets"], *(sc[k] for k in ("hub", "badge") if k in sc), *sc.get("columns", [])]
        exp += [{"check": "✓", "x": "✕"}[v] for row in sc.get("cells", []) for v in row if v != "none"]
        assert sorted(got) == sorted(exp)
        assert sl["stats"]["empty_shape_count"] < 10  # slides_to_scenes 의 건너뛰기 기준(complex_shapes)


def test_editable_objects_not_pictures(deck):
    path, _ = deck
    prs = Presentation(str(path))
    assert prs.slide_width == 1920 * PX and prs.slide_height == 1080 * PX
    kinds = [sh.shape_type for slide in prs.slides for sh in slide.shapes]
    assert MSO_SHAPE_TYPE.PICTURE not in kinds
    assert sum(sh.has_table for sh in prs.slides[3].shapes if hasattr(sh, "has_table")) == 1
    icons = [sh for slide in prs.slides for sh in slide.shapes if sh.name.startswith("Icon ")]
    # lines 1 + fanout 4 + flow 2(+warn 1) + callout 1 = 아이콘 하나 = 도형 하나
    assert len(icons) == 1 + 1 + 4 + 2 + 1
    assert all(sh._element.spPr.find(qn("a:custGeom")) is not None for sh in icons)
    fan = prs.slides[1]
    assert sum(sh.shape_type == MSO_SHAPE_TYPE.LINE for sh in fan.shapes) == 4  # 연결선


def test_colors_point_and_warn(deck):
    path, _ = deck
    xml = zipfile.ZipFile(path).read("ppt/slides/slide1.xml").decode()
    assert "1E3A8A" in xml and "C81E1E" in xml  # navy 하나, 경고만 빨강
    assert {c for c in ("800020", "0F766E", "C2410C") if c in xml} == set()
    callout = zipfile.ZipFile(path).read("ppt/slides/slide5.xml").decode()
    assert "1E3A8A" in callout  # 제목 막대는 포인트 색, 상자·라벨은 경고 빨강
    assert callout.count("C81E1E") >= 3


def test_marks_bold(deck):
    path, _ = deck
    para = Presentation(str(path)).slides[0].shapes
    runs = [r for sh in para if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs]
    bold = {r.text for r in runs if r.font.bold}
    assert {"창구", "열쇠", "API가 뭐예요"} <= bold and "API는 프로그램끼리 정해진 규칙대로 주고받는 " not in bold


def test_font_latin_and_east_asian(tmp_path):
    for font in (DEFAULT_FONT, "Pretendard"):
        path = tmp_path / f"{font}.pptx"
        build_pptx(scenes(), path, font=font)
        xml = zipfile.ZipFile(path).read("ppt/slides/slide2.xml").decode()
        assert f'<a:latin typeface="{font}"/>' in xml and f'<a:ea typeface="{font}"/>' in xml


def test_deterministic_parts(tmp_path):
    a, b = tmp_path / "a.pptx", tmp_path / "b.pptx"
    build_pptx(scenes(), a)
    build_pptx(scenes(), b)
    za, zb = zipfile.ZipFile(a), zipfile.ZipFile(b)
    assert za.namelist() == zb.namelist()
    assert all(za.read(n) == zb.read(n) for n in za.namelist())  # zip 안 시각만 다를 수 있다


def test_wide_font_shrinks_long_items(tmp_path):
    # 16자 = 렌더러 40px 단계(14.4em)에 들어가는 최대. 아이콘이 있으면 PPTX 글 폭 580px 은 넓은 글꼴 기준 13.6em 이라 줄인다
    sc = {"title": "긴 항목", "template": "explain_fanout", "hub": "중심", "bullets": ["관계형데이터베이스시스템분산트랜", "짧음"],
          "icons": ["database", None], "section": "A", "script": script(2)}  # fmt: skip
    res = build_pptx([sc], tmp_path / "x.pptx")
    assert res["shrunk"] >= 1 and res["unfit"] == 0
    runs = [r for sh in Presentation(str(tmp_path / "x.pptx")).slides[0].shapes if sh.has_text_frame
            for p in sh.text_frame.paragraphs for r in p.runs]  # fmt: skip
    size = {r.text: r.font.size.pt for r in runs}
    assert size["관계형데이터베이스시스템분산트랜"] < 20 and size["짧음"] == size["관계형데이터베이스시스템분산트랜"]  # 렌더러 단계 40px(20pt) 보다 작게, 항목 모두 같은 크기


def test_rejects_non_explainer_and_contract(tmp_path):
    bad = [{"title": "표지", "template": "section_title", "bullets": [], "script": ""}]
    with pytest.raises(ScenesPptxError, match="설명형"):
        build_pptx(bad, tmp_path / "x.pptx")
    long = scenes()[:1]
    long[0]["bullets"] = ["가" * 200, "나"]
    with pytest.raises(ScenesPptxError, match="씬 0"):
        build_pptx(long, tmp_path / "y.pptx")
    assert not (tmp_path / "x.pptx").exists() and not (tmp_path / "y.pptx").exists()


def test_cli_reads_folder_or_file(tmp_path, capsys):
    folder = tmp_path / "otv" / "2_script"
    folder.mkdir(parents=True)
    (folder / "scenes.json").write_text(json.dumps({"scenes": scenes()}, ensure_ascii=False), encoding="utf-8")
    assert s2p.main([str(tmp_path / "otv"), "--out", str(tmp_path / "a.pptx")]) == 0
    assert s2p.main([str(folder / "scenes.json"), "--out", str(tmp_path / "b.pptx"), "--font", "Pretendard"]) == 0
    assert "슬라이드 5장" in capsys.readouterr().out
    assert s2p.main([str(folder), "--out", str(tmp_path / "c.pdf")]) == 1
    assert s2p.main([str(tmp_path / "none"), "--out", str(tmp_path / "d.pptx")]) == 1
