"""씬 템플릿 계약: 템플릿별 항목 수 범위, 위치별 화면 글 길이 한도, 그림 사용 여부, 강조 대상 id.

script_gen(입력 검증·마커), scene(렌더 입력 검증), slides_to_scenes(씬 만들기)가 같은 표를 쓴다.
강조 대상 id 는 e1..eN 이고, 그림이 있으면 그림이 e1, 글머리가 그다음 번호다.
big_statement 는 e1 하나, definition 은 e1 용어·e2 정의, checklist 는 e1..eN 항목 순서
(renderer/src/cueTargets.ts 와 같은 규칙. 모두 글머리 수 = 마커 수).
설명형 7종(explain_*)도 bullets 가 강조 항목 e1..eN 이고, hub·badge·columns 같은 추가 글은 마커가 없다.
설명형의 화면 글 한도는 글자 수가 아니라 줄 수다 (media/text_budget.py, 추가 필드 검사는 media/explainer.py).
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
    explainer: bool = False  # 설명형: item_chars 대신 줄 수 한도(media/explainer.check_explainer)를 쓴다

    def max_chars(self, index: int) -> int:
        """index 번째(0부터) 글머리의 최대 글자 수."""
        return self.item_chars[min(index, len(self.item_chars) - 1)]


TEMPLATES: dict[str, TemplateSpec] = {
    s.name: s
    for s in (
        TemplateSpec("title_bullets", 1, 4, "none"),
        TemplateSpec("image_focus", 0, 3, "required"),
        TemplateSpec("slide_image", 0, 3, "required"),  # 원본 슬라이드 그림 (e1) + 강조 항목 0~3개 (영역 regions 로 스포트라이트)
        TemplateSpec("steps", 2, 4, "none"),
        TemplateSpec("cards", 2, 4, "none"),
        TemplateSpec("section_title", 0, 0, "none"),
        TemplateSpec("big_statement", 1, 1, "none", (40,)),
        TemplateSpec("definition", 2, 2, "none", (15, 45)),  # [용어, 정의]
        TemplateSpec("checklist", 2, 4, "none", (24,)),
        # 설명형 (renderer/src/explainer). 항목 수 범위는 textBudget.ts 의 LIMITS 와 같다
        TemplateSpec("explain_lines", 1, 4, "none", explainer=True),  # 문장
        TemplateSpec("explain_fanout", 2, 4, "none", explainer=True),  # 항목 (+ hub)
        TemplateSpec("explain_table", 2, 4, "none", explainer=True),  # 행 이름 (+ columns, cells 또는 texts)
        TemplateSpec("explain_flow", 2, 4, "none", explainer=True),  # 단계
        TemplateSpec("explain_callout", 1, 2, "none", explainer=True),  # 문장 (+ badge)
        TemplateSpec("explain_contrast", 2, 2, "none", explainer=True),  # [전(잘못된 예), 후(올바른 예)] (+ labels)
        TemplateSpec("explain_checklist", 3, 5, "none", explainer=True),  # 확인 항목 문장 (추가 필드 없음)
    )
}

EXPLAINER_TEMPLATES = tuple(name for name, s in TEMPLATES.items() if s.explainer)


def check_regions(regions: object, n_bullets: int) -> str | None:
    """slide_image 의 regions: bullets 와 같은 개수의 [x, y, w, h] (1920x1080 기준 픽셀, 폭·높이 양수). 틀리면 한국어 메시지."""
    if not isinstance(regions, list) or len(regions) != n_bullets:
        return f"regions 는 bullets 와 같은 개수({n_bullets})의 목록이어야 합니다"
    for r in regions:
        if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in r)
                and r[2] > 0 and r[3] > 0):  # fmt: skip
            return "regions 의 각 항목은 [x, y, w, h] 숫자 4개이고 폭·높이가 양수여야 합니다"
    return None
# 설명형 템플릿별 추가 필드 (renderer/src/types.ts 와 같은 이름). 이 순서로 props 에 넣는다.
# 모든 설명형은 slideIn·slideOut(bool, 장면 전환)도 받는다 (덱 순서로 pipeline.lecture 가 정한다).
EXPLAINER_FIELDS: dict[str, tuple[str, ...]] = {
    "explain_lines": ("icons", "marks", "tones", "preview"),  # preview: 목차 미리 보기 도입이면 true (문장이 처음부터 다 보임, 없으면 키 없음)
    "explain_fanout": ("hub", "icons", "tones"),
    "explain_table": ("columns", "cells", "texts", "tones"),  # texts: 글 칸 표 (cells 대신, 둘 중 하나만)
    "explain_flow": ("icons", "tones"),
    "explain_callout": ("badge", "tone", "marks"),
    "explain_contrast": ("labels", "icons"),
    "explain_checklist": (),
}
# explain_contrast 에 labels 가 없을 때 화면·PPT 가 쓰는 칸 라벨 (renderer ExplainContrast.tsx 와 같아야 한다)
CONTRAST_DEFAULT_LABELS = ("잘못된 예", "올바른 예")
SLIDE_FIELDS = ("slideIn", "slideOut")
# 설명형 전용 키 전체 (다른 템플릿에 있으면 거절)
ALL_EXPLAINER_KEYS = frozenset(k for fs in EXPLAINER_FIELDS.values() for k in fs) | frozenset(SLIDE_FIELDS)
# 설명형 장면에 theme 이 없을 때 쓰는 팔레트 (burgundy·orange 는 경고 빨강과 가까워 비권장, Architecture 7장)
EXPLAINER_DEFAULT_THEME = "navy"
# 설명형 배치 버전 (scene 의 layout_version -> props.layoutVersion, renderer/src/explainer/common.tsx BodyV2).
# 키가 없으면 1(예전 배치)이고 props 에도 넣지 않아 이미 만든 영상의 props·렌더 지문이 바이트까지 같다.
# 2: explain_lines·explain_checklist·explain_callout 본문 세로 배치 + 체크 표 폭 1600.
# 3: 2 의 배치 + 영상미 (회백색 배경, 카드, 숫자 카운트업, 형광펜 등. renderer/src/explainer/v3.tsx). 글 폭·글자 크기 단계·한도는 그대로.
# 4: v4 벤토 배치 (renderer/src/v4, 서버 props 를 adapter.ts 가 변환). 설명형과 표지(section_title)에만 props.layoutVersion 이 들어간다.
#    v4 는 개선을 v4 안에서 이어 가고(새 버전 없음) 모습이 바뀌면 renderer/RENDER_EPOCH 를 +1 한다 (docs/Architecture.md 7장 "배치 버전 4").
# 새 작업만 LAYOUT_VERSION_DOC(문서 흐름, pipeline.outline_to_scenes)·LAYOUT_VERSION_PPT(PPT 설명형 흐름)를 넣는다.
# 되돌리기: 값을 3 으로 (이미 4 인 작업은 계속 렌더·수정된다).
LAYOUT_VERSIONS = (1, 2, 3, 4)
LAYOUT_VERSION_DOC = 4
LAYOUT_VERSION_PPT = 4  # PPT 설명형 흐름(--style explainer)의 기본 배치 버전. 되돌리기: 1 또는 3

# 렌더러(renderer/src)에 실제로 구현된 템플릿. renderer/src/Scene.tsx 의 LAYOUTS 키와 같아야 한다 (테스트가 확인).
# 새 템플릿은 TEMPLATES, 렌더러 구현, 여기를 함께 추가한다.
# 설명형 7종은 렌더러에서 임시로 renderer/src/explainer/layouts.tsx 의 EXPLAINER_LAYOUTS 에 있다 (테스트는 두 표의 키를 합쳐 비교).
RENDERABLE = frozenset(
    {"title_bullets", "image_focus", "slide_image", "steps", "cards", "section_title", "big_statement", "definition", "checklist",
     "explain_lines", "explain_fanout", "explain_table", "explain_flow", "explain_callout", "explain_contrast", "explain_checklist"}
)  # fmt: skip

# 기존(설명형이 아닌) 템플릿의 글머리 상한 = 4. PPT 입력 흐름(slides_to_scenes 의 balanced_sizes, plan.json 상수)이 쓰는 값이라
# 설명형 explain_checklist(최대 5)가 올리지 못하게 설명형은 뺀다 (설명형 상한은 각 TemplateSpec.max_items).
MAX_ITEMS = max(s.max_items for s in TEMPLATES.values() if not s.explainer)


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
