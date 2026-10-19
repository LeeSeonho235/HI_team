"""씬 템플릿 계약: 템플릿별 항목 수 범위, 그림 사용 여부, 강조 대상 id.

script_gen(입력 검증·마커), scene(렌더 입력 검증), slides_to_scenes(씬 만들기)가 같은 표를 쓴다.
강조 대상 id 는 e1..eN 이고, 그림이 있으면 그림이 e1, 글머리가 그다음 번호다.
"""

from dataclasses import dataclass

DEFAULT_TEMPLATE = "title_bullets"
MAX_LABEL_CHARS = 40  # 씬 label(상단 작은 글자) 최대 글자 수. script_gen, scene 이 같은 값을 쓴다


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    min_items: int  # 글머리 개수 범위
    max_items: int
    image: str  # "none" | "required" (그림 필수·그림만 허용)


TEMPLATES: dict[str, TemplateSpec] = {
    s.name: s
    for s in (
        TemplateSpec("title_bullets", 1, 4, "none"),
        TemplateSpec("image_focus", 0, 3, "required"),
        TemplateSpec("steps", 2, 4, "none"),
        TemplateSpec("cards", 2, 4, "none"),
        TemplateSpec("section_title", 0, 0, "none"),
    )
}

# 렌더러(renderer/src)에 실제로 구현된 템플릿. 지금은 계약의 5개 전부. 새 템플릿은 TEMPLATES 와 렌더러 구현을 함께 추가한다.
RENDERABLE = frozenset(TEMPLATES)

MAX_ITEMS = max(s.max_items for s in TEMPLATES.values())


def check_shape(template: str, n_bullets: int, has_image: bool) -> str | None:
    """계약 위반이면 한국어 메시지, 아니면 None."""
    spec = TEMPLATES.get(template)
    if spec is None:
        return f"template 은 {'|'.join(TEMPLATES)} 중 하나여야 합니다 (현재: {template!r})"
    if spec.image == "required" and not has_image:
        return f"{template} 템플릿에는 image 가 필요합니다"
    if spec.image == "none" and has_image:
        return f"{template} 템플릿에는 image 를 쓸 수 없습니다"
    if not spec.min_items <= n_bullets <= spec.max_items:
        want = f"{spec.min_items}개" if spec.min_items == spec.max_items else f"{spec.min_items}~{spec.max_items}개"
        return f"{template} 템플릿의 bullets 는 {want}여야 합니다 (현재: {n_bullets})"
    return None


def expected_markers(n_bullets: int, has_image: bool = False) -> list[str]:
    """대본에 한 번씩, 이 순서로 들어가야 하는 마커 id."""
    return [f"e{i}" for i in range(1, n_bullets + int(has_image) + 1)]
