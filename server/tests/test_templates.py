"""템플릿 계약 표 테스트."""

import pytest

from media import templates as t


@pytest.mark.parametrize(
    ("template", "n", "image", "ok"),
    [
        ("title_bullets", 1, False, True),
        ("title_bullets", 4, False, True),
        ("title_bullets", 0, False, False),
        ("title_bullets", 5, False, False),
        ("title_bullets", 3, True, False),
        ("image_focus", 0, True, True),
        ("image_focus", 3, True, True),
        ("image_focus", 4, True, False),
        ("image_focus", 2, False, False),
        ("steps", 1, False, False),
        ("steps", 2, False, True),
        ("cards", 4, False, True),
        ("cards", 5, False, False),
        ("section_title", 0, False, True),
        ("section_title", 1, False, False),
        ("poster", 3, False, False),
    ],
)
def test_check_shape(template, n, image, ok):
    assert (t.check_shape(template, n, image) is None) is ok


def test_expected_markers():
    assert t.expected_markers(0) == []
    assert t.expected_markers(3) == ["e1", "e2", "e3"]
    assert t.expected_markers(4) == ["e1", "e2", "e3", "e4"]
    assert t.expected_markers(2, has_image=True) == ["e1", "e2", "e3"]  # 그림 e1, 캡션 e2, e3
    assert t.expected_markers(0, has_image=True) == ["e1"]


def test_default_is_renderable_and_known():
    assert t.DEFAULT_TEMPLATE in t.TEMPLATES and t.DEFAULT_TEMPLATE in t.RENDERABLE
    assert t.RENDERABLE <= set(t.TEMPLATES)
    assert t.MAX_ITEMS == 4
