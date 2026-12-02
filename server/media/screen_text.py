"""화면 글 검사: 도우미 [적용](api/scene_assist.build)과 대본 수정 화면의 화면 글 고치기(POST …/edit 의 title·bullets 등)가 같이 쓴다.

검사 내용 (도우미가 만들던 것 그대로):
- 제목: 비어 있지 않은 40자 이내 (설명형은 check_explainer 가 60px 한 줄도 본다)
- 화면 글(bullets): 비어 있지 않은 글, 템플릿의 개수 범위(check_shape), 기본 템플릿은 칸별 글자 수(max_item_chars)
- 설명형 추가 칸(hub, columns, texts, badge, labels …): check_explainer 의 줄 수 한도(text_budget.py, 렌더러 textBudget.ts 와 같은 규칙).
  강조 낱말(marks)은 고친 글에 남아 있으면 유지하고(snap), 없으면 뺀다
- 링크·HTML·코드 같은 글 금지 (UNSAFE)
실패는 짧은 코드(code)와 사람이 읽는 이유(issue)로 돌려준다. 고정된 순서로 처음 걸린 것 하나만.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from media.explainer import check_explainer
from media.templates import TEMPLATES, check_shape, max_item_chars

MAX_TITLE_CHARS = 40
UNSAFE = re.compile(r"https?://|<|>|```|\{\{|\}\}|[\x00-\x08\x0b-\x1f]", re.IGNORECASE)
UNSAFE_ISSUE = "링크, 코드, HTML 같은 글은 쓸 수 없습니다 (마커 {{eN}} 외의 중괄호도 안 됩니다)"


@dataclass
class ScreenCheck:
    title: str = ""
    bullets: list[str] = field(default_factory=list)
    fields: dict = field(default_factory=dict)  # 설명형 추가 칸 (marks 는 고친 글에 맞춘 것)
    warnings: list = field(default_factory=list)
    code: str | None = None  # 실패 코드 (title, bullets, shape, item_chars, screen, unsafe_text)
    issue: str | None = None

    @property
    def ok(self) -> bool:
        return self.code is None


def clean_strings(values: object) -> list[str] | None:
    """앞뒤 공백을 지운 글 목록. 문자열이 아니거나 빈 글이 있으면 None."""
    if not isinstance(values, list):
        return None
    out = [v.strip() for v in values if isinstance(v, str)]
    return out if len(out) == len(values) and all(out) else None


def strings(obj: object) -> list[str]:
    """중첩된 목록·dict 안의 문자열을 모두 모은다 (화면에 나가는 글 검사용)."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [t for v in obj.values() for t in strings(v)]
    if isinstance(obj, list):
        return [t for v in obj for t in strings(v)]
    return []


def check_basics(template: str, title: str, bullets: object, has_image: bool) -> ScreenCheck:
    """제목·화면 글·개수·기본 템플릿 글자 수 (추가 칸을 보기 전에)."""
    c = ScreenCheck(title=title.strip())
    cleaned = clean_strings(bullets)
    if not c.title or len(c.title) > MAX_TITLE_CHARS:
        c.code, c.issue = "title", f"title 은 비어 있지 않은 {MAX_TITLE_CHARS}자 이내여야 합니다"
        return c
    if cleaned is None:
        c.code, c.issue = "bullets", "bullets 의 각 항목은 비어 있지 않은 문자열이어야 합니다"
        return c
    c.bullets = cleaned
    shape = check_shape(template, len(cleaned), has_image)
    if shape:
        c.code, c.issue = "shape", shape
        return c
    if not TEMPLATES[template].explainer:
        for i, text in enumerate(cleaned):
            if len(text) > max_item_chars(template, i):
                c.code, c.issue = "item_chars", f"bullets[{i}] 는 {max_item_chars(template, i)}자 이내여야 합니다 (현재 {len(text)}자)"
                return c
    return c


def check_fields(c: ScreenCheck, template: str, fields: dict) -> ScreenCheck:
    """설명형 추가 칸의 줄 수 한도와 위험한 글 (check_basics 를 통과한 c 에 이어서)."""
    c.fields = dict(fields)
    if TEMPLATES[template].explainer:
        chk = check_explainer(template, {"title": c.title, "bullets": c.bullets, **c.fields}, snap_marks=True)
        if chk.error:
            c.code, c.issue = "screen", chk.error
            return c
        c.fields = chk.fields
        c.warnings += [w for w in chk.warnings if isinstance(w, dict)]
    if any(UNSAFE.search(t) for t in [c.title, *c.bullets, *strings(c.fields)]):
        c.code, c.issue = "unsafe_text", UNSAFE_ISSUE
    return c


def check_screen_text(template: str, title: str, bullets: object, fields: dict, *, has_image: bool) -> ScreenCheck:
    """화면 글 전체 검사 (대본 수정 화면의 화면 글 고치기). 도우미는 두 단계 사이에 추가 칸 고르기를 더해 build 에서 나눠 부른다."""
    c = check_basics(template, title, bullets, has_image)
    return check_fields(c, template, fields) if c.ok else c


def text_rules(scene: dict) -> dict:
    """웹 검사용 한도 (GET …/stage 의 text_rules). 설명형 줄 수 규칙은 웹이 렌더러 textBudget.ts 를 그대로 쓰고, 여기서는 글자 수 한도만."""
    template = scene.get("template") or "title_bullets"
    spec = TEMPLATES.get(template)
    n = len(scene.get("bullets") or [])
    return {
        "title_chars": MAX_TITLE_CHARS,
        "explainer": bool(spec and spec.explainer),
        "item_chars": [] if spec is None or spec.explainer else [max_item_chars(template, i) for i in range(n)],
    }
