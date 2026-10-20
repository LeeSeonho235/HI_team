"""씬 템플릿 계약: 템플릿별 항목 수 범위, 위치별 화면 글 길이 한도, 그림 사용 여부, 강조 대상 id.

script_gen(입력 검증·마커), scene(렌더 입력 검증), slides_to_scenes(씬 만들기)가 같은 표를 쓴다.
강조 대상 id 는 e1..eN 이고, 그림이 있으면 그림이 e1, 글머리가 그다음 번호다.
big_statement 는 e1 하나, definition 은 e1 용어·e2 정의, checklist 는 e1..eN 항목 순서
(renderer/src/cueTargets.ts 와 같은 규칙. 모두 글머리 수 = 마커 수).
"""

from dataclasses import dataclass

DEFAULT_TEMPLATE = "title_bullets"
DEFAULT_ITEM_CHARS = 15  # 화면 글(글머리) 한 개의 기본 최대 글자 수
MAX_LABEL_CHARS = 40  # 씬 label(상단 작은 글자) 최대 글자 수. script_gen, scene 이 같은 값을 쓴다
# 허용 팔레트 ID (섹션 번호 n 에 PALETTE_IDS[(n-1) % 4] 를 배정하는 순환 순서). 색이 아니라 ID 만 다룬다.
# renderer/src/theme/palettes.ts 의 PaletteId 와 같아야 한다 (테스트가 파일 텍스트로 확인).
PALETTE_IDS = ("burgundy", "teal", "navy", "orange")


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    min_items: int  # 글머리 개수 범위
    max_items: int
    image: str  # "none" | "required" (그림 필수·그림만 허용)
    item_chars: tuple[int, ...] = (DEFAULT_ITEM_CHARS,)  # 글머리 위치별 최대 글자 수. 항목이 더 많으면 마지막 값을 쓴다

    def max_chars(self, index: int) -> int:
        """index 번째(0부터) 글머리의 최대 글자 수."""
        return self.item_chars[min(index, len(self.item_chars) - 1)]


TEMPLATES: dict[str, TemplateSpec] = {
    s.name: s
    for s in (
        TemplateSpec("title_bullets", 1, 4, "none"),
        TemplateSpec("image_focus", 0, 3, "required"),
        TemplateSpec("steps", 2, 4, "none"),
        TemplateSpec("cards", 2, 4, "none"),
        TemplateSpec("section_title", 0, 0, "none"),
        TemplateSpec("big_statement", 1, 1, "none", (40,)),
        TemplateSpec("definition", 2, 2, "none", (15, 45)),  # [용어, 정의]
        TemplateSpec("checklist", 2, 4, "none", (24,)),
    )
}

# 렌더러(renderer/src)에 실제로 구현된 템플릿. renderer/src/Scene.tsx 의 LAYOUTS 키와 같아야 한다 (테스트가 확인).
# 새 템플릿은 TEMPLATES, 렌더러 구현, 여기를 함께 추가한다.
RENDERABLE = frozenset(
    {"title_bullets", "image_focus", "steps", "cards", "section_title", "big_statement", "definition", "checklist"}
)

MAX_ITEMS = max(s.max_items for s in TEMPLATES.values())


def max_item_chars(template: str, index: int) -> int:
    """template 의 index 번째 글머리 최대 글자 수. 모르는 템플릿은 기본값."""
    spec = TEMPLATES.get(template)
    return spec.max_chars(index) if spec else DEFAULT_ITEM_CHARS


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
