"""아이콘 목록 확장 (IT·테크, AI 도구, 비즈니스, 재테크, 커리어 45개, 226 -> 271).

새 뜻(ko)이 기존 아이콘의 규칙 선택(icon_pick.rule_icon)을 가로채지 않는지, PPT 에서 아이콘 하나가 도형 하나인지 본다.
"""

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn

from media import icon_pick
from media import pptx_icons as pi
from media.explainer import icon_names
from media.pptx_parse import parse_pptx
from pipeline.scenes_to_pptx import build_pptx

NEW = """database-backup circuit-board memory-stick webhook container git-pull-request git-commit-horizontal git-merge
mouse-pointer-click wifi-off gauge blocks
brain-circuit bot-message-square wand-sparkles scan-text audio-lines text-cursor-input image-plus captions
chart-candlestick bitcoin hand-coins badge-dollar-sign vault gem shield-plus badge-percent chart-bar kanban gavel
signature headset shopping-bag goal clipboard-check pen-tool badge-check
file-user user-check user-round-search medal briefcase-business circle-user coffee""".split()


def usable(ko: str) -> bool:
    return len(ko) >= icon_pick.MIN_KO_CHARS and ko not in icon_pick.AMBIGUOUS_KO


def kos() -> dict[str, tuple[str, ...]]:
    return dict(icon_pick.catalog())


def test_new_icons_in_catalog_and_lucide():
    assert len(NEW) == len(set(NEW)) == 45
    names = icon_names()
    assert len(names) == 271 and set(NEW) <= names
    assert set(pi.icon_nodes()) == names  # lucide.ts 를 catalog.json 으로 다시 만들었다


def test_new_ko_rules():
    table = kos()
    new_kos = [(n, k) for n in NEW for k in table[n]]
    others = [(n, k) for n, ks in table.items() for k in ks if usable(k)]
    for name, ko in new_kos:
        assert usable(ko), (name, ko)  # 2글자 이상, 뜻이 넓은 낱말 아님
        for other, ok in others:
            if other == name:
                continue
            assert ko != ok, (name, ko, other)  # 같은 뜻 없음
            assert ok not in ko and ko not in ok, (name, ko, other, ok)  # 서로 안에 들어 있지 않음 (가로채기 방지)


@pytest.mark.parametrize("name", NEW)
def test_new_ko_picks_its_icon(name):
    for ko in kos()[name]:
        assert icon_pick.rule_icon(ko) == name


def test_every_usable_ko_picks_its_own_icon():
    """기존 226개를 포함한 모든 뜻이 자기 아이콘을 고른다 (새 뜻이 기존 결과를 바꾸면 여기서 깨진다)."""
    wrong = [(n, k, icon_pick.rule_icon(k)) for n, ks in kos().items() for k in ks if usable(k) and icon_pick.rule_icon(k) != n]
    assert wrong == []


def _fanouts(with_icons: bool) -> list[dict]:
    out = []
    for i in range(0, len(NEW), 4):
        group = NEW[i : i + 4]
        icons = group + [None] * (2 - len(group))  # fanout 은 항목 2개 이상
        bullets = [f"항목 {j + 1}" for j in range(len(icons))]
        out.append({"title": f"아이콘 {i // 4 + 1}", "template": "explain_fanout", "hub": "중심", "bullets": bullets,
                    "icons": icons if with_icons else [None] * len(icons), "section": "아이콘", "theme": "navy",
                    "script": " ".join(f"{{{{e{j + 1}}}}}항목 {j + 1} 을 설명해요." for j in range(len(icons)))})  # fmt: skip
    return out


def test_new_icons_one_shape_each_in_pptx(tmp_path):
    for name in NEW:
        assert pi.cust_geom_xml(name).count("<a:pathLst>") == 1
    with_path, without_path = tmp_path / "with.pptx", tmp_path / "without.pptx"
    build_pptx(_fanouts(True), with_path)
    build_pptx(_fanouts(False), without_path)
    prs = Presentation(str(with_path))
    icons = [sh for slide in prs.slides for sh in slide.shapes if sh.name.startswith("Icon ")]
    assert len(icons) == len(NEW)  # 아이콘 하나 = 도형 하나
    assert all(sh._element.spPr.find(qn("a:custGeom")) is not None for sh in icons)
    # 다시 읽어도 아이콘 하나가 빈 도형 하나로 세어진다
    with_s = [s["stats"]["empty_shape_count"] for s in parse_pptx(with_path).data["slides"]]
    without_s = [s["stats"]["empty_shape_count"] for s in parse_pptx(without_path).data["slides"]]
    per_slide = [sum(x is not None for x in sc["icons"]) for sc in _fanouts(True)]
    assert [a - b for a, b in zip(with_s, without_s, strict=True)] == per_slide
