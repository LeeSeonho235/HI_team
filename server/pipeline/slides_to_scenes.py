"""슬라이드 -> 씬 입력 변환: python -m pipeline.slides_to_scenes <slides.json> --out <dir>

입력: pipeline.import_ 가 만든 slides.json
출력: <out>/scenes_input.json (pipeline.script_gen 입력 형식) + <out>/plan.json (슬라이드별 처리 기록, 슬라이드 본문 없음)

규칙 기반이 기본이다 (외부 호출 0회). --llm real 은 "후보 번호 고르기"에만 쓴다:
키워드 후보(원문의 부분 문자열)를 규칙이 만들고, 후보가 필요한 개수보다 많은 경우에만 LLM 이 번호를 고른다.
LLM 은 문장을 쓰지 않으므로 원문에 없는 말이 섞일 수 없다.

코드로 강제하는 것:
  - 모든 키워드는 슬라이드 텍스트나 발표자 노트의 부분 문자열이다 (공백 정규화 후). 어기면 그 슬라이드를 건너뛴다.
  - 씬은 script_gen.validate_slides 를 통과해야 한다 (bullets 1~4개, 각 15자 이내). 어기면 그 슬라이드를 건너뛴다.

글머리는 있는 만큼 쓴다 (한 씬 최대 4개, 5개 이상이면 균형 있게 나눈다). 개수를 맞추려고 문장에서 채우거나
앞 씬의 항목을 되풀이하지 않는다. 문단형 슬라이드(글머리가 없는 한 문단)만 문장에서 최대 3개를 고른다.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from pydantic import BaseModel

from core.config import get_settings
from media import icon_pick
from media import text_budget as tb
from media.cue_align import target_words
from media.explainer import check_explainer, is_explainer
from media.images import ALLOWED_EXTS, ImageRefError, copy_into, resolve_in
from media import v4_shape
from media.templates import (
    DEFAULT_TEMPLATE,
    EXPLAINER_DEFAULT_THEME,
    EXPLAINER_FIELDS,
    LAYOUT_VERSION_PPT,
    MAX_ITEMS,
    MAX_LABEL_CHARS,
    PALETTE_IDS,
    TEMPLATES,
    max_item_chars,
)
from pipeline.script_gen import (
    DEFAULT_MAX_SCENES,
    MAX_BULLET_CHARS,
    ScriptInputError,
    split_sentences,
    validate_slides,
)
from providers.base import LLMProvider
from providers.factory import get_llm
from providers.llm.claude import LLMError, LLMResponseError

ICON_LLM_MAX_INPUT_CHARS = 8000  # 아이콘 고르기 한 번의 입력 (허용 목록 271줄 약 3.5천 자 + 항목)
ICON_LLM_MAX_TOKENS = 1500

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "keywords.md"

# 도형(내용 없는 shape)이 이 개수 이상이면 복잡한 도형 슬라이드로 보고 건너뛴다.
# 주의: 샘플 두 개에 맞춘 약한 신호다 (good_deck 정상 슬라이드 최대 8개, bad_deck 5번 11개). 실제 PPT 로 다시 맞출 것.
SKIP_EMPTY_SHAPE_THRESHOLD = 10

# 표 슬라이드: 2열의 짧은 표(이름 | 값 목록)만 줄마다 항목으로 바꾼다. 그 밖의 표는 건너뛴다 (table_slide).
# 첫 줄은 열 이름으로 보고 화면 항목에서 뺀다 (PPT 의 머리글 표시는 대개 꺼져 있다). 대본 근거(source_text)에는 남는다.
TABLE_ITEM_COLS = 2
TABLE_ITEM_MIN_ROWS, TABLE_ITEM_MAX_ROWS = 2, 12  # 열 이름 줄을 뺀 내용 줄 수
TABLE_ITEM_MAX_CELL_CHARS = 30

# 위아래로 쌓인 배치에서 소제목(한 문단) 바로 아래의 내용 상자는 소제목과 한 항목이 된다 (heading_box_merged).
HEADING_BOX_MAX_GAP = 40  # px, 소제목 아래 끝과 상자 위 끝의 간격
HEADING_BOX_FONT_RATIO = 1.15  # 소제목 글자가 상자의 가장 큰 글자보다 이 배 이상
# 카드(열) 배치: 왼쪽 x 가 달라도 가로로 이만큼(좁은 쪽 폭 대비) 겹치면 같은 열이다 (가운데 정렬 제목 + 왼쪽 정렬 내용)
COLUMN_OVERLAP_RATIO = 0.5
COLUMN_MAX_GAP = 100  # px, 같은 카드로 볼 위아래 요소의 세로 간격
CARD_TITLE_FONT_RATIO = 1.05  # 2열 카드 격자: 제목 글자가 설명 글자보다 이 배 이상 (_two_column_cards)
# 제목 바로 아래의 부제 한 줄은 화면 항목이 아니라 대본 근거다 (subtitle_to_source)
COMPARE_ROW_MIN_ROWS = 3  # 좌우 비교 행 배치: 행이 이 개수 이상이고 모든 행이 요소 둘 (_compare_rows)
COMPARE_ROW_WIDTH_RATIO = 0.6  # 좌우 요소 폭의 작은 쪽 / 큰 쪽이 이 값 이상
COMPARE_ROW_MIN_WIDTH_RATIO = 0.2  # 두 요소 모두 캔버스 폭의 이 비율 이상 (이름|값 행은 이름 칸이 좁다)
COMPARE_ROW_PITCH_TOL = 25  # 행 간격(y)의 가장 큰 값 - 가장 작은 값. 이보다 들쭉날쭉하면 카드 격자 같은 것이지 비교 표가 아니다
COMPARE_SEP = " | "
SHORT_CARD_MAX_LINES = 3  # 열마다 요소 수가 같은 1x2 카드의 줄 수 상한 (_short_cards)
URL_SLIDE_MIN_RATIO = 0.6  # 본문 글자 중 URL 이 이 비율 이상이면 출처 목록 슬라이드 (_is_url_slide)
_URL_RE = re.compile(r"(?:https?://|www\.)\S*(?:(?<=[.?])\s\S*)*", re.IGNORECASE)  # 문장 나누기가 "img. magnific. com"처럼 점 뒤에 공백을 넣은 URL 도 한 덩어리로
SUBTITLE_MAX_CHARS = 40
SUBTITLE_MAX_GAP = 40  # px, 제목 아래 끝과 부제 위 끝의 간격
SUBTITLE_FONT_RATIO = 0.7  # 부제 글자는 제목의 이 배 이하
SUBTITLE_MIN_REST = 2  # 부제를 빼고 남아야 하는 본문 요소 수
# O/X 비교표: 첫 줄은 열 이름(맨 왼쪽 칸은 비어도 된다), 첫 열은 행 이름, 나머지 칸은 모두 O/X/빈칸 표시인 표 (table_compare).
# 행 이름이 항목이 되고, 설명형(--style explainer)에서는 explain_table(행 x 열, 체크/엑스/빈칸)로 옮긴다.
# 행 수와 값 열 수는 explain_table 한도(text_budget LIMITS["table"])와 같다. 표시 기호는 소문자로 비교한다.
# 글 칸 표 (설명형만, analyze_slide(text_tables=True)): O/X 비교표가 아니어도 첫 줄이 열 이름, 첫 열이 행 이름이고
# 행 이름·열 이름·칸 글이 explain_table 글 칸 한도(text_budget.table_text_step)에 들어가면 행 이름을 항목으로 하고 칸 글은 texts 로 표 화면에 올린다 (table_text).
# 한도를 넘는 표는 지금처럼 원본 슬라이드 그림(slide_image_table)이다. classic 스타일은 이 경로를 쓰지 않는다 (결과 그대로).
COMPARE_MARKS = {
    "check": frozenset({"o", "○", "◯", "●", "✓", "✔", "v", "y", "yes", "예", "있음", "가능", "지원"}),
    "x": frozenset({"x", "×", "✕", "✗", "✘", "n", "no", "아니오", "없음", "불가", "미지원"}),
    "none": frozenset({"", "-", "–", "—"}),
}

# 문단형 슬라이드(글머리 없는 한 문단)에서 문장 후보로 만드는 글머리의 최대 개수
PROSE_MAX_ITEMS = 3
# 쓸 만한 그림의 기준. 주의: 샘플 한 개(ch8)에 맞춘 약한 신호다. 실제 PPT 로 다시 맞출 것.
IMAGE_MIN_SHORT_PX = 120  # 짧은 변이 이보다 작으면 image_too_small_side (가로로 긴 다이어그램을 버리지 않도록 낮춤)
IMAGE_MIN_AREA_RATIO = 0.08  # 슬라이드 면적 대비 표시 면적이 이보다 작으면 image_too_small_area
IMAGE_LOGO_MIN_SLIDES = 3  # 같은 바이트가 이 장수 이상에 나오면 로고로 보고 제외
IMAGE_MAX_CAPTIONS = 3  # image_focus 캡션 최대 개수 (항목이 더 많으면 pick_even 으로 고름)
# 아이콘 그림: 표시 면적이 IMAGE_ICON_MAX_AREA 미만이고 가로세로 비가 IMAGE_ICON_ASPECT 안(정사각형에 가까움)인 그림이
# 배경이 투명(네 모서리 alpha 0)하거나 같은 슬라이드에 2장 이상이면 아이콘으로 보고 주인공 그림에서 뺀다 (image_icon_like).
# 주의: 실제 PPT(중간발표 3·4쪽 장바구니·카메라 아이콘) 보고를 바탕으로 정한 약한 신호다. 실제 PPT 로 다시 맞출 것.
IMAGE_ICON_MAX_AREA = 0.15
IMAGE_ICON_ASPECT = (0.8, 1.25)
# 반복 글(푸터, 쪽 번호) 제외. 같은 글(숫자열은 #으로 바꿔 비교)이 거의 같은 위치에 이 장수 이상 나오면 본문이 아니다.
# 제목과 본문 숫자(통계 등)를 지키려고 슬라이드 아래쪽 띠에 있는 짧은 글만 대상으로 한다. 주의: 샘플 한 개(api_adult)에 맞춘 약한 값이다.
FOOTER_MIN_SLIDES = IMAGE_LOGO_MIN_SLIDES  # 로고 그림 규칙과 같은 장수
FOOTER_MAX_CHARS = 40
FOOTER_POS_TOL_PX = 24  # box 왼쪽 위 (x, y) 허용 오차
FOOTER_BAND_TOP_RATIO = 0.85  # box 세로 중심이 캔버스 높이의 이 비율보다 아래에 있어야 한다
# 제목 중복 제거: 본문 문단이 제목과 같거나 제목의 앞부분(이 글자 수 이상)이면 뺀다. 소제목 위에 있는 진짜 제목 판정은 크기 비율로 한다.
TITLE_PREFIX_MIN_CHARS = 6
EYEBROW_FONT_RATIO = 1.5  # 첫 글 요소(소제목)보다 이 배 이상 큰 단일 문단이 바로 아래에 있으면 그것이 화면 제목이다
# 번호·소제목 라벨: 항목 내용이 아니라 항목 앞에 붙은 표지다 ("첫 번째", "STEP 02", "현 상황").
# 긴 항목을 줄일 때 구두점 앞 라벨 조각은 건너뛰고, 라벨만 있는 글은 바로 뒤 글을 항목 제목으로 쓴다 (label_as_item_head).
# 순서 라벨(ordinal)은 steps 의 번호 신호로 센다. 일반 소제목 목록은 실제 PPT 로 늘려 갈 것.
_ORDINAL_LABEL = re.compile(
    r"(?:(?:첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*번?째|(?:step|part)\s*0*\d{1,2}|\d{1,2}\s*단계|0\d|[①-⑳])\s*[.:：)]?",
    re.IGNORECASE,
)
GENERIC_LABELS = frozenset(  # 공백을 뺀 글자로 비교한다
    {"현상황", "현황", "문제", "문제점", "원인", "해결", "해결책", "해결방안", "목표", "목적", "배경", "결과", "개요",
     "방법", "효과", "기대효과", "결론", "요약", "특징", "장점", "단점", "예시", "사례", "이유"}
)  # fmt: skip
# 조각 키워드 고치기 (noun_phrase, 2026-10-30): 줄인 키워드가 연결 어미("그리고 …", "…할 수 있어야")나 조사("…영상이")로
# 끊긴 조각이면, 15자 안의 연속 어절 후보 중 명사로 끝나는 것을 점수로 다시 고른다 ("~하다" 동사는 명사까지, 조사는 뗀다).
# 주의: 보고된 예(중간발표 8·9쪽 "화면을 그리고", "검토하고 수정할 수 있어야")와 합성 문장으로 정한 약한 규칙이다.
_KW_HA = ("하도록", "하지만", "되어야", "하고", "하며", "하는", "해야", "하여", "해서", "하면", "되고", "되는", "된다", "한다", "합니다",
          "됩니다", "했다", "됐다", "할", "한", "된", "될", "함", "됨")  # fmt: skip
_KW_CLAUSE = ("면서", "어도", "아도", "지만", "는데", "어서", "아서", "니까", "거나", "도록", "려고", "어야", "아야", "여야", "수록")
_KW_AUX = frozenset({"수", "것", "있어야", "있도록", "있고", "있는", "있다", "않아도", "않고", "없이", "한다", "함"})
_KW_PRED = ("다", "요", "함", "음", "임", "됨", "죠", "게", "히", "이")
_KW_VERB_A = ("어", "아", "여")  # "만들어", "나누어", "보여". 네 글자 이상이면 외래어 명사로 본다 ("하드웨어", "아이디어")
_KW_CASE = ("에서", "까지", "부터", "을", "를", "이", "가", "은", "는", "의", "에", "와", "과", "도")
_KW_ADVERB = frozenset({"반드시", "직접", "서로", "매우", "함께", "다시", "모두", "항상", "바로", "먼저", "특히", "미리", "꼭", "더", "잘",
                        "가장", "계속", "아주", "정말", "이미", "곧", "또", "또한", "그리고", "그러므로", "따라서", "그래서"})  # fmt: skip
# 글머리 기능 대신 손으로 친 글머리 기호 ("- 항목", "• 항목"). 기호와 뒤 공백을 뗀다 (manual_bullet_removed)
_MANUAL_BULLET = re.compile(r"^[-–—•·∙◦▪▫■□●○◆◇►▸✓✔➢➤*]\s+(?=\S)")
# 열 배치에서 슬라이드 폭 전체를 쓰는 긴 글(요약, 참고 문장)은 열이 아니다: 항목에서 빼고 source_text 에만 남긴다 (wide_text_to_source).
# 주의: 샘플 한 개(api_adult)에 맞춘 약한 값이다. 그 덱의 정상 열 요소는 폭 43% 이하, 문제 요소는 87% 이상이었다.
WIDE_TEXT_MIN_WIDTH_RATIO = 0.6  # box 폭 / 캔버스 폭 이 이 값 이상이고
WIDE_TEXT_MIN_CHARS = 20  # 글자 수가 이 값 이상이면 폭이 넓고 긴 글
# 본문·노트가 없는 그림만 있는 씬의 분량 (실호출 결과로 조정할 것)
IMAGE_ONLY_TARGET_CHARS = {"intro": 100, "body": 60, "outro": 100}
IMAGE_TEMPLATE = "image_focus"
SLIDE_IMAGE_TEMPLATE = "slide_image"  # 원본 슬라이드 그림 (표·도형이 많아 다시 그리기 어려운 슬라이드, pipeline.import_ 가 그림을 만든다)
# section_title 씬 (표지, title_only 구분 슬라이드). 렌더러의 어두운 템플릿이며 항목이 없다.
DIVIDER_TEMPLATE = "section_title"
COVER_TITLE_MAX_CHARS = 30  # 표지 title 이 이보다 길면 옛 동작(첫 본문 씬 source_text 에 합침)
SECTION_TITLE_TARGET_CHARS = {"first": 100, "other": 60}
# 원문(노트)이 없는 구분 씬 (표지 제외): 제목 하나로 두 문장을 채우다 내용을 지어내지 않게 한 문장 분량 (PR #66 "남은 과업")
SECTION_TITLE_EMPTY_TARGET_CHARS = 35  # 분량: 첫 씬이면 first, 아니면 other (실호출 결과로 조정할 값)
SECTION_TITLE_SKIP_CODES = ("no_text", "greeting_only", "trailing_divider_skipped", "cover_only")
COVER_THEME = PALETTE_IDS[0]  # 표지 씬의 팔레트 (burgundy)
CANVAS = (1920, 1080)

# 템플릿 선택 (결정적 규칙, LLM 없음).
# 우선순위: image_focus > steps(번호/화살표/제목) > checklist > definition > big_statement > cards > title_bullets
# 새 템플릿(checklist, definition, big_statement)은 "자르지 않고 자격을 따진다": 원문이 템플릿 한도(item_chars) 이하일 때만 고른다.
STEPS_TITLE_KEYWORDS = ("단계", "순서", "과정", "절차")  # 제목에 있으면 steps 후보 (오탐 가능: 교육과정, 과정 소개 등. 이유 코드로 분리 기록)
# 본문에서 버리는 장식 텍스트의 기준 (한 곳). 글자 수가 DECOR_MAX_CHARS 이하이면 장식("1", "›" 등)이다.
# 단, 한글·영문 글자로만 된 DECOR_MAX_CHARS 글자 텍스트는 단어("포장", "UI")로 보고 버리지 않는다.
DECOR_MAX_CHARS = 2
_WORD_RE = re.compile(r"[가-힣A-Za-z]{2}")
ARROW_GLYPHS = frozenset({"›", "»", ">", ">>", "→", "⇒", "➔", "➜", "➡", "▶", "▷", "〉", "》", "->", "=>"})  # steps 신호(arrow_signal)에 쓰는 화살표 장식

CARDS_SHORT_MAX_CHARS = 10  # 줄이지 않은 원문이 이 이하이면 짧은 항목
CARDS_SHORT_MIN_ITEMS = 3
STEPS_MIN_ITEMS, STEPS_MAX_ITEMS = TEMPLATES["steps"].min_items, TEMPLATES["steps"].max_items
CHECKLIST_TITLE_KEYWORDS = ("요약", "정리", "체크", "결론", "핵심")  # 제목에 있으면 checklist 후보 (summary_title)
SWAPPABLE = ("title_bullets", "cards")  # 한 슬라이드에서 나뉜 씬을 번갈아 배정할 때 쓰는 템플릿 (split_alternate)
DARK_FAMILY = frozenset({"section_title", "big_statement"})  # 어두운 전면 배경: 서로 인접하지 않게 (big_statement 가 있는 쌍만 고친다)
CARD_FAMILY = frozenset({"cards", "steps", "checklist"})  # 카드형: RUN_LIMIT 연속 금지
STRONG_REASONS = ("image", "numbered_auto", "numbered_prefix", "arrow_signal", "title_keyword", "summary_title")  # 연속 방지가 바꾸지 않는 근거
RUN_LIMIT = 3  # 같은 템플릿이 이만큼 연달아 나오면 안 된다

# 임시 휴리스틱(PR E 의 code 템플릿이 생기면 대체): 코드로 보이는 문단이 많은 슬라이드는 키워드로 줄이면 뜻이 깨지므로 건너뛴다.
# 샘플 PPT 에 코드 슬라이드가 없어 합성 슬라이드로만 검증했다. 기준값은 보수적으로(오탐보다 미탐을 택함) 잡았다.
CODE_MIN_UNITS = 3  # 코드 단위가 이 개수 이상이고
CODE_MIN_RATIO = 0.5  # 본문 전체 단위 중 비율이 이 이상이면 code_slide

TARGET_CHARS = {"intro": 230, "body": 200, "outro": 230}

# 스타일 (--style). classic 은 기존 8종 그대로. explainer 는 classic 이 고른 템플릿을 아래 표대로 설명형으로 옮긴다.
STYLES = ("classic", "explainer")
EXPLAINER_MAP = {  # classic 템플릿 -> 설명형 후보 (순서대로 시도). 안 맞으면 classic 그대로 + 이유 코드
    "title_bullets": ("explain_lines",),
    "checklist": ("explain_lines",),
    "cards": ("explain_fanout", "explain_lines"),
    "steps": ("explain_flow",),
    "definition": ("explain_lines",),
    "big_statement": ("explain_callout",),
}
EXPLAINER_KEEP = (IMAGE_TEMPLATE, SLIDE_IMAGE_TEMPLATE, "section_title")  # 설명형에 대응하는 것이 없어 그대로 둔다
CALLOUT_BADGES = {"info": "핵심", "warn": "주의"}  # big_statement -> explain_callout 의 강조 라벨 (tone 별)
WARN_SIGNALS = ("주의", "경고")  # 제목에 있거나 보조 접두어가 "주의"로 시작하면 warn
ICON_TEMPLATES = ("explain_lines", "explain_fanout", "explain_flow")  # 항목마다 아이콘을 받는 설명형
COVER_MAX_ELEMENTS = 5  # 표지가 될 수 있는 글 요소 수 (라벨, 제목, 부제 등. 3 에서 5 로 완화, 글자 수 상한 COVER_MAX_CHARS 는 그대로)
COVER_MAX_CHARS = 120
MAX_TITLE_CHARS = 80
LLM_CANDIDATE_LIMIT = 12

# 보조 항목 접두어. 해당 항목이 키워드가 되면 plan.json 에 경고(개수)만 남기고 제외하지는 않는다.
AUX_PREFIXES = ("참고:", "참고)", "※", "예:", "예)", "예시:", "예시)", "주의:", "주:", "Tip:", "Note:", "NOTE:", "cf.")

# 마지막 인사 문장 (짧은 문장만 대상). 해당 문장은 source_text 에서 뺀다.
GREETING_RE = re.compile(r"감사합니다|고맙습니다|질문 ?(있|받)|경청")
GREETING_MAX_CHARS = 30

_LABEL_RE = re.compile(r"^\s*SECTION\s*\d+\s*(?:[·•:\-–—.]\s*(.*))?$", re.IGNORECASE)
_LEADING_NUMBER = re.compile(r"^\d+\s+")
# 번호 목록 접두어: "1." "1)" "①" "Step 1". 구분 기호가 없는 "2026 매출" 같은 숫자는 번호로 보지 않는다.
_NUM_PREFIX = re.compile(r"^\s*(?:\d+\s*[.)]|[①-⑳]|step\s*\d+\s*[.:)]?)\s*", re.IGNORECASE)
_SEG_SPLIT = re.compile(r"[:：(（\[,，;；.。!?！？]")
_PREDICATE_END = ("다", "요", "함", "음", "임", "됨", "죠")
_PARTICLES = ("으로써", "으로", "에서", "에게", "까지", "부터", "보다", "처럼", "마다")
_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9]+)\}\}")
_CODE_PREFIX = ("#include", "#define", "#ifdef", "#ifndef", "#pragma")
_CODE_CALL = re.compile(r"[A-Za-z_]\w*\s*\([^)]*\)\s*[;{]\s*$")  # 함수 호출·정의 모양: name(...) 뒤에 ; 또는 {


class SlidesInputError(ValueError):
    """입력 JSON 이 slides.json 형식이 아님, 또는 변환된 씬이 없음."""


class SectionTitleInvariantError(RuntimeError):
    """section_title 씬이 마지막에 남았다. 변환 규칙의 버그이므로 입력 오류가 아니다."""


class SlidesLimitError(ValueError):
    """LLM 호출 상한 초과. 호출하지 않았다."""


class PicksOut(BaseModel):
    picks: list[int]


# ---------------------------------------------------------------- 텍스트 도구


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def is_decoration(text: str) -> bool:
    """본문에서 버릴 장식 텍스트인가: DECOR_MAX_CHARS 자 이하이되, 한글·영문 단어(2글자)와 한글 한 글자 낱말("둘", "셋")은 장식이 아니다.

    숫자 배지("1"), 기호("→", "·", "①"), 목록 번호로 쓰는 한글 한 글자(가나다…하)는 지금처럼 장식이다.
    """
    t = norm(text)
    word1 = len(t) == 1 and "가" <= t <= "힣" and t not in "가나다라마바사아자차카타파하"
    return len(t) <= DECOR_MAX_CHARS and not _WORD_RE.fullmatch(t) and not word1


def split_aux(text: str) -> tuple[bool, str]:
    """(보조 항목 여부, 접두어를 뗀 나머지)."""
    t = norm(text).replace("：", ":")
    for p in AUX_PREFIXES:
        if t.startswith(p):
            return True, t[len(p) :].strip()
    return False, norm(text)


def label_kind(text: str) -> str | None:
    """번호·소제목 라벨이면 "ordinal"(첫 번째, STEP 02, 01, ①) 또는 "generic"(현 상황, 문제점 등), 아니면 None."""
    t = norm(text)
    if _ORDINAL_LABEL.fullmatch(t):
        return "ordinal"
    return "generic" if re.sub(r"\s+", "", t).rstrip(".:：") in GENERIC_LABELS else None


def is_label_title(text: str) -> bool:
    """제목이 번호·소제목 라벨뿐인가: label_kind 이거나 "01 · 정의", "STEP 02 - 개요"처럼 순서 라벨 + 구분 기호 + 글, "SECTION n · 이름".

    라벨은 항목 앞의 표지이지 중심 개념이 아니므로 explain_fanout 가운데 상자(hub)에 쓰지 않는다.
    """
    t = norm(text)
    if label_kind(t) or _LABEL_RE.match(t):
        return True
    head = re.split(r"\s*[·•|:：]\s*|\s+[-–—]\s+", t, maxsplit=1)[0]
    return head != t and label_kind(head) == "ordinal"


def _kw_clause_end(w: str) -> bool:
    """절이 끝나는 연결 어미로 끝나는 어절 ("그리고", "올리면", "있어야"). 두 글자 낱말(광고, 보고)은 고/며/면으로 끝나도 아니다."""
    if w.endswith("까지만"):  # 조사 "까지"+"만" (연결 어미 "지만"이 아니다)
        return False
    return (w.endswith(_KW_CLAUSE) or (len(w) >= 3 and w.endswith(("고", "며", "면")))
            or w.startswith(("위해", "위하여", "통해", "대해", "따라")))  # fmt: skip


def _kw_adverbial(w: str) -> bool:
    """부사어: 자주 쓰는 부사, "~게", "~으로/로", 조사를 떼면 한 글자인 "~에서/까지/부터"("위에서")."""
    return (w in _KW_ADVERB or (len(w) >= 2 and w.endswith("게")) or w.endswith(("으로", "로"))
            or any(w.endswith(p) and len(w) - len(p) < 2 for p in ("에서", "까지", "부터")))  # fmt: skip


def _kw_noun_like(w: str) -> bool:
    return not (w in _KW_AUX or _kw_clause_end(w) or _kw_adverbial(w) or w.endswith(_KW_PRED)
                or (len(w) <= 3 and w.endswith(_KW_VERB_A))
                or w.endswith(("할", "하는", "한", "을", "를", "하", "되", "있", "없", "않")))  # fmt: skip


def _kw_endings(w: str) -> list[tuple[str, bool, bool]]:
    """끝 어절의 (형태, 명사로 끝나는지, 조사·어미를 뗐는지) 후보. 뗀 형태는 원래 어절의 앞부분(원문의 부분 문자열)이다."""
    out = []
    stem = next((w[: -len(h)] for h in _KW_HA if w.endswith(h) and len(w) - len(h) >= 2), None)
    if stem:
        out.append((stem, True, True))
    if _kw_adverbial(w):  # 부사어("자동으로", "위에서", "반드시")는 명사구 끝이 아니다
        return out or [(w, False, False)]
    c = next((p for p in _KW_CASE if w.endswith(p) and len(w) - len(p) >= 2), None)
    if c and _kw_noun_like(w[: -len(c)]):
        out.append((w[: -len(c)], True, True))
        out.append((w, False, False))  # 조사가 붙은 채로 끝나면 끊긴 조각이다 ("음성까지", "영상이")
        return out
    out.append((w, _kw_noun_like(w), False))
    return out


def is_fragment_keyword(kw: str) -> bool:
    """줄인 키워드가 끊긴 조각인가: 연결 어미·보조 용언·"할"로 끝나거나, 명사+주격·목적격 조사로 끝나거나, 연결 어미 어절로 시작."""
    ws = kw.split()
    if not ws:
        return False
    last = ws[-1]
    dangling = len(ws) > 1 and any(last.endswith(c) and len(last) - len(c) >= 2 and _kw_noun_like(last[: -len(c)]) for c in _KW_CASE)
    return (last in _KW_AUX or _kw_clause_end(last) or last.endswith(("할", "하는")) or dangling
            or (len(ws) > 1 and _kw_clause_end(ws[0])))  # fmt: skip


def noun_phrase_keyword(text: str, limit: int, near: str = "") -> str | None:
    """구두점으로 나눈 조각마다 limit 안의 연속 어절 후보를 만들고 점수가 가장 높은 것 (없으면 None).

    점수: 명사로 끝나면 +3, 아니면 -4. 연결 어미 어절로 시작 -3, 보조 용언으로 시작 -3, 안쪽 연결 어미 어절마다 -2,
    안쪽 보조 용언("있고")마다 -2, 부사어로 시작 -2, 안쪽 부사어마다 -1, 목적어가 뒤에 있는데 주어로 시작 -1, 조사 없는 명사로
    끝나는데 바로 뒤 어절에 조사가 붙음(명사구 중간에서 잘림) -2, 원래 키워드(near)의 마지막 어절과 같은 말로 끝나면 +1.
    같으면 긴 것, 그다음 앞에 있는 것.
    """
    t = norm(text)
    best: tuple[int, int, int, str] | None = None
    for seg in _SEG_SPLIT.split(t):
        words = seg.split()
        for i in range(len(words)):
            for j in range(i, len(words)):
                for last, noun, cut in _kw_endings(words[j]):
                    kw = " ".join([*words[i:j], last])
                    if not 2 <= len(kw) <= limit:
                        continue
                    score = 3 if noun else -4
                    if j > i and _kw_clause_end(words[i]):
                        score -= 3
                    if words[i] in _KW_AUX:
                        score -= 3
                    if j > i and _kw_adverbial(words[i]):
                        score -= 2
                    score -= sum(_kw_adverbial(x) for x in words[i + 1 : j])
                    score -= 2 * sum(_kw_clause_end(x) and not x.endswith(_KW_HA) for x in words[i + 1 : j])
                    score -= 2 * sum(x in _KW_AUX for x in words[i + 1 : j])
                    if near and near.split()[-1].startswith(last):  # 원래 키워드의 마지막 어절과 같은 말로 끝남
                        score += 1
                    subject = len(words[i]) >= 3 and words[i].endswith(("이", "가", "은", "는")) and _kw_noun_like(words[i][:-1])
                    if j > i and subject and any(x.endswith(("을", "를")) for x in words[i + 1 : j + 1]):
                        score -= 1
                    nxt = words[j + 1] if j + 1 < len(words) else ""
                    if noun and not cut and any(nxt.endswith(c) and len(nxt) - len(c) >= 2 and _kw_noun_like(nxt[: -len(c)]) for c in _KW_CASE):
                        score -= 2  # 다음 어절이 명사+조사: 명사구 중간에서 잘림
                    cand = (score, len(kw), -i, kw)
                    if kw in t and (best is None or cand > best):
                        best = cand
    return best[3] if best and best[0] > 0 else None


def shorten(text: str, limit: int = MAX_BULLET_CHARS) -> tuple[str, str]:
    """(키워드, 방법). 키워드는 항상 정규화한 원문의 연속 부분 문자열이다.

    방법: as_is | before_punct | tail_window | hard_cut | noun_phrase
    줄인 결과가 끊긴 조각(is_fragment_keyword)이면 명사로 끝나는 어절 후보로 다시 고른다 (noun_phrase_keyword, 없으면 그대로).
    """
    kw, method = _shorten(text, limit)
    if method != "as_is" and is_fragment_keyword(kw):
        alt = noun_phrase_keyword(text, limit, kw)
        if alt and alt != kw:
            return alt, "noun_phrase"
    return kw, method


def _shorten(text: str, limit: int = MAX_BULLET_CHARS) -> tuple[str, str]:
    """(키워드, 방법). 키워드는 항상 정규화한 원문의 연속 부분 문자열이다.

    방법: as_is | before_punct | tail_window | hard_cut
    구두점 앞 조각이 번호·소제목 라벨("첫 번째, …", "STEP 02. …", "현 상황: …")이면 건너뛰고 뒤 조각을 쓴다.
    """
    t = norm(text)
    if len(t) <= limit:
        return t, "as_is"
    pieces = _URL_RE.split(t) if _URL_RE.search(t) else [t]  # URL 은 구두점으로 자르지 않는다 ("https" 만 남지 않게)
    segs = [s.strip() for p in pieces for s in _SEG_SPLIT.split(p) if len(s.strip()) >= 2]
    seg = next((s for s in segs if not label_kind(s)), None)
    if seg is None:
        seg = segs[0] if segs and len(pieces) == 1 else t  # URL 말고 쓸 조각이 없으면 통째로 (아래에서 limit 으로 자른다)
    if len(seg) <= limit:
        return seg, "before_punct"
    words = seg.split(" ")
    if len(words) > 1 and words[-1].endswith(_PREDICATE_END):
        words = words[:-1]
    last = words[-1]
    for p in _PARTICLES:
        if last.endswith(p) and len(last) - len(p) >= 2:
            words[-1] = last[: -len(p)]
            break
    acc: list[str] = []
    for w in reversed(words):
        if len(" ".join([w, *acc])) > limit:
            break
        acc.insert(0, w)
    out = " ".join(acc)
    if len(out) >= 2:
        return out, "tail_window"
    return words[-1][:limit] if len(words[-1]) >= 2 else t[:limit], "hard_cut"


def sentence_phrase(sentence: str) -> tuple[str, str]:
    return shorten(sentence.strip().rstrip(".!?。！？ "))


def strip_greetings(text: str) -> tuple[str, int]:
    """짧은 인사 문장을 뺀 텍스트와 뺀 문장 수."""
    kept, removed = [], 0
    for s in split_sentences(norm(text)):
        if len(s) <= GREETING_MAX_CHARS and GREETING_RE.search(s):
            removed += 1
        else:
            kept.append(s)
    return " ".join(kept), removed


def section_key(name: str) -> str:
    """섹션 이름 정규화 키: 모든 공백 제거 + NFC + 영문 소문자. 구두점은 지우지 않는다."""
    return unicodedata.normalize("NFC", re.sub(r"\s+", "", name)).lower()


def normalize_sections(scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """키가 같은 section 은 그 키가 처음 나온 문자열로 통일한다 (convert_deck 이 전체를 분석한 뒤 한 번 호출).

    표지 씬은 제외한다. 직접 쓴 입력 JSON(script_gen, lecture)에는 적용하지 않는다. 바뀐 씬 수는 슬라이드 결과의 section_merged 에 센다.
    """
    shown: dict[str, str] = {}
    for sc, (oc, _) in zip(scenes, owner, strict=True):
        if oc.cover:  # 표지는 자기 제목이 section 이며 정규화 대상이 아니다
            continue
        name = shown.setdefault(section_key(sc["section"]), sc["section"])
        if name != sc["section"]:
            sc["section"] = name
            oc.section_merged += 1


def pick_even(n_pool: int, need: int) -> list[int]:
    if n_pool <= need:
        return list(range(n_pool))
    if need == 1:
        return [0]
    return [round(i * (n_pool - 1) / (need - 1)) for i in range(need)]


def _cluster(values: list[float], tol: float) -> list[int]:
    """값마다 군집 번호를 돌려준다 (정렬 기준 간격이 tol 을 넘으면 새 군집)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ids = [0] * len(values)
    cid = 0
    for k, i in enumerate(order):
        if k and values[i] - values[order[k - 1]] > tol:
            cid += 1
        ids[i] = cid
    return ids


# ---------------------------------------------------------------- 프롬프트, LLM 후보 고르기


def _load_sections() -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in PROMPT_PATH.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"<!-- (\S+) -->", line.strip())
        if m:
            current = m.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _fill(template: str, values: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def build_prompts(title: str, phrases: list[str], need: int) -> tuple[str, str]:
    sec = _load_sections()
    vals = {
        "NEED": str(need),
        "COUNT": str(len(phrases)),
        "TITLE": title,
        "CANDIDATES": "\n".join(f"{i}. {p}" for i, p in enumerate(phrases, start=1)),
    }
    return "\n\n".join([sec["system"], _fill(sec["rules"], vals)]), _fill(sec["user"], vals)


class Chooser:
    """후보 어구에서 need 개를 고른다. 규칙(고르게 간격)이 기본, LLM 이 있으면 번호만 고른다.

    후보가 need 개 이하면 고를 것이 없으므로 호출하지 않는다 (eligible 로 세지 않는다).
    dry=True 이면 호출 없이 eligible 만 센다 (호출 상한 검사용).
    """

    def __init__(self, llm: LLMProvider | None = None, dry: bool = False) -> None:
        self.llm, self.dry = llm, dry
        self.eligible = 0
        self.calls = 0

    def choose(self, title: str, phrases: list[str], need: int) -> tuple[list[int], str]:
        rule = pick_even(len(phrases), need)
        if len(phrases) <= need:
            return rule, "rule"
        self.eligible += 1
        if self.llm is None or self.dry:
            return rule, "rule"
        cands = phrases[:LLM_CANDIDATE_LIMIT]
        system, user = build_prompts(title, cands, need)
        self.calls += 1
        try:
            picks = self.llm.generate_json(system, user, PicksOut).picks
        except LLMResponseError:
            return rule, "llm_fallback"
        idx = [p - 1 for p in picks]
        if len(idx) != need or len(set(idx)) != need or any(not 0 <= i < len(cands) for i in idx):
            return rule, "llm_fallback"
        return sorted(idx), "llm"


# ---------------------------------------------------------------- 슬라이드 분석


@dataclass
class Item:
    kw_source: str  # 키워드를 뽑을 원문
    parts: list[str]  # source_text 에 들어갈 원문 조각 (요소·문단 단위, 서로 이어 붙이지 않고 따로 검사한다)
    origin: str = "bullet"  # bullet | para | column | row | prose  (항목이 나온 배치. 템플릿 선택에 쓴다)
    auto_num: bool = False  # PPT 자동 번호 글머리
    num_label: bool = False  # 앞에 순서 라벨("첫 번째", "STEP 02")이 따로 붙어 있었다 (steps 번호 신호)
    label_head: bool = False  # 라벨 대신 바로 뒤 글을 제목(kw_source)으로 썼다 (label_as_item_head)
    heading_box: bool = False  # 소제목 + 바로 아래 내용 상자를 한 항목으로 묶었다 (heading_box_merged)
    joined: bool = False  # 좌우 비교 행: kw_source 가 "왼쪽 | 오른쪽" (요소 둘을 이은 글이라 원문 목록에 따로 더한다)

    @property
    def detail(self) -> str:
        return " ".join(self.parts)


@dataclass
class Cand:
    """씬이 쓸 수 있는 템플릿 하나와 그 템플릿으로 만든 키워드 (연속 방지가 이 목록 안에서만 바꾼다)."""

    template: str
    bullets: list[str]
    shortened: list[dict] = field(default_factory=list)  # {bullet, from_chars, to_chars, method} (scene 번호 없음)
    extra: dict = field(default_factory=dict)  # 설명형 추가 필드 (hub, marks, badge, tone). classic 은 비어 있다
    trimmed: bool = False  # 설명형: 원문이 한도에 안 맞아 classic 이 줄인 키워드로 만든 후보 (explainer_adjust: shorten_to_fit)


@dataclass
class SceneMeta:
    """씬마다 템플릿 선택 기록. cands 는 허용 가능한 템플릿(우선순위순), 현재 템플릿도 들어 있다."""

    cands: list[Cand]
    strong: bool = False  # 강한 신호(번호/화살표/제목 steps, 요약 checklist)로 정한 씬은 연속 방지가 바꾸지 않는다
    rejects: list[str] = field(default_factory=list)  # 신호는 있으나 자격 미달인 사유 코드 (본문 없음)
    last_cand: Cand | None = None  # 마지막 씬이 되면 checklist(last_slide_short)로 승격할 후보
    checklist_block: str | None = None  # checklist 자격 미달 사유 (자격이면 None)
    # 설명형(--style explainer)이 쓰는 원문. classic 출력에는 쓰지 않는다
    originals: list[str] = field(default_factory=list)  # 줄이기 전 항목 원문 (문단형은 고른 문장 전체)
    def_line: str | None = None  # definition: "용어: 정의" 원문 한 줄
    term: str | None = None  # definition: 용어
    statement: str | None = None  # big_statement: 문장
    warn: bool = False  # 주의 신호 (제목 또는 보조 접두어)
    prose: bool = False
    ex_cands: list[Cand] = field(default_factory=list)  # 설명형 후보 (연속 방지가 이 안에서만 바꾼다)
    table: tuple[list[str], list[list[str]]] | None = None  # O/X 비교표: (열 이름, 이 씬 행들의 칸 표시) -> explain_table 후보
    table_texts: bool = False  # table 의 칸이 표시가 아니라 글 (글 칸 표 -> explain_table texts)


@dataclass
class Choice:
    template: str
    reason: str
    ordered: bool
    strong: bool
    order: list[str]  # 후보 템플릿 (우선순위순, 첫째가 template)
    rejects: list[str]
    pair: tuple[str, str] | None = None  # definition: (용어, 정의)
    statement: str | None = None  # big_statement: 문장
    last_ok: bool = False  # 제목 키워드는 없지만 checklist 길이 자격은 통과 (마지막 슬라이드가 되면 승격)
    checklist_block: str | None = None


@dataclass
class SlideOutcome:
    index: int
    action: str = "converted"  # converted | skipped | merged_into_intro
    reason: str | None = None
    scenes: list[dict] = field(default_factory=list)  # section,title,bullets,source_text
    reasons: list[str] = field(default_factory=list)  # 씬마다 템플릿 선택 이유 코드 (본문 없음)
    adjust: list[str | None] = field(default_factory=list)  # 씬마다 후처리 조정: swap_run | split_alternate | None
    ordered: bool = False  # 번호·순서 신호가 있는 슬라이드 (후처리가 cards 로 바꾸지 않는다)
    warnings: list[dict] = field(default_factory=list)
    shortened: list[dict] = field(default_factory=list)
    notes_used: bool = False
    cover_text: str = ""
    image: dict | None = None  # 그림 분류 개수 (plan.json 용, 숫자만)
    section_merged: int = 0  # 섹션 이름 정규화로 section 문자열이 바뀐 씬 수 (plan.json 용)
    section_nos: list[int | None] = field(default_factory=list)  # 씬마다 섹션 번호 n (표지는 None). plan.json 용, 이름 없음
    cover: bool = False  # 표지 section_title 씬 (섹션 정규화와 SECTION 번호에서 제외)
    section_deferred: bool = False  # title_only 구분 씬: section 을 다음 씬의 section 으로 채운다 (자기 제목은 section 이 아니다)
    meta: dict[int, SceneMeta] = field(default_factory=dict)  # 씬 순번 -> 템플릿 선택 기록 (없으면 후처리가 바꾸지 않는 씬)
    corpus: list[str] = field(default_factory=list)  # 원문 (정규화). 설명형 글도 이 부분 문자열이어야 한다
    # 설명형 기록 (plan.json 용, 코드와 이름만). 씬마다
    ex_from: list[str | None] = field(default_factory=list)  # classic 이 고른 템플릿
    ex_rejects: list[list[str]] = field(default_factory=list)  # 설명형 후보가 안 맞은 이유 코드
    ex_adjust: list[str | None] = field(default_factory=list)  # 설명형 연속 방지 조정
    icon_source: list[str | None] = field(default_factory=list)  # rule | llm | rule_fallback | None (아이콘 없는 템플릿)
    merged_into: int | None = None  # build_step: 내용이 모두 들어 있는 다음 슬라이드 번호 (plan.json, 슬라이드 시간표용)
    subtitle: str | None = None  # 제목 바로 아래 부제 (subtitle_to_source). 같은 제목 슬라이드를 구분할 때 쓴다

    def skip(self, reason: str, **warn: int) -> "SlideOutcome":
        self.action, self.reason, self.scenes = "skipped", reason, []
        self.reasons, self.adjust, self.meta, self.section_nos = [], [], {}, []
        if warn:
            self.warnings.append({"code": reason, **warn})
        return self


@dataclass
class _Para:
    text: str
    bullet: bool
    level: int
    kind: str | None = None  # 글머리 종류: char | autonum | blip
    font_pt: float | None = None


@dataclass
class _El:
    x: float
    y: float
    paras: list[_Para]
    w: float = 0.0  # box 폭 (px, 캔버스 기준). 모르면 0
    h: float = 0.0  # box 높이 (px). 모르면 0

    @property
    def text(self) -> str:
        return norm(" ".join(p.text for p in self.paras))


def _cover_title_index(paras: list[_Para]) -> int:
    """표지 title 문단: font_pt 가 가장 큰 문단, 크기가 같으면 첫 문단, font_pt 가 None 인 문단은 크기를 아는 문단 뒤."""
    return min(range(len(paras)), key=lambda i: (paras[i].font_pt is None, -(paras[i].font_pt or 0), i))


def _cover_title_span(groups: list[list[_Para]]) -> tuple[int, int]:
    """표지 title 이 되는 문단 구간 (평탄화한 문단 순번 start, end 포함). 요소별 문단 목록을 받는다.

    기준 문단은 _cover_title_index 로 고르고, **같은 요소 안에서 바로 이어지는** 같은 font_pt 문단(크기를 아는 것만)은
    한 제목이 줄바꿈된 것으로 보고 함께 묶는다 ("API" / "이해하기" 가 각각 60pt 인 두 문단).
    다른 요소끼리의 동률은 묶지 않는다 (기존 규칙: 첫 문단).
    """
    flat = [p for g in groups for p in g]
    i = _cover_title_index(flat)
    pt = flat[i].font_pt
    if pt is None:
        return i, i
    lo = hi = i
    base = 0
    for g in groups:
        if base <= i < base + len(g):
            lo, hi = i, i
            while lo > base and flat[lo - 1].font_pt == pt:
                lo -= 1
            while hi < base + len(g) - 1 and flat[hi + 1].font_pt == pt:
                hi += 1
            break
        base += len(g)
    return lo, hi


def _paragraphs(e: dict) -> list[_Para]:
    out = []
    for p in e.get("paragraphs") or []:
        t = norm(p.get("text", ""))
        if t:
            pt = p.get("font_pt")
            out.append(_Para(t, bool(p.get("bullet")), int(p.get("level") or 0), p.get("bullet_kind"),
                             float(pt) if isinstance(pt, (int, float)) and not isinstance(pt, bool) else None))
    if not out and norm(e.get("text", "")):
        out.append(_Para(norm(e["text"]), False, 0))
    return out


def _body_paragraphs(e: dict) -> list[_Para]:
    """본문용 _paragraphs: 한 문단 안의 줄바꿈(Shift+Enter) 중 2줄 이상이 손 글머리("- ", "• ")로 시작하면 줄마다 문단으로 나눈다.

    _paragraphs 는 줄바꿈을 빈칸으로 이어 붙여 "- 가 - 나"가 되므로 맨 앞 기호만 떼어진다. 손 글머리가 없는 줄바꿈은 그대로 잇는다.
    """
    raw = [p for p in e.get("paragraphs") or [] if norm(p.get("text", ""))]
    parsed = _paragraphs(e)
    if len(raw) != len(parsed):  # paragraphs 가 없어 text 로 만든 경우
        return parsed
    out: list[_Para] = []
    for rp, p in zip(raw, parsed, strict=True):
        lines = [norm(ln) for ln in str(rp.get("text", "")).splitlines() if norm(ln)]
        if sum(bool(_MANUAL_BULLET.match(ln)) for ln in lines) >= 2:
            out.extend(_Para(ln, p.bullet, p.level, p.kind, p.font_pt) for ln in lines)
        else:
            out.append(p)
    return out


def _drop_title_duplicates(body: list[_El], titles: list[str]) -> tuple[list[_El], int]:
    """제목과 같거나 제목 앞부분인 문단을 뺀다 (문단 단위). 문단이 모두 빠진 요소는 없앤다. (본문, 뺀 문단 수)."""
    out: list[_El] = []
    removed = 0
    for el in body:
        kept = [p for p in el.paras if not is_title_duplicate(p.text, titles)]
        removed += len(el.paras) - len(kept)
        if kept:
            out.append(_El(el.x, el.y, kept, el.w, el.h) if len(kept) != len(el.paras) else el)
    return out, removed


def is_wide_text(el: _El, canvas_w: float) -> bool:
    """폭이 넓고 긴 글인가: box 폭이 캔버스 폭의 WIDE_TEXT_MIN_WIDTH_RATIO 이상이고 글자 수가 WIDE_TEXT_MIN_CHARS 이상."""
    return canvas_w > 0 and el.w >= canvas_w * WIDE_TEXT_MIN_WIDTH_RATIO and len(el.text) >= WIDE_TEXT_MIN_CHARS


def _label_head(texts: list[str]) -> tuple[str, bool] | None:
    """글 목록의 첫 글이 라벨이고 바로 뒤 글이 라벨이 아니면 (뒤 글, 순서 라벨인지). 아니면 None."""
    if len(texts) < 2:
        return None
    kind = label_kind(texts[0])
    if kind is None or label_kind(texts[1]):
        return None
    return texts[1], kind == "ordinal"


def _merge_label_paras(texts: list[str], origin: str) -> list[Item]:
    """문단 목록에서 라벨만 있는 문단은 바로 뒤 문단과 한 항목으로 묶는다 (키워드는 뒤 문단, 원문 조각은 둘 다)."""
    items: list[Item] = []
    i = 0
    while i < len(texts):
        head = _label_head(texts[i : i + 2])
        if head:
            items.append(Item(head[0], [texts[i], texts[i + 1]], origin, num_label=head[1], label_head=True))
            i += 2
        else:
            items.append(Item(texts[i], [texts[i]], origin))
            i += 1
    return items


def _extract_items(body: list[_El], canvas_w: float = CANVAS[0]) -> tuple[list[Item], list[str], bool, int]:
    """(항목, 항목이 아닌 문장들, 문단형 여부, 열 배치에서 항목을 만들지 않고 extras 로 보낸 폭 넓은 글 수).

    라벨만 있는 글("첫 번째", "STEP 02", "현 상황")은 항목 제목이 되지 않고 바로 뒤 글이 제목이 된다 (_label_head).
    """
    if any(p.bullet for el in body for p in el.paras):
        items: list[Item] = []
        extras: list[str] = []
        for el in body:
            for p in el.paras:
                if p.bullet and p.level == 0 or (p.bullet and not items):
                    items.append(Item(p.text, [p.text], "bullet", p.kind == "autonum"))
                elif p.bullet:
                    items[-1].parts.append(p.text)
                else:
                    extras.append(p.text)
        for it in items:  # 라벨 글머리 아래 하위 글머리가 내용이면 하위 글이 제목이다
            head = _label_head(it.parts)
            if head:
                (it.kw_source, it.num_label), it.label_head = head, True
        return items, extras, False, 0
    if len(body) == 1:
        paras = body[0].paras
        if len(paras) >= 2:
            return _merge_label_paras([p.text for p in paras], "para"), [], False, 0
        text = paras[0].text
        if len(split_sentences(text)) >= 2:
            return [Item(text, [text], "prose")], [], True, 0
        return [Item(text, [text], "para")], [], False, 0
    wide: list[_El] = []
    if len({*_cluster([el.x for el in body], 30)}) >= 3:  # 열 배치 후보: 폭 넓은 글은 열이 아니므로 뺀 나머지로 다시 판단한다
        wide = [el for el in body if is_wide_text(el, canvas_w)]
        if len(wide) == len(body):  # 전부 넓은 글이면 뺄 근거가 없다 (옛 동작)
            wide = []
    narrow = [el for el in body if all(el is not w for w in wide)]
    xs = _cluster([el.x for el in narrow], 30)
    if len(set(xs)) >= 3:
        xs = _merge_overlapping_columns(narrow, xs)  # 가운데 정렬 카드 제목과 왼쪽 정렬 내용이 서로 다른 열로 갈리지 않게
    if len(set(xs)) >= 3:
        left = [el for el, c in zip(narrow, xs, strict=True) if c == xs[min(range(len(narrow)), key=lambda i: narrow[i].x)]]
        if len(left) >= 2 and all(label_kind(el.text) == "ordinal" for el in left):  # 맨 왼쪽 열이 "STEP 1, 2, 3": 행 배치 표
            xs = [0] * len(xs)  # 아래 행 배치로 읽는다 (행마다 라벨 오른쪽 글이 제목, _label_head)
    if len(set(xs)) >= 3:  # 카드(열) 배치: 열마다 항목 하나, 첫 줄이 제목
        cols: dict[int, list[_El]] = {}
        for el, c in zip(narrow, xs, strict=True):
            cols.setdefault(c, []).append(el)
        items = []
        heads: list[tuple[str, bool] | None] = []
        for c in sorted(cols, key=lambda c: min(e.x for e in cols[c])):
            els = sorted(cols[c], key=lambda e: e.y)
            items.append(Item(els[0].text, [e.text for e in els], "column"))
            heads.append(_label_head([p.text for e in els for p in e.paras][:2]))  # 카드 맨 위 라벨 (같은 상자의 다음 문단이나 다음 상자)
        # 순서 라벨("STEP 01")은 늘 뒤 글로 바꾼다. 일반 라벨("현 상황")은 모든 카드 제목이 라벨일 때만 바꾼다
        # (한 카드만 바뀌면 "내용 / 핵심 기능 / 추가 기능"처럼 카드 제목이 어긋난다)
        all_labels = all(h is not None for h in heads)
        for it, head in zip(items, heads, strict=True):
            if head and (head[1] or all_labels):
                (it.kw_source, it.num_label), it.label_head = head, True
        return items, [e.text for e in wide], False, len(wide)
    grid = _two_column_cards(narrow, xs)
    if grid:  # 2열 카드 격자: 칸마다 항목 하나, 제목 글이 키워드 (아니면 아래 행 배치 그대로)
        return grid, [e.text for e in wide], False, len(wide)
    short = _short_cards(narrow, xs)
    if short:  # 열마다 요소 수가 같은 1x2 카드: 열마다 항목 하나 (아니면 아래 행 배치 그대로)
        return short, [e.text for e in wide], False, len(wide)
    ys = _cluster([el.y for el in narrow], 25)  # 행 배치: 행마다 항목 하나, 왼쪽 요소가 제목
    rows: dict[int, list[_El]] = {}
    for el, r in zip(narrow, ys, strict=True):
        rows.setdefault(r, []).append(el)
    items = []
    ordered = [sorted(rows[r], key=lambda e: e.x) for r in sorted(rows, key=lambda r: min(e.y for e in rows[r]))]
    compare = _compare_rows(ordered, narrow, xs, canvas_w)
    if compare:  # 좌우 비교(무료 vs 유료): 행마다 항목 하나, 왼쪽과 오른쪽을 이어 붙여 둘 다 화면에 올린다
        return compare, [e.text for e in wide], False, len(wide)
    i = 0
    while i < len(ordered):
        els = ordered[i]
        if i + 1 < len(ordered) and _is_heading_over_box(els, ordered[i + 1]):  # 소제목 + 내용 상자 -> 한 항목
            head_el, box = els[0], ordered[i + 1][0]
            first = _SEG_SPLIT.split(head_el.text)[0].strip()
            ordinal = label_kind(first) == "ordinal"
            kw = head_el.text[len(first) :].lstrip(" .:：,，") if ordinal else head_el.text  # "첫 번째. 필요한 도구" -> "필요한 도구"
            items.append(Item(kw or head_el.text, [head_el.text, *(p.text for p in box.paras)], "row",
                              num_label=ordinal, heading_box=True))
            i += 2
            continue
        # 여러 문단 상자는 첫 문단만 제목 후보 (문단을 이어 붙이면 두 문단에 걸친 키워드가 생긴다)
        heads = [h for h in (_LEADING_NUMBER.sub("", e.paras[0].text if len(e.paras) > 1 else e.text) for e in els) if h]
        head = heads[0] if heads else els[0].text
        label = _label_head(heads)  # 왼쪽 요소가 라벨("STEP 02")이면 그 오른쪽 요소가 제목
        items.append(Item(label[0] if label else head, [e.text for e in els], "row", num_label=bool(label and label[1]),
                          label_head=bool(label)))
        i += 1
    return items, [e.text for e in wide], False, len(wide)


def _short_cards(narrow: list[_El], xs: list[int]) -> list[Item] | None:
    """열마다 요소 수가 같은 1x2 카드(열당 2~3줄)이면 왼쪽 카드, 오른쪽 카드 순서의 항목, 아니면 None.

    카드 = (맨 위 "#" 라벨) + 제목 한 줄 + 설명 한 줄 이상. _two_column_cards 와 같은 수준으로 모두 지킬 때만 카드로 읽는다:
    열은 정확히 2개, 두 열의 요소 수가 같고 2~SHORT_CARD_MAX_LINES 개, 같은 순번 요소는 y 가 비슷하고 (행 정렬), 한 열은 같은 x,
    모든 요소는 한 문단·글머리 아님, 라벨("#"로 시작)은 두 열 모두 있거나 모두 없고 라벨은 제목이 되지 않는다,
    제목은 라벨(label_kind)이 아니고 제목 글자가 설명 글자보다 CARD_TITLE_FONT_RATIO 배 이상, 제목 아래 끝과 설명 위 끝(설명 줄끼리도)의
    간격이 HEADING_BOX_MAX_GAP 이내. 글자 크기나 높이를 모르면 카드로 보지 않는다.
    """
    if len(set(xs)) != 2 or len(narrow) % 2 or not 2 <= len(narrow) // 2 <= SHORT_CARD_MAX_LINES:
        return None
    by_col: dict[int, list[_El]] = {}
    for el, c in zip(narrow, xs, strict=True):
        by_col.setdefault(c, []).append(el)
    cols = [sorted(v, key=lambda e: e.y) for v in sorted(by_col.values(), key=lambda v: min(e.x for e in v))]
    if len(cols) != 2 or len(cols[0]) != len(cols[1]):
        return None
    if any(max(e.x for e in col) - min(e.x for e in col) > 30 for col in cols):
        return None
    if any(abs(a.y - b.y) > 25 for a, b in zip(*cols, strict=True)):
        return None
    if any(len(e.paras) != 1 or e.paras[0].bullet or e.w <= 0 or e.h <= 0 or e.paras[0].font_pt is None for col in cols for e in col):
        return None
    labeled = [col[0].text.startswith("#") for col in cols]
    if labeled[0] != labeled[1]:
        return None
    items: list[Item] = []
    for col in cols:
        rest = col[1:] if labeled[0] else col
        if len(rest) < 2:
            return None
        title, desc = rest[0], rest[1:]
        if label_kind(title.text) or title.text.startswith("#") or any(d.text.startswith("#") for d in desc):
            return None
        if title.paras[0].font_pt < max(d.paras[0].font_pt for d in desc) * CARD_TITLE_FONT_RATIO:
            return None
        prev = title
        for d in desc:
            if abs(prev.x - d.x) > 30 or not 0 <= d.y - (prev.y + prev.h) <= HEADING_BOX_MAX_GAP:
                return None
            prev = d
        items.append(Item(title.text, [e.text for e in col], "column", label_head=labeled[0]))
    return items


def _compare_rows(ordered: list[list[_El]], narrow: list[_El], xs: list[int], canvas_w: float) -> list[Item] | None:
    """좌우 비교 행 배치(무료 vs 유료 등)이면 행마다 "왼쪽 | 오른쪽" 항목, 아니면 None (기존 행 배치).

    조건: 열 2개, 행 COMPARE_ROW_MIN_ROWS 개 이상, 모든 행이 요소 둘, 모든 요소가 한 문단·글머리 아님·글자 있음, 왼쪽이 라벨(STEP 1 등)이 아님,
    행마다 좌우 폭의 작은 쪽/큰 쪽이 COMPARE_ROW_WIDTH_RATIO 이상이고 둘 다 캔버스 폭의 COMPARE_ROW_MIN_WIDTH_RATIO 이상
    (이름|값 행, "STEP 1 | 제목" 행은 한쪽이 좁아 여기서 빠진다), 행 간격이 고르다(COMPARE_ROW_PITCH_TOL: 제목/설명 카드 격자 제외). 크기를 모르면 None.
    """
    if len(set(xs)) != 2 or len(ordered) < COMPARE_ROW_MIN_ROWS or any(len(r) != 2 for r in ordered) or canvas_w <= 0:
        return None
    tops = [min(e.y for e in r) for r in ordered]
    pitch = [b - a for a, b in zip(tops, tops[1:], strict=False)]
    if max(pitch) - min(pitch) > COMPARE_ROW_PITCH_TOL:  # 제목/설명 줄이 번갈아 나오는 카드 격자는 간격이 번갈아 달라진다
        return None
    items: list[Item] = []
    for left, right in ordered:
        if any(len(e.paras) != 1 or e.paras[0].bullet or e.w <= 0 for e in (left, right)) or label_kind(left.text):
            return None
        if min(left.w, right.w) < canvas_w * COMPARE_ROW_MIN_WIDTH_RATIO or min(left.w, right.w) / max(left.w, right.w) < COMPARE_ROW_WIDTH_RATIO:
            return None
        items.append(Item(f"{norm(left.text)}{COMPARE_SEP}{norm(right.text)}", [left.text, right.text], "row", joined=True))
    return items


def _is_url_slide(body: list[_El]) -> bool:
    """본문이 출처(URL) 목록인가: URL 이 든 요소가 절반 이상이고 URL 글자가 본문 글자의 URL_SLIDE_MIN_RATIO 이상."""
    total = sum(len(p.text) for e in body for p in e.paras)
    if not body or total == 0:
        return False
    url_els = sum(1 for e in body if _URL_RE.search(e.text))
    url_chars = sum(len(m.group()) for e in body for m in _URL_RE.finditer(e.text))
    return url_els * 2 >= len(body) and url_chars >= total * URL_SLIDE_MIN_RATIO


def _two_column_cards(narrow: list[_El], xs: list[int]) -> list[Item] | None:
    """2열 카드 격자(2x2, Nx2)이면 읽는 순서(왼쪽 카드, 오른쪽 카드, 다음 줄...)의 카드 항목, 아니면 None.

    카드 = 제목 한 문단 + 바로 아래 설명 상자. 아래 조건을 모두 지킬 때만 카드로 읽고, 하나라도 어긋나면 None (행 배치로 읽는다):
    열은 정확히 2개, 행(y 군집)은 짝수 4개 이상이고 행마다 칸이 열마다 하나씩 (2열 표·좌우 비교는 이 줄에서 빠진다),
    위 행(제목)과 아래 행(설명)이 짝으로 이어지며 모든 칸이 한 열 안에서 같은 x 로 정렬,
    제목은 한 문단·글머리 아님·라벨 아님, 제목 글자가 같은 칸의 설명 글자보다 CARD_TITLE_FONT_RATIO 배 이상,
    제목 아래 끝과 설명 위 끝의 간격이 HEADING_BOX_MAX_GAP 이내. 글자 크기나 높이를 모르면 카드로 보지 않는다.
    """
    if len(narrow) < 8 or len(set(xs)) != 2:
        return None
    ys = _cluster([el.y for el in narrow], 25)
    rows: dict[int, list[_El]] = {}
    for el, r in zip(narrow, ys, strict=True):
        rows.setdefault(r, []).append(el)
    ordered = [sorted(rows[r], key=lambda e: e.x) for r in sorted(rows, key=lambda r: min(e.y for e in rows[r]))]
    if len(ordered) < 4 or len(ordered) % 2 or any(len(r) != 2 for r in ordered):
        return None
    items: list[Item] = []
    for upper, lower in zip(ordered[0::2], ordered[1::2], strict=True):
        for head, box in zip(upper, lower, strict=True):
            if (len(head.paras) != 1 or head.paras[0].bullet or any(p.bullet for p in box.paras)
                    or label_kind(head.text) or head.h <= 0 or head.w <= 0 or box.w <= 0):
                return None
            h_pt, b_pts = head.paras[0].font_pt, [p.font_pt for p in box.paras]
            if h_pt is None or not b_pts or any(pt is None for pt in b_pts) or h_pt < max(b_pts) * CARD_TITLE_FONT_RATIO:
                return None
            if abs(head.x - box.x) > 30 or not 0 <= box.y - (head.y + head.h) <= HEADING_BOX_MAX_GAP:
                return None
    for col in range(2):  # 한 열의 칸은 모두 같은 x
        xs_col = [r[col].x for r in ordered]
        if max(xs_col) - min(xs_col) > 30:
            return None
    for upper, lower in zip(ordered[0::2], ordered[1::2], strict=True):
        for head, box in zip(upper, lower, strict=True):
            items.append(Item(head.text, [head.text, *(p.text for p in box.paras)], "column"))
    return items


def _subtitle(title_el: dict, title_para: _Para, body: list[_El]) -> _El | None:
    """제목 바로 아래의 부제 한 줄 (예: "영상 제작의 복잡함을 간결하게"). 아니면 None.

    조건: 본문 맨 위 요소가 글머리 없는 한 문단, SUBTITLE_MAX_CHARS 이하, 제목 아래 끝과의 간격 SUBTITLE_MAX_GAP 이내,
    글자 크기가 제목의 SUBTITLE_FONT_RATIO 배 이하, 같은 줄(세로 범위가 겹침)에 다른 요소가 없음, 그리고 부제를 빼도 본문 요소가 SUBTITLE_MIN_REST 개 이상 남는다
    (본문이 문단 하나뿐인 슬라이드의 내용을 부제로 빼지 않게). 크기나 위치를 모르면 None.
    """
    box = title_el.get("box") or []
    if len(body) < SUBTITLE_MIN_REST + 1 or len(box) < 4 or title_para.font_pt is None:
        return None
    top = min(body, key=lambda el: (el.y, el.x))
    if len(top.paras) != 1 or top.paras[0].bullet or top.paras[0].font_pt is None or len(top.text) > SUBTITLE_MAX_CHARS:
        return None
    gap = top.y - (box[1] + box[3])
    if not 0 <= gap <= SUBTITLE_MAX_GAP or top.paras[0].font_pt > title_para.font_pt * SUBTITLE_FONT_RATIO:
        return None
    if top.h <= 0 or any(el is not top and el.y < top.y + top.h and el.y + max(el.h, 1) > top.y for el in body):
        return None  # 같은 줄에 다른 요소가 있으면 부제가 아니라 표·행 배치의 첫 줄이다 ("7 응용 | 사용자가 쓰는 서비스")
    return top


def _merge_overlapping_columns(els: list[_El], ids: list[int]) -> list[int]:
    """왼쪽 x 로 나눈 열 중, 요소끼리 가로로 많이 겹치는 열(겹친 폭이 좁은 쪽 폭의 COLUMN_OVERLAP_RATIO 이상)을 한 열로 합친다.

    예: 가운데 정렬 제목 "현 상황"(x 220, 폭 247)과 그 아래 왼쪽 정렬 목록(x 105, 폭 551)은 같은 카드다. 폭을 모르는 요소는 합치지 않는다.
    다른 열 두 개 이상과 겹치는 요소(여러 열에 걸친 넓은 글)는 합치는 근거로 쓰지 않는다 (열 전체가 하나로 이어지지 않게).
    """

    def overlaps(a: _El, b: _El) -> bool:
        if a.w <= 0 or b.w <= 0 or a.h <= 0 or b.h <= 0:
            return False
        upper, lower = (a, b) if a.y <= b.y else (b, a)
        if lower.y - (upper.y + upper.h) > COLUMN_MAX_GAP:  # 위아래로 붙어 있어야 같은 카드
            return False
        return min(a.x + a.w, b.x + b.w) - max(a.x, b.x) >= min(a.w, b.w) * COLUMN_OVERLAP_RATIO

    touched = [{ids[j] for j, b in enumerate(els) if ids[j] != ids[i] and overlaps(a, b)} for i, a in enumerate(els)]
    parent = {c: c for c in set(ids)}

    def find(c: int) -> int:
        while parent[c] != c:
            c = parent[c]
        return c

    for i, a in enumerate(els):
        for j in range(i + 1, len(els)):
            if ids[i] != ids[j] and len(touched[i]) == 1 and len(touched[j]) == 1 and overlaps(a, els[j]):
                parent[find(ids[i])] = find(ids[j])
    return [find(c) for c in ids]


def _is_heading_over_box(upper: list[_El], lower: list[_El]) -> bool:
    """위 행이 소제목 한 줄이고 아래 행이 바로 밑의 내용 상자인가 (행마다 요소 1개).

    조건: 위 요소는 한 문단, 아래 요소와 가로로 겹치고, 세로 간격 HEADING_BOX_MAX_GAP 이내,
    위 글자 크기가 아래 상자의 가장 큰 글자보다 HEADING_BOX_FONT_RATIO 배 이상. 크기나 높이를 모르면 묶지 않는다.
    """
    if len(upper) != 1 or len(lower) != 1:
        return False
    a, b = upper[0], lower[0]
    if len(a.paras) != 1 or a.paras[0].bullet or a.h <= 0 or a.w <= 0 or b.w <= 0:
        return False
    a_pt, b_pts = a.paras[0].font_pt, [p.font_pt for p in b.paras]
    if a_pt is None or not b_pts or any(pt is None for pt in b_pts):
        return False
    gap = b.y - (a.y + a.h)
    overlap = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    return -HEADING_BOX_MAX_GAP <= gap <= HEADING_BOX_MAX_GAP and overlap > 0 and a_pt >= max(b_pts) * HEADING_BOX_FONT_RATIO


@dataclass
class PictureReport:
    """슬라이드 그림 분류 결과. 개수만 plan.json 에 남는다."""

    total: int = 0
    unsupported: int = 0  # 허용 형식(png/jpg/jpeg/gif/webp) 밖: emf, wmf, bmp, tiff, svg ...
    missing: int = 0  # 파일이 없거나 크기 정보가 없음
    logo: int = 0  # 같은 바이트가 IMAGE_LOGO_MIN_SLIDES 장 이상에 반복
    small_side: int = 0
    small_area: int = 0
    icon: int = 0  # 작고 정사각형에 가까운 아이콘 그림 (IMAGE_ICON_*)
    candidates: list[dict] = field(default_factory=list)  # 쓸 만한 그림: path, area, pixels, order

    @property
    def not_usable(self) -> int:
        return self.missing + self.logo + self.small_side + self.small_area + self.icon

    @property
    def chosen(self) -> dict | None:
        if not self.candidates:
            return None
        return max(self.candidates, key=lambda c: (c["area"], c["pixels"], -c["order"]))

    def counts(self) -> dict:
        return {
            "pictures": self.total,
            "usable": len(self.candidates),
            "unsupported_image_format": self.unsupported,
            "image_file_missing": self.missing,
            "image_repeated_logo": self.logo,
            "image_too_small_side": self.small_side,
            "image_too_small_area": self.small_area,
            **({"image_icon_like": self.icon} if self.icon else {}),  # 아이콘이 없으면 키를 쓰지 않는다 (기존 plan.json 바이트 유지)
        }


def table_items(elements: list[dict]) -> tuple[list[Item], str] | None:
    """2열 짧은 표 하나 -> (줄마다 항목, 열 이름 문장). 조건에 맞지 않으면 None (건너뛰기).

    항목 키워드 원문은 "이름 · 값", source_text 조각은 "이름: 값" (대본에는 항상 줄 전체가 남는다).
    한 줄이라도 "이름 · 값"이 MAX_BULLET_CHARS 를 넘으면 표 전체를 "이름"만 화면에 쓴다
    (줄이기가 쉼표에서 잘라 "개선 · 정민서"처럼 값 일부만 보이는 것을 막는다. 값은 대본으로 말한다).
    """
    tables = [e for e in elements if e.get("type") == "table"]
    if len(tables) != 1:
        return None
    rows = [[norm(str(c or "")) for c in r] for r in tables[0].get("rows") or []]
    header, body = (rows[0], rows[1:]) if rows else ([], [])
    if not TABLE_ITEM_MIN_ROWS <= len(body) <= TABLE_ITEM_MAX_ROWS:
        return None
    if any(len(r) != TABLE_ITEM_COLS or not all(r) or any(len(c) > TABLE_ITEM_MAX_CELL_CHARS for c in r) for r in rows):
        return None
    joined = all(len(f"{k} · {v}") <= MAX_BULLET_CHARS for k, v in body)
    items = [Item(f"{k} · {v}" if joined else k, [f"{k}: {v}."], origin="row") for k, v in body]
    return items, f"{' / '.join(header)}."


def compare_mark(cell: str) -> str | None:
    """칸 글 -> "check" | "x" | "none". O/X 표시가 아니면 None."""
    t = norm(cell).lower()
    return next((k for k, vs in COMPARE_MARKS.items() if t in vs), None)


def compare_table(elements: list[dict]) -> tuple[list[Item], str, list[str], list[list[str]]] | None:
    """O/X 비교표 하나 -> (행마다 항목, 열 이름 문장, 열 이름, 칸 표시). 조건에 맞지 않으면 None (건너뛰기).

    항목 키워드 원문은 행 이름, source_text 조각은 "행 이름: 열1 O, 열2 X." (칸 원문 그대로, 빈칸은 "-").
    """
    tables = [e for e in elements if e.get("type") == "table"]
    if len(tables) != 1:
        return None
    rows = [[norm(str(c or "")) for c in r] for r in tables[0].get("rows") or []]
    lim = tb.LIMITS["table"]
    if not rows or not lim["minRows"] <= len(rows) - 1 <= lim["maxRows"]:
        return None
    header, body = rows[0], rows[1:]
    columns = header[1:]
    if not lim["minCols"] <= len(columns) <= lim["maxCols"] or any(len(r) != len(header) for r in body):
        return None
    if not all(c and len(c) <= TABLE_ITEM_MAX_CELL_CHARS for c in [*columns, *(r[0] for r in body)]):
        return None
    cells = [[compare_mark(v) for v in r[1:]] for r in body]
    if any(v is None for r in cells for v in r) or all(v == "none" for r in cells for v in r):
        return None
    items = [Item(r[0], [f"{r[0]}: " + ", ".join(f"{c} {v or '-'}" for c, v in zip(columns, r[1:], strict=True)) + "."],
                  origin="row") for r in body]  # fmt: skip
    return items, f"{' / '.join(filter(None, header))}.", columns, cells  # type: ignore[return-value]


def text_table(elements: list[dict]) -> tuple[list[Item], str, list[str], list[list[str]]] | None:
    """글 칸 표 하나 -> (행마다 항목, 열 이름 문장, 열 이름, 칸 글). 조건에 맞지 않으면 None.

    compare_table 과 같은 모양(첫 줄 열 이름, 첫 열 행 이름)이고 칸 값이 O/X 가 아니어도 된다. 화면 한도는 table_text_step 으로 미리 확인한다.
    항목 키워드 원문은 행 이름, source_text 조각은 "행 이름: 열1 값1, 열2 값2." (빈칸은 "-").
    """
    tables = [e for e in elements if e.get("type") == "table"]
    if len(tables) != 1:
        return None
    rows = [[norm(str(c or "")) for c in r] for r in tables[0].get("rows") or []]
    if len(rows) < 2 or any(len(r) != len(rows[0]) for r in rows):
        return None
    header, body = rows[0], rows[1:]
    columns, names, texts = header[1:], [r[0] for r in body], [r[1:] for r in body]
    if not all(c and len(c) <= TABLE_ITEM_MAX_CELL_CHARS for c in [*columns, *names]):
        return None
    if not tb.table_text_step(names, columns, texts)["ok"]:
        return None
    items = [Item(r[0], [f"{r[0]}: " + ", ".join(f"{c} {v or '-'}" for c, v in zip(columns, r[1:], strict=True)) + "."],
                  origin="row") for r in body]  # fmt: skip
    return items, f"{' / '.join(filter(None, header))}.", columns, texts


def _file_sha(base_dir: Path | None, path: str) -> str | None:
    if base_dir is None:
        return None
    try:
        return hashlib.sha256(resolve_in(base_dir, {"path": path}).read_bytes()).hexdigest()
    except (ImageRefError, OSError):
        return None


def _transparent_corners(base_dir: Path | None, path: str) -> bool:
    """그림 네 모서리가 모두 완전히 투명한가 (배경 없는 아이콘). 파일을 읽지 못하면 False."""
    if base_dir is None:
        return False
    try:
        with Image.open(resolve_in(base_dir, {"path": path})) as im:
            if "A" not in im.getbands() and "transparency" not in im.info:
                return False
            alpha = im.convert("RGBA").getchannel("A")
    except (ImageRefError, OSError, ValueError):
        return False
    w, h = alpha.size
    return all(alpha.getpixel(xy) == 0 for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)))


def _display_ratio(e: dict, slide_size: dict | None) -> float | None:
    """슬라이드 면적 대비 그림 표시 면적. box(1920x1080 기준)가 없으면 display_size_emu 로 대신한다."""
    ss = slide_size or {}
    cw, ch = (ss.get("canvas") or CANVAS)[:2]
    box = e.get("box")
    if isinstance(box, list) and len(box) == 4:
        return max(box[2], 0) * max(box[3], 0) / (cw * ch)
    disp, w, h = e.get("display_size_emu"), ss.get("width_emu"), ss.get("height_emu")
    if isinstance(disp, list) and len(disp) == 2 and w and h:
        return disp[0] * disp[1] / (w * h)
    return None


def classify_pictures(
    elements: list[dict], *, base_dir: Path | None, repeated: frozenset[str] | set[str], slide_size: dict | None
) -> PictureReport:
    """그림을 쓸 만한 것과 아닌 것으로 나눈다. 사유는 한 그림에 하나만 센다: 형식 -> 파일 -> 로고 -> 짧은 변 -> 면적 -> 아이콘.

    아이콘: 면적 IMAGE_ICON_MAX_AREA 미만, 가로세로 비 IMAGE_ICON_ASPECT 안인 그림 중 배경이 투명하거나 그런 그림이 2장 이상인 것.
    """
    rep = PictureReport()
    icon_like: list[tuple[dict, str]] = []  # (후보, path): 작고 정사각형에 가까운 그림
    for order, e in enumerate(el for el in elements if el.get("type") == "image"):
        rep.total += 1
        path = str(e.get("path") or "")
        if Path(path).suffix[1:].lower() not in ALLOWED_EXTS:
            rep.unsupported += 1
            continue
        digest = _file_sha(base_dir, path)
        px = e.get("pixel_size")
        if digest is None or not (isinstance(px, list) and len(px) == 2 and all(isinstance(v, int) and v > 0 for v in px)):
            rep.missing += 1
            continue
        if digest in repeated:
            rep.logo += 1
            continue
        if min(px) < IMAGE_MIN_SHORT_PX:
            rep.small_side += 1
            continue
        area = _display_ratio(e, slide_size)
        if area is None or area < IMAGE_MIN_AREA_RATIO:
            rep.small_area += 1
            continue
        cand = {"path": path, "area": area, "pixels": px[0] * px[1], "order": order}
        rep.candidates.append(cand)
        if area < IMAGE_ICON_MAX_AREA and IMAGE_ICON_ASPECT[0] <= px[0] / px[1] <= IMAGE_ICON_ASPECT[1]:
            icon_like.append((cand, path))
    icons = [c for c, path in icon_like if len(icon_like) >= 2 or _transparent_corners(base_dir, path)]
    if icons:
        rep.icon = len(icons)
        rep.candidates = [c for c in rep.candidates if all(c is not i for i in icons)]
    return rep


def repeated_hashes(data: dict, base_dir: Path | None) -> set[str]:
    """같은 바이트가 IMAGE_LOGO_MIN_SLIDES 장 이상의 슬라이드에 나오는 그림의 해시 (로고)."""
    seen: dict[str, set[int]] = {}
    for slide in data.get("slides") or []:
        for e in slide.get("elements") or []:
            if e.get("type") == "image":
                digest = _file_sha(base_dir, str(e.get("path") or ""))
                if digest:
                    seen.setdefault(digest, set()).add(int(slide.get("index", 0)))
    return {h for h, slides in seen.items() if len(slides) >= IMAGE_LOGO_MIN_SLIDES}


_DIGITS = re.compile(r"\d+")
_PAGE_SHAPE = re.compile(r"[#\s/\-–—·|]+")  # 숫자만 있는 쪽 번호 꼴: "02", "2 / 10", "- 2 -"


def footer_key(text: str) -> str | None:
    """반복 글 비교 키: 정규화한 글의 숫자열을 #으로 바꾼 것. 후보가 아니면 None.

    후보: 40자 이하이고, 글자(한글·영문)가 2개 이상이거나 숫자와 구분 기호만 있는 쪽 번호 꼴. "SECTION n" 라벨은 제외한다.
    ("85%" 같은 본문 숫자는 글자도 쪽 번호 꼴도 아니라 후보가 아니다.)
    """
    t = norm(text)
    if not t or len(t) > FOOTER_MAX_CHARS or _LABEL_RE.match(t):
        return None
    key = _DIGITS.sub("#", t)
    if _PAGE_SHAPE.fullmatch(key) or len(_LETTER.findall(key)) >= 2:
        return key
    return None


def repeated_footer_indexes(data: dict) -> dict[int, set[int]]:
    """슬라이드 순번(0부터) -> 반복 글로 볼 요소 순번 집합. 같은 키의 글이 거의 같은 위치(x, y 허용 오차)에 FOOTER_MIN_SLIDES 장 이상.

    슬라이드 아래쪽 띠(FOOTER_BAND_TOP_RATIO)에 있는 글만 본다. 반복 글은 본문이 아니므로 analyze_slide 가 글 요소에서 뺀다.
    """
    slides = data.get("slides") or []
    ss = data.get("slide_size") if isinstance(data.get("slide_size"), dict) else {}
    ch = ((ss.get("canvas") or CANVAS)[:2] or CANVAS)[1]
    groups: dict[str, list[list[tuple[int, int, list]]]] = {}  # 키 -> 위치 군집 -> (슬라이드 순번, 요소 순번, box)
    for k, slide in enumerate(slides):
        for i, e in enumerate(slide.get("elements") or []):
            box = e.get("box")
            if e.get("type") != "text" or not (isinstance(box, list) and len(box) == 4):
                continue
            key = footer_key(e.get("text", ""))
            if key is None or box[1] + box[3] / 2 < ch * FOOTER_BAND_TOP_RATIO:
                continue
            clusters = groups.setdefault(key, [])
            for cl in clusters:
                ref = cl[0][2]
                if abs(ref[0] - box[0]) <= FOOTER_POS_TOL_PX and abs(ref[1] - box[1]) <= FOOTER_POS_TOL_PX:
                    cl.append((k, i, box))
                    break
            else:
                clusters.append([(k, i, box)])
    out: dict[int, set[int]] = {}
    for clusters in groups.values():
        for cl in clusters:
            if len({k for k, _, _ in cl}) >= FOOTER_MIN_SLIDES:
                for k, i, _ in cl:
                    out.setdefault(k, set()).add(i)
    return out


def is_title_duplicate(text: str, titles: list[str]) -> bool:
    """문단 글이 제목과 같거나 제목의 앞부분(TITLE_PREFIX_MIN_CHARS 자 이상, 15자로 잘린 키워드 포함)인가."""
    t = norm(text)
    return bool(t) and any(t == ti or (len(t) >= TITLE_PREFIX_MIN_CHARS and ti.startswith(t)) for ti in titles)


def screen_title(title_para: _Para, body: list["_El"]) -> str | None:
    """첫 글 요소가 작은 소제목이고 그 바로 아래에 훨씬 큰 단일 문단이 있으면, 그 문단이 화면에 보이는 제목이다 (본문에 들어 있다).

    기준: 두 글자 크기를 모두 알고 EYEBROW_FONT_RATIO 배 이상 차이, 글머리 없음, 글자 포함. 그 밖에는 None.
    """
    if not body or len(body[0].paras) != 1 or title_para.font_pt is None:
        return None
    cand = body[0].paras[0]
    if cand.bullet or cand.font_pt is None or not _LETTER.search(cand.text):
        return None
    return cand.text if cand.font_pt >= title_para.font_pt * EYEBROW_FONT_RATIO else None


def _has_detail(it: Item) -> bool:
    """항목 제목(kw_source) 말고 설명이 있는가 (글자 2개 이상이나 숫자). 순서 라벨("STEP 01")과 일반 소제목 낱말("현 상황")은 설명으로 치지 않는다."""
    head = norm(it.kw_source)
    for part in it.parts:
        rest = _ORDINAL_LABEL.sub(" ", norm(part).replace(head, " ", 1))
        words = " ".join(w for w in rest.split() if re.sub(r"[.:：·,]", "", w) not in GENERIC_LABELS)
        if len(_LETTER.findall(words)) >= 2 or re.search(r"\d", words):  # 숫자 값("85", "85%")도 설명이다
            return True
    return False


def empty_item_flags(items: list[Item], notes: str) -> list[bool]:
    """항목마다 "원문 설명이 비어 있는가" (empty_items). 카드(열)·행 배치처럼 제목 + 설명 구조인 항목만 본다.

    빈 항목: 제목 말고 설명 글이 없고(_has_detail), 발표자 노트에도 그 항목 낱말이 없다.
    같은 슬라이드에 설명이 있는 항목이 하나도 없으면(짧은 목록) 모두 False 다 (원래 짧은 목록이지 빈 항목이 아니다).
    """
    framed = [it.origin in ("column", "row") for it in items]
    detail = [f and _has_detail(it) for it, f in zip(items, framed, strict=True)]
    if not any(detail):
        return [False] * len(items)
    return [f and not d and not any(w in notes for w in target_words(it.kw_source))
            for it, f, d in zip(items, framed, detail, strict=True)]  # fmt: skip


def split_notes(notes_sents: list[str], groups: list[list[Item]]) -> tuple[list[list[str]], bool]:
    """나뉜 씬마다 노트 문장. (씬별 문장, 옛 동작과 다르게 항목으로 나눴는지).

    문장에 어느 씬의 항목 낱말(그 씬에만 있는 낱말)이 나오면 그 씬으로 보낸다. 순서는 지킨다: 앞 씬으로 돌아가지 않고,
    항목을 언급하지 않는 문장은 바로 앞 문장과 같은 씬이다. 어떤 문장도 항목을 언급하지 않으면 옛 동작(개수로 고르게).
    """
    n, total = len(groups), len(notes_sents)
    even = [notes_sents[gi * total // n : (gi + 1) * total // n] for gi in range(n)]
    if n <= 1 or not notes_sents:
        return even, False
    words = [{w for it in g for w in target_words(_item_base(it))} for g in groups]
    shared = {w for i, ws in enumerate(words) for w in ws if any(w in o for j, o in enumerate(words) if j != i)}
    words = [ws - shared for ws in words]
    out: list[list[str]] = [[] for _ in groups]
    current, hit = 0, False
    for sent in notes_sents:
        later = [g for g in range(current, n) if any(w in sent for w in words[g])]
        if later:
            current, hit = later[0], True
        out[current].append(sent)
    return (out, True) if hit and out != even else (even, False)  # 결과가 옛 동작과 같으면 기록하지 않는다


def balanced_sizes(n: int, limit: int = MAX_ITEMS) -> list[int]:
    """n개를 씬당 limit 개 이하로, 크기가 고르게 나눈다 (큰 묶음이 앞). 5 -> [3, 2], 7 -> [4, 3], 9 -> [3, 3, 3]."""
    groups = -(-n // limit)
    base, extra = divmod(n, groups)
    return [base + 1 if i < extra else base for i in range(groups)]


def code_units(text: str) -> int:
    """문단 하나가 코드로 보이는 정도: 0 이면 일반 문장. 줄바꿈이 사라져 한 문단에 합쳐진 코드는 ';' 개수만큼 센다."""
    t = text.strip()
    if t.count(";") >= 2:
        return t.count(";")
    if t.startswith(_CODE_PREFIX) or t.endswith((";", "{", "}")) or t.startswith("}") or _CODE_CALL.search(t):
        return 1
    return 1 if "{" in t and "}" in t else 0


def looks_like_code(paras: list[_Para]) -> tuple[bool, int, int]:
    """(코드 슬라이드로 볼지, 코드 단위 수, 일반 문단 수)."""
    units = [code_units(p.text) for p in paras]
    code = sum(units)
    other = sum(1 for u in units if u == 0)
    total = code + other
    return code >= CODE_MIN_UNITS and total > 0 and code / total >= CODE_MIN_RATIO, code, other


def strip_number_prefix(text: str) -> tuple[str, bool]:
    """번호 접두어("1." "①" "Step 1")를 뗀다. 뗀 결과가 비면 원문 그대로. (결과, 뗐는지)"""
    rest = _NUM_PREFIX.sub("", text, count=1).strip()
    return (rest, True) if rest and rest != text.strip() else (text, False)


def _legacy_choice(title: str, items: list[Item], prose: bool, arrows: int = 0) -> tuple[str, str, bool]:
    """(템플릿, 이유 코드, 순서형 여부). S2 이전의 규칙(steps > cards > title_bullets). choose_template 이 이 위에 새 템플릿을 얹는다.

    이유 코드: numbered_auto | numbered_prefix | arrow_signal | title_keyword (steps), columns | short_items (cards), default.
    arrow_signal: 카드형(열 배치) 항목이 STEPS_MIN~MAX 개이고 화살표 요소가 항목 수 - 1 개 이상.
    순서형(ordered): 번호·순서 신호가 하나라도 있으면 True. steps 가 되지 못한 순서형은 후처리가 cards 로 바꾸지 않는다.
    """
    n = len(items)
    if prose or n == 0:
        return DEFAULT_TEMPLATE, "default", False
    auto = sum(it.auto_num for it in items) >= 2
    prefix = sum(it.num_label or strip_number_prefix(norm(split_aux(it.kw_source)[1] or it.kw_source))[1] for it in items) >= 2
    keyword = any(k in title for k in STEPS_TITLE_KEYWORDS)
    arrow = STEPS_MIN_ITEMS <= n <= STEPS_MAX_ITEMS and arrows >= n - 1 and all(it.origin == "column" for it in items)
    ordered = auto or prefix or keyword or arrow
    if STEPS_MIN_ITEMS <= n <= STEPS_MAX_ITEMS and ordered:
        reason = "numbered_auto" if auto else "numbered_prefix" if prefix else "arrow_signal" if arrow else "title_keyword"
        return "steps", reason, True
    if ordered:
        return DEFAULT_TEMPLATE, "default", True
    if all(it.origin == "column" for it in items) and n >= 2:
        return "cards", "columns", False
    if (
        CARDS_SHORT_MIN_ITEMS <= n <= TEMPLATES["cards"].max_items
        and all(not split_aux(it.kw_source)[0] and len(norm(it.kw_source)) <= CARDS_SHORT_MAX_CHARS for it in items)
    ):
        return "cards", "short_items", False
    return DEFAULT_TEMPLATE, "default", False


_LETTER = re.compile(r"[가-힣A-Za-z]")


def _item_base(it: Item) -> str:
    """키워드가 될 원문: 보조 접두어를 뗀 정규화 문장."""
    return norm(split_aux(it.kw_source)[1] or it.kw_source)


def _checklist_block(items: list[Item], prose: bool) -> str | None:
    """checklist 자격 미달 사유 코드 (자격이면 None). 원문이 항목 한도 이하여야 한다 (줄이지 않는다)."""
    spec = TEMPLATES["checklist"]
    if prose:
        return "checklist_not_items"
    if not spec.min_items <= len(items) <= spec.max_items:
        return "checklist_item_count"
    if any(len(_item_base(it)) > spec.max_chars(i) for i, it in enumerate(items)):
        return "checklist_item_too_long"
    return None


def _single_plain_item(items: list[Item], extras: int) -> Item | None:
    """본문이 보조 항목이 아닌 한 덩어리(요소 하나, 하위 글머리 없음)이면 그 항목."""
    if len(items) != 1 or extras:
        return None
    it = items[0]
    if it.origin not in ("bullet", "para") or len(it.parts) != 1 or split_aux(it.kw_source)[0]:
        return None
    return it


def _definition_pair(items: list[Item], extras: int) -> tuple[tuple[str, str] | None, str | None]:
    """"용어: 정의" 한 쌍이면 ((용어, 정의), None). 꼴은 맞지만 길이 초과면 (None, 사유 코드). 둘 다 원문의 부분 문자열이다."""
    it = _single_plain_item(items, extras)
    if it is None:
        return None, None
    m = re.match(r"^([^:：]+)[:：]\s*(.+)$", norm(it.kw_source))
    if not m:
        return None, None
    term, definition = m.group(1).strip(), m.group(2).strip()
    if len(term) < 2 or not _LETTER.search(term) or not _LETTER.search(definition) or definition.startswith("//"):
        return None, None  # "10:30 시작", "http://..." 같은 콜론은 용어 정의가 아니다
    spec = TEMPLATES["definition"]
    if len(term) > spec.max_chars(0):
        return None, "definition_term_too_long"
    if len(definition) > spec.max_chars(1):
        return None, "definition_def_too_long"
    return (term, definition), None


def _single_statement(items: list[Item], extras: int) -> tuple[str | None, str | None]:
    """마침표로 끝나는 한 문장이면 (문장, None). 길이 초과면 (None, 사유 코드). 문장은 마침표까지 그대로 쓴다."""
    it = _single_plain_item(items, extras)
    if it is None:
        return None, None
    text = norm(it.kw_source)
    if len(split_sentences(text)) != 1 or not text.endswith((".", "。")):
        return None, None
    if len(text) > TEMPLATES["big_statement"].max_chars(0):
        return None, "statement_too_long"
    return text, None


def choose_template(title: str, items: list[Item], prose: bool, arrows: int = 0, extras: int = 0) -> Choice:
    """그림이 없는 슬라이드용 결정적 규칙. 우선순위: steps > checklist > definition > big_statement > cards > title_bullets.

    이유 코드: numbered_auto | numbered_prefix | arrow_signal | title_keyword (steps), summary_title (checklist),
    term_colon_pair (definition), single_statement (big_statement), columns | short_items (cards), default.
    (checklist 의 last_slide_short 는 마지막 씬이 정해진 뒤 convert_deck 이 승격한다.)
    순서형(ordered): 번호·순서 신호가 하나라도 있으면 True. steps 가 되지 못한 순서형은 새 템플릿도 쓰지 않고 후처리도 바꾸지 않는다.
    order: 이 씬이 쓸 수 있는 템플릿 후보 (우선순위순). 연속 방지는 이 안에서만 바꾼다.
    """
    legacy, legacy_reason, ordered = _legacy_choice(title, items, prose, arrows)
    if legacy == "steps":
        return Choice("steps", legacy_reason, True, True, ["steps"], [])
    rejects: list[str] = []
    hits: list[tuple[str, str]] = []
    pair = statement = None
    block = _checklist_block(items, prose)
    title_hit = any(k in title for k in CHECKLIST_TITLE_KEYWORDS)
    last_ok = False
    if not ordered and items:
        if title_hit and block:
            rejects.append(block)
        elif title_hit:
            hits.append(("checklist", "summary_title"))
        else:
            last_ok = block is None
        if not prose:
            pair, why = _definition_pair(items, extras)
            if pair:
                hits.append(("definition", "term_colon_pair"))
            elif why:
                rejects.append(why)
            statement, why = _single_statement(items, extras)
            if statement:
                hits.append(("big_statement", "single_statement"))
            elif why:
                rejects.append(why)
    template, reason = hits[0] if hits else (legacy, legacy_reason)
    order = [h[0] for h in hits] + [legacy] + ([_other(legacy)] if legacy in SWAPPABLE and not ordered else [])
    order = [t for i, t in enumerate(order) if t not in order[:i]]
    return Choice(template, reason, ordered, template == "checklist", order, rejects, pair, statement,
                  last_ok and template != "checklist", block)


def _group_keywords(group: list[Item], template: str) -> tuple[list[str], list[dict], int]:
    """(키워드, 줄인 기록(scene 번호 없음), 보조 항목 수). 한도는 템플릿·위치별 item_chars 이고 키워드는 항상 원문의 부분 문자열이다."""
    kws: list[str] = []
    short: list[dict] = []
    aux_count = 0
    for it in group:
        is_aux, base = split_aux(it.kw_source)
        base = base or it.kw_source
        numbered = False
        if template == "steps":  # 번호 원이 따로 있으므로 "1." 같은 접두어는 뗀다 (남은 글자는 원문의 부분 문자열)
            base, numbered = strip_number_prefix(base)
        limit = max_item_chars(template, len(kws))
        if it.joined and len(norm(base)) > limit:  # 좌우 비교 행이 한도를 넘으면 예전처럼 왼쪽 글만 줄인다 (이은 글 끝만 남지 않게)
            base = it.parts[0]
        kw, method = shorten(base, limit)
        if is_aux:
            aux_count += 1
            method = "prefix_removed" if method == "as_is" else method
        if numbered and method == "as_is":
            method = "number_prefix_removed"
        kws.append(kw)
        if method != "as_is":
            short.append({"bullet": len(kws) - 1, "from_chars": len(norm(it.kw_source)), "to_chars": len(kw), "method": method})
    return kws, short, aux_count


def _fits(template: str, bullets: list[str]) -> bool:
    """씬 계약(항목 수, 위치별 글자 수)을 지키는가."""
    spec = TEMPLATES[template]
    return spec.min_items <= len(bullets) <= spec.max_items and all(
        len(b) <= spec.max_chars(i) for i, b in enumerate(bullets)
    )


def _scene_meta(choice: Choice, group: list[Item], kws: list[str], prose: bool) -> SceneMeta:
    """씬의 후보 목록. 후보마다 그 템플릿 규칙으로 만든 키워드를 가지며 계약을 지키는 것만 남긴다."""
    cands: list[Cand] = []
    for t in choice.order:
        if t == choice.template:
            cands.append(Cand(t, kws))
        elif t == "definition" and choice.pair:
            cands.append(Cand(t, list(choice.pair)))
        elif t == "big_statement" and choice.statement:
            cands.append(Cand(t, [choice.statement]))
        elif t in ("title_bullets", "cards") and (prose or choice.template in ("title_bullets", "cards")):
            cands.append(Cand(t, kws))  # 같은 키워드를 그대로 쓴다
        elif t in ("title_bullets", "cards"):
            k, sh, _ = _group_keywords(group, t)
            cands.append(Cand(t, k, sh))
    cands = [c for c in cands if _fits(c.template, c.bullets)]
    last = None
    if choice.last_ok and not prose:
        k, sh, _ = _group_keywords(group, "checklist")
        last = Cand("checklist", k, sh)
    return SceneMeta(cands, choice.strong, list(choice.rejects), last, choice.checklist_block)


def analyze_slide(
    slide: dict,
    *,
    is_first: bool,
    chooser: Chooser,
    base_dir: Path | None = None,
    repeated: frozenset[str] | set[str] = frozenset(),
    slide_size: dict | None = None,
    footers: frozenset[int] | set[int] = frozenset(),
    text_tables: bool = False,
) -> SlideOutcome:
    """text_tables: 글 칸 표(text_table)를 표 화면 후보로 받는다 (설명형만. classic 은 꺼서 결과를 바꾸지 않는다)."""
    out = SlideOutcome(index=int(slide["index"]))
    stats = slide.get("stats") or {}
    elements = slide.get("elements") or []
    empty_shapes = int(stats.get("empty_shape_count", 0))
    tables = sum(1 for e in elements if e.get("type") == "table") or int(stats.get("table_count", 0))
    images = sum(1 for e in elements if e.get("type") == "image") or int(stats.get("image_count", 0))
    if empty_shapes >= SKIP_EMPTY_SHAPE_THRESHOLD:
        if _slide_image_ok(slide, base_dir):  # 원본 슬라이드 그림이 있으면 건너뛰지 않고 그림 씬으로
            out.warnings.append({"code": "slide_image_shapes", "count": 1})
            return _slide_image_scene(out, slide, base_dir=base_dir, footers=footers)
        return out.skip("complex_shapes", empty_shape_count=empty_shapes, threshold=SKIP_EMPTY_SHAPE_THRESHOLD)
    from_table = table_items(elements) if tables else None
    compare = compare_table(elements) if tables and from_table is None else None
    texts_table = False
    if text_tables and tables and from_table is None and compare is None:  # O/X 가 아닌 글 칸 표 (설명형만)
        compare = text_table(elements)
        texts_table = compare is not None
    if tables and from_table is None and compare is None:
        if _slide_image_ok(slide, base_dir):
            out.warnings.append({"code": "slide_image_table", "count": 1})
            return _slide_image_scene(out, slide, base_dir=base_dir, footers=footers)
        return out.skip("table_slide")
    if compare:  # 행 이름이 항목이다 (2열 짧은 표와 같은 경로)
        from_table = compare[0], compare[1]

    texts = sorted(
        (e for i, e in enumerate(elements) if i not in footers and e.get("type") == "text" and norm(e.get("text", ""))),
        key=lambda e: (e["box"][1], e["box"][0]),
    )
    if footers:  # 덱 전체에서 반복되는 푸터·쪽 번호는 본문도 표지 글도 아니다 (개수만 남긴다)
        out.warnings.append({"code": "repeated_footer", "count": len(footers)})
    label_name: str | None = None
    rest = []
    for e in texts:
        m = _LABEL_RE.match(norm(e["text"])) if label_name is None else None
        if m and len(_paragraphs(e)) == 1:
            label_name = (m.group(1) or "").strip()
        else:
            rest.append(e)

    # 표지: 첫 슬라이드, 글머리 없고 짧은 텍스트 1~5개 (합계 120자 이내) -> section_title 씬 (label 없음, 그림은 쓰지 않는다).
    # title 이 너무 길면 옛 동작: 씬을 만들지 않고 텍스트를 첫 본문 씬의 source_text 앞에 합친다 (merged_into_intro)
    all_paras = [p for e in rest for p in _paragraphs(e)]
    if (
        is_first
        and 1 <= len(rest) <= COVER_MAX_ELEMENTS
        and not any(p.bullet for p in all_paras)
        and sum(len(p.text) for p in all_paras) <= COVER_MAX_CHARS
    ):
        if images:  # 표지는 그림을 무시한다 (표지 그림은 쓰지 않고 개수만 남김)
            out.warnings.append({"code": "cover_image_ignored", "count": images})
        t_lo, t_hi = _cover_title_span([_paragraphs(e) for e in rest])
        title = " ".join(p.text for p in all_paras[t_lo : t_hi + 1])
        parts = [p.text if p.text[-1] in ".!?。！？" else p.text + "." for p in all_paras]
        if len(title) > COVER_TITLE_MAX_CHARS:
            out.warnings.append({"code": "cover_title_too_long", "chars": len(title)})
            out.action, out.reason = "merged_into_intro", "cover"
            out.cover_text = " ".join(parts)
            return out
        notes_clean, n_removed = strip_greetings(slide.get("notes") or "")
        if n_removed:
            out.warnings.append({"code": "greeting_removed_notes", "count": n_removed})
        notes_sents = split_sentences(notes_clean)
        out.reason, out.cover, out.notes_used = "cover", True, bool(notes_sents)
        out.scenes.append(
            {"section": title, "title": title, "template": DIVIDER_TEMPLATE, "bullets": [],
             "source_text": " ".join([*notes_sents, *(q for i, q in enumerate(parts) if not t_lo <= i <= t_hi)])}
        )  # fmt: skip
        out.reasons.append("cover")
        out.adjust.append(None)
        return out

    # 그림 분류: 쓸 만한 그림이 있으면 image_focus 씬이 된다
    pics = classify_pictures(elements, base_dir=base_dir, repeated=repeated, slide_size=slide_size)
    if pics.total:
        out.image = pics.counts()
        if pics.unsupported:
            out.warnings.append({"code": "unsupported_image_format", "count": pics.unsupported})
        if pics.not_usable:
            out.warnings.append({"code": "image_not_usable", "count": pics.not_usable})
        if len(pics.candidates) > 1:
            out.warnings.append({"code": "extra_images_dropped", "count": len(pics.candidates) - 1})

    title_el = rest[0] if rest else None
    title_paras = _paragraphs(title_el) if title_el else []
    if title_el is None or len(title_paras) != 1 or title_paras[0].bullet or len(title_paras[0].text) > MAX_TITLE_CHARS:
        return out.skip("no_title" if texts else "no_text")
    title = title_paras[0].text

    # 본문: 인사 문장 제거, 장식(is_decoration) 제거
    greetings = 0
    arrows = 0  # 장식으로 버린 화살표 요소 수 (steps 신호 arrow_signal)
    manual = 0  # 손으로 친 글머리 기호를 뗀 문단 수
    body: list[_El] = []
    for e in rest[1:]:
        paras: list[_Para] = []
        for p in _body_paragraphs(e):
            if _MANUAL_BULLET.match(p.text):  # 글머리 기능 여부(bullet)는 바꾸지 않는다 (항목 나누기 규칙 유지)
                p = _Para(_MANUAL_BULLET.sub("", p.text), p.bullet, p.level, p.kind, p.font_pt)
                manual += 1
            if p.bullet:
                if len(p.text) <= GREETING_MAX_CHARS and GREETING_RE.search(p.text):
                    greetings += 1
                    continue
                paras.append(p)
            else:
                cleaned, n = strip_greetings(p.text)
                greetings += n
                if cleaned:
                    paras.append(_Para(cleaned, False, p.level, p.kind, p.font_pt))
        el = _El(e["box"][0], e["box"][1], paras, float(e["box"][2]), float(e["box"][3]) if len(e["box"]) > 3 else 0.0)
        if paras and not is_decoration(el.text):
            body.append(el)
        elif paras and el.text in ARROW_GLYPHS:
            arrows += 1
    if greetings:
        out.warnings.append({"code": "greeting_removed", "count": greetings})
    if manual:
        out.warnings.append({"code": "manual_bullet_removed", "count": manual})
    top_text = title  # 위치상 첫 글. 진짜 제목으로 바뀌어도 section 은 이것을 쓴다 (강의 묶기가 바뀌지 않게)
    real_title = screen_title(title_paras[0], body)
    body, dup = _drop_title_duplicates(body, [title, *filter(None, [real_title])])
    if dup:
        out.warnings.append({"code": "title_duplicate_removed", "count": dup})
    if real_title and len(real_title) <= MAX_TITLE_CHARS:  # 작은 소제목 아래의 큰 글이 화면 제목이다
        title = real_title
        out.warnings.append({"code": "eyebrow_title_replaced", "count": 1})
    if body and not from_table and _is_url_slide(body):  # 출처(URL) 목록: 화면 항목도 대본 근거도 아니다 (제목만 남아 구분 씬이 되고, 끝이면 건너뛴다)
        body = []
    divider = not body and not from_table and pics.chosen is None  # 제목만 있는 슬라이드 -> section_title 구분 씬
    if divider and (greetings or (len(title) <= GREETING_MAX_CHARS and GREETING_RE.search(title))):
        return out.skip("greeting_only")
    is_code, code_n, other_n = looks_like_code([p for e in body for p in e.paras])
    if is_code:
        return out.skip("code_slide", code_units=code_n, other_paragraphs=other_n)

    if from_table:  # 표의 줄이 항목이다. 열 이름과 표 밖의 글은 화면에 올리지 않고 source_text 앞에만 둔다
        items, header = from_table
        extras = [header, *(p.text for e in body for p in e.paras)]
        prose, wide_n = False, 0
        if texts_table:  # 경고 코드 문자열은 한 줄에 하나씩 (tests/test_report.py 가 소스에서 경고 코드를 글자로 찾는다)
            out.warnings.append({"code": "table_text", "count": len(items)})
        elif compare:
            out.warnings.append({"code": "table_compare", "count": len(items)})
        else:
            out.warnings.append({"code": "table_to_items", "count": len(items)})
    else:
        sub = None if real_title else _subtitle(title_el, title_paras[0], body)
        if sub is not None:  # 제목 바로 아래 부제는 화면 항목이 아니다 (대본 근거 맨 앞에 남긴다)
            body = [el for el in body if el is not sub]
            out.subtitle = sub.text
            out.warnings.append({"code": "subtitle_to_source", "count": 1})
        items, extras, prose, wide_n = _extract_items(body, ((slide_size or {}).get("canvas") or CANVAS)[0]) if body else ([], [], False, 0)
        if sub is not None:
            extras = [sub.text, *extras]
    if wide_n:
        out.warnings.append({"code": "wide_text_to_source", "count": wide_n})
    labeled = sum(it.label_head for it in items)
    if labeled:
        out.warnings.append({"code": "label_as_item_head", "count": labeled})
    boxed = sum(it.heading_box for it in items)
    if boxed:
        out.warnings.append({"code": "heading_box_merged", "count": boxed})

    # 노트: 발표자 노트는 source_text 에 우선 반영 (분할된 씬에는 문장 단위로 순서대로 나눈다)
    notes_clean, n_removed = strip_greetings(slide.get("notes") or "")
    if n_removed:
        out.warnings.append({"code": "greeting_removed_notes", "count": n_removed})
    notes_sents = split_sentences(notes_clean)

    section = (label_name or "").strip() or top_text  # 구분 씬의 section 은 convert_deck 이 다음 씬의 것으로 바꾼다 (아래 divider)
    corpus = [norm(e.get("text", "")) for e in elements if e.get("type") == "text"] + [norm(slide.get("notes") or "")]
    if from_table:  # 표의 줄(칸 사이는 " · ")도 원문이다
        corpus += [norm(it.kw_source) for it in from_table[0]]
    corpus += [norm(it.kw_source) for it in items if it.joined]  # 좌우 비교 행의 "왼쪽 | 오른쪽"도 원문이다
    if manual:  # 손 글머리 기호만 뗀 본문도 원문이다 (기호를 뗀 문단에 걸친 키워드가 원문 검사에서 떨어지지 않게)
        corpus += [el.text for el in body]
    out.corpus = corpus
    if divider:  # source_text 는 노트. label 은 convert_deck 이 붙인다. 뒤따르는 슬라이드의 section 은 바꾸지 않는다
        out.notes_used, out.section_deferred = bool(notes_sents), not (label_name or "").strip()
        out.scenes.append(
            {"section": section, "title": title, "template": DIVIDER_TEMPLATE, "bullets": [],
             "source_text": " ".join(notes_sents)}
        )  # fmt: skip
        out.reasons.append("title_only")
        out.adjust.append(None)
        return _enforce(out, corpus)
    if pics.chosen is not None:
        return _image_scene(
            out, pics.chosen, title=title, section=section, items=items, extras=extras, prose=prose,
            notes_sents=notes_sents, corpus=corpus,
        )  # fmt: skip

    choice = choose_template(title, items, prose, arrows, len(extras))
    template, reason, out.ordered = choice.template, choice.reason, choice.ordered

    # 씬 묶음: 문단형은 한 씬, 그 외는 항목 수만큼 (씬당 최대 4개, 넘으면 균형 있게 나눈다)
    if prose:
        groups: list[list[Item]] = [[]]
        sent_source = split_sentences(items[0].parts[0])
    else:
        groups, pos = [], 0
        for size in balanced_sizes(len(items)):
            groups.append(items[pos : pos + size])
            pos += size
        sent_source = []
    n = len(groups)

    aux_count = from_sentences = 0
    selected_by: set[str] = set()
    chunks, by_items = split_notes(notes_sents, groups) if not prose else ([notes_sents], False)
    if by_items:  # 노트 문장을 그 문장이 말하는 항목이 있는 씬으로 (화면과 대본 근거를 맞춘다)
        out.warnings.append({"code": "notes_split_by_items", "count": n})
    # 원문 설명이 빈 항목: 대본이 이름만 말하고 내용을 지어내지 않게 씬에 번호를 남긴다 (항목이 그대로 bullets 가 되는 템플릿만)
    flags = [] if prose or template in ("definition", "big_statement") else empty_item_flags(items, notes_clean)
    empty_by_item = {id(it): f for it, f in zip(items, flags, strict=False)}
    if any(flags):
        out.warnings.append({"code": "empty_items", "count": sum(flags)})
    for gi, group in enumerate(groups):
        chunk = chunks[gi]
        kws: list[str] = []
        originals: list[str] = []  # 설명형용 원문 (줄이지 않음)
        if template == "definition" and choice.pair:  # [용어, 정의]: 콜론 앞뒤의 원문 그대로 (줄이지 않는다)
            kws = list(choice.pair)
        elif template == "big_statement" and choice.statement:  # 한 문장을 그대로
            kws = [choice.statement]
        else:
            kws, short, aux = _group_keywords(group, template)
            aux_count += aux
            out.shortened.extend({"scene": len(out.scenes), **d} for d in short)
        if prose:  # 글머리가 없는 한 문단: 문장 후보에서 최대 3개를 고른다 (규칙, 또는 LLM 이 번호만 고름)
            pool: list[tuple[str, str, int, str]] = []  # (어구, 방법, 원문 글자 수, 문장)
            for sent in [*sent_source, *chunk]:
                ph, m = sentence_phrase(sent)
                if len(ph) >= 2 and all(ph != q[0] for q in pool):
                    pool.append((ph, m, len(sent.strip().rstrip(".!?。！？ ")), norm(sent)))
            if pool:
                need = min(PROSE_MAX_ITEMS, len(pool))
                idx, how = chooser.choose(title, [q[0] for q in pool], need)
                selected_by.add(how)
                from_sentences += need
                for i in idx:
                    kws.append(pool[i][0])
                    originals.append(pool[i][3])
                    if pool[i][1] != "as_is":
                        out.shortened.append(
                            {"scene": len(out.scenes), "bullet": len(kws) - 1, "from_chars": pool[i][2],
                             "to_chars": len(pool[i][0]), "method": pool[i][1]}
                        )
            else:  # 쓸 만한 문장 어구가 없으면 문단 전체를 줄여 항목 1개로
                kw, method = shorten(items[0].kw_source)
                kws.append(kw)
                originals.append(norm(items[0].kw_source))
                if method != "as_is":
                    out.shortened.append(
                        {"scene": len(out.scenes), "bullet": 0, "from_chars": len(norm(items[0].kw_source)),
                         "to_chars": len(kw), "method": method}
                    )
        details = " ".join([items[0].detail] if prose else [it.detail for it in group])
        if gi == 0 and extras:
            details = " ".join([*extras, details]).strip()
        source = " ".join(p for p in (" ".join(chunk), details) if p)
        meta = out.meta[len(out.scenes)] = _scene_meta(choice, group, kws, prose)
        meta.originals = originals if prose else [_item_base(it) for it in group]
        meta.prose, meta.statement = prose, choice.statement
        if compare:
            meta.table = compare[2], [compare[3][next(k for k, x in enumerate(items) if x is it)] for it in group]
            meta.table_texts = bool(texts_table)
        if choice.pair:
            meta.term, meta.def_line = choice.pair[0], _item_base(group[0])
        meta.warn = any(k in title for k in WARN_SIGNALS) or any(norm(it.kw_source).startswith("주의") for it in group)
        scene = {"section": section, "title": title, "template": template, "bullets": kws, "source_text": source}
        empty = [j for j, it in enumerate(group) if empty_by_item.get(id(it))]
        if empty:  # 없으면 키도 없다 (기존 scenes_input.json 바이트 유지)
            scene["empty_items"] = empty
        out.scenes.append(scene)
        out.reasons.append(reason)
        out.adjust.append(None)
    out.notes_used = bool(notes_sents)
    if aux_count:
        out.warnings.append({"code": "aux_item_keywords", "count": aux_count})
    if from_sentences:
        out.warnings.append({"code": "keywords_from_sentences", "count": from_sentences,
                             "selected_by": "+".join(sorted(selected_by))})
    if len(groups) > 1:
        out.warnings.append({"code": "split_scenes", "count": len(groups)})

    return _enforce(out, corpus)


def _enforce(out: SlideOutcome, corpus: list[str]) -> SlideOutcome:
    """코드로 강제: 키워드는 원문 부분 문자열, 씬은 script_gen 입력 검증 통과."""
    for sc in out.scenes:
        for kw in sc["bullets"]:
            if not any(norm(kw) in c for c in corpus):
                return out.skip("keyword_not_in_source")
    try:
        validate_slides({"scenes": out.scenes})
    except ScriptInputError:
        return out.skip("validation_failed")
    return out


def _slide_image_ok(slide: dict, base_dir: Path | None) -> bool:
    """slides.json 의 slide_image(원본 슬라이드 그림)가 있고 파일이 slides.json 옆에 있는가."""
    path = slide.get("slide_image")
    if not path or base_dir is None:
        return False
    try:
        return resolve_in(base_dir, {"path": str(path)}).is_file()
    except ImageRefError:
        return False


def _slide_image_scene(
    out: SlideOutcome, slide: dict, *, base_dir: Path | None, footers: frozenset[int] | set[int]
) -> SlideOutcome:
    """표·도형이 많은 슬라이드 -> slide_image 씬 1개 (원본 그림이 e1, 짧은 글 상자 최대 3개가 e2.. 와 그 영역 regions).

    제목: 위치상 첫 글 요소 (SECTION 라벨 제외, 한 문단, 글머리 없음, MAX_TITLE_CHARS 이내). 없으면 예전처럼 건너뛴다.
    항목: 제목 말고 한 문단짜리 짧은 글(2자 이상 MAX_BULLET_CHARS 이하, 글자 포함, 장식 아님)을 읽는 순서로 모아 pick_even 으로 최대 3개.
    대본 근거: 노트 + 제목 말고 모든 글 + 표의 줄("칸 | 칸 | 칸."). 그림 내용은 대본이 글로만 안다 (image_focus 와 같은 프롬프트).
    """
    elements = slide.get("elements") or []
    texts = sorted(
        (e for i, e in enumerate(elements) if i not in footers and e.get("type") == "text" and norm(e.get("text", ""))
         and isinstance(e.get("box"), list) and len(e["box"]) == 4),
        key=lambda e: (e["box"][1], e["box"][0]),
    )  # fmt: skip
    label_name = None
    rest = []
    for e in texts:
        m = _LABEL_RE.match(norm(e["text"])) if label_name is None else None
        if m and len(_paragraphs(e)) == 1:
            label_name = (m.group(1) or "").strip()
        else:
            rest.append(e)
    head = _paragraphs(rest[0]) if rest else []
    if len(head) != 1 or head[0].bullet or len(head[0].text) > MAX_TITLE_CHARS:
        return out.skip("no_title" if texts else "no_text")
    title = head[0].text
    pool = []
    for e in rest[1:]:
        paras = _paragraphs(e)
        t = paras[0].text if len(paras) == 1 else ""
        if 2 <= len(t) <= MAX_BULLET_CHARS and _LETTER.search(t) and not is_decoration(t) and t != title:
            pool.append((t, [round(float(v)) for v in e["box"]]))
    picked = [pool[i] for i in pick_even(len(pool), IMAGE_MAX_CAPTIONS)]
    notes_clean, n_removed = strip_greetings(slide.get("notes") or "")
    if n_removed:
        out.warnings.append({"code": "greeting_removed_notes", "count": n_removed})
    notes_sents = split_sentences(notes_clean)
    body = [p.text for e in rest[1:] for p in _paragraphs(e)]
    rows = [" | ".join(norm(str(c or "")) for c in r) + "." for e in elements if e.get("type") == "table" for r in e.get("rows") or []]
    out.notes_used = bool(notes_sents)
    out.scenes.append(
        {"section": (label_name or "").strip() or title, "title": title, "template": SLIDE_IMAGE_TEMPLATE,
         "bullets": [t for t, _ in picked], "image": {"path": str(slide["slide_image"])}, "regions": [b for _, b in picked],
         "source_text": " ".join(p for p in (" ".join(notes_sents), " ".join(body), " ".join(rows)) if p)}
    )  # fmt: skip
    out.reasons.append(SLIDE_IMAGE_TEMPLATE)
    out.adjust.append(None)
    corpus = [norm(e.get("text", "")) for e in elements if e.get("type") == "text"] + [norm(slide.get("notes") or "")]
    out.corpus = corpus
    return _enforce(out, corpus)


def _image_scene(
    out: SlideOutcome,
    chosen: dict,
    *,
    title: str,
    section: str,
    items: list[Item],
    extras: list[str],
    prose: bool,
    notes_sents: list[str],
    corpus: list[str],
) -> SlideOutcome:
    """그림이 있는 슬라이드 -> image_focus 씬 1개. e1 = 그림, e2.. = 캡션(0~3개, 원문 부분 문자열).

    항목이 4개 이상이면 pick_even 으로 3개만 캡션으로 쓰고 나머지는 source_text 에만 남긴다 (LLM 사용 없음).
    문단형은 캡션 0개 (문단은 source_text 로). 그림만 있으면 bullets [] 이다.
    """
    captions: list[str] = []
    if items and not prose:
        picked = pick_even(len(items), IMAGE_MAX_CAPTIONS)
        aux_count = 0
        for i in picked:
            it = items[i]
            is_aux, base = split_aux(it.kw_source)
            kw, method = shorten(base or it.kw_source)
            if is_aux:
                aux_count += 1
                method = "prefix_removed" if method == "as_is" else method
            captions.append(kw)
            if method != "as_is":
                out.shortened.append(
                    {"scene": 0, "bullet": len(captions) - 1, "from_chars": len(norm(it.kw_source)),
                     "to_chars": len(kw), "method": method}
                )  # fmt: skip
        if aux_count:
            out.warnings.append({"code": "aux_item_keywords", "count": aux_count})
        if len(items) > len(picked):
            out.warnings.append({"code": "captions_trimmed", "count": len(items) - len(picked)})
    details = " ".join(p for p in [*extras, *(it.detail for it in items)] if p)
    source = " ".join(p for p in (" ".join(notes_sents), details) if p)
    if not items and not notes_sents:
        out.warnings.append({"code": "image_without_text"})
    out.notes_used = bool(notes_sents)
    out.scenes.append(
        {"section": section, "title": title, "template": IMAGE_TEMPLATE, "bullets": captions,
         "image": {"path": chosen["path"]}, "source_text": source}
    )  # fmt: skip
    out.reasons.append("image")
    out.adjust.append(None)
    return _enforce(out, corpus)


# ---------------------------------------------------------------- 템플릿 다양화 (연속 방지)


def _other(template: str) -> str:
    return "cards" if template == "title_bullets" else "title_bullets"


def _can_be(scene: dict, template: str) -> bool:
    spec = TEMPLATES[template]
    return spec.min_items <= len(scene["bullets"]) <= spec.max_items


def _violations(templates: list[str]) -> list[tuple[str, int]]:
    """연속 방지 위반 목록 (종류, 시작 위치). run: 같은 템플릿 RUN_LIMIT 연속, family: 카드형 RUN_LIMIT 연속, dark: big_statement 가 어두운 씬과 인접.

    section_title 끼리는 후처리가 바꿀 수 없으므로 세지 않는다 (이어진 구분 씬은 옛 동작 그대로).
    """
    out: list[tuple[str, int]] = []
    for s in range(len(templates) - RUN_LIMIT + 1):
        w = templates[s : s + RUN_LIMIT]
        if len(set(w)) == 1 and w[0] != "section_title":
            out.append(("run", s))
        if all(t in CARD_FAMILY for t in w):
            out.append(("family", s))
    for s in range(len(templates) - 1):
        pair = templates[s : s + 2]
        if all(t in DARK_FAMILY for t in pair) and "big_statement" in pair:
            out.append(("dark", s))
    return out


def _ends_at(v: tuple[str, int], i: int) -> bool:
    return v[1] + (1 if v[0] == "dark" else RUN_LIMIT - 1) == i


def _apply(owner: list[tuple["SlideOutcome", int]], scenes: list[dict], i: int, cand: Cand, how: str) -> None:
    """i 번째 씬을 후보 템플릿으로 바꾼다. 키워드가 다르면 키워드와 줄인 기록도 그 후보의 것으로 바꾼다."""
    oc, j = owner[i]
    if scenes[i]["bullets"] != cand.bullets:
        scenes[i]["bullets"] = cand.bullets
        oc.shortened = [e for e in oc.shortened if e["scene"] != j] + [{"scene": j, **d} for d in cand.shortened]
    scenes[i]["template"] = cand.template
    oc.adjust[j] = how


def promote_last_checklist(scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """마지막 씬의 슬라이드가 checklist 자격(2~4개, 모두 24자 이하)이면 checklist 로 승격한다 (last_slide_short).

    마지막인지는 끝 구분 제거 뒤에야 알 수 있어 여기서 한다. 이미 정해진 템플릿이 title_bullets, cards 일 때만 바꾼다
    (steps, 새 템플릿, 그림은 우선순위가 같거나 높다). 자격 미달이면 사유 코드를 template_rejects 에 남긴다.
    """
    if not scenes:
        return
    i = len(scenes) - 1
    oc, j = owner[i]
    meta = oc.meta.get(j)
    if meta is None or scenes[i].get("image") or scenes[i]["template"] not in ("title_bullets", "cards"):
        return
    if meta.last_cand is None:
        if meta.checklist_block and meta.checklist_block not in meta.rejects and not meta.strong:
            meta.rejects.append(meta.checklist_block)
        return
    meta.cands.insert(0, meta.last_cand)
    oc.reasons[j] = "last_slide_short"
    _apply(owner, scenes, i, meta.last_cand, oc.adjust[j])


def diversify(outcomes: list["SlideOutcome"], scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """연속 방지 후처리 (결정적). 씬마다 규칙이 만든 후보 목록(SceneMeta.cands) 안에서만, 계약(항목 수, 글자 수)을 지키며 바꾼다.

    1) 한 슬라이드에서 나뉜 씬: 모두 바꿀 수 있으면 첫 씬을 기준으로 title_bullets, cards 를 번갈아 배정 (split_alternate).
    2) 왼쪽부터 훑어 위반이 생기면 (같은 템플릿 RUN_LIMIT 연속 = swap_run, 카드형 cards/steps/checklist RUN_LIMIT 연속 = swap_family,
       어두운 배경 big_statement 와 section_title/big_statement 인접 = swap_dark) 그 창 안의 씬 하나를 후보로 바꾼다.
       근거가 default 인 씬부터, 그다음은 뒤쪽 씬부터 시도하고, 위반이 줄어드는 바꿈만 한다 (새 위반이 생기면 바꾸지 않는다).
    강한 신호(그림, 번호/화살표/제목 steps, 제목 요약 checklist), 구분 씬, 순서형 슬라이드의 씬은 바꾸지 않는다.
    바꿀 수 없으면 그대로 두고 build_plan 이 template_run 경고를 남긴다.
    """

    def split_swappable(i: int) -> bool:
        oc, _ = owner[i]
        return scenes[i]["template"] in SWAPPABLE and not oc.ordered and not scenes[i].get("image")

    def swappable(i: int) -> bool:
        oc, j = owner[i]
        meta = oc.meta.get(j)
        return (
            meta is not None and not meta.strong and not oc.ordered and not scenes[i].get("image")
            and scenes[i]["template"] != DIVIDER_TEMPLATE and len(meta.cands) > 1
        )

    for oc in outcomes:  # 1) 나뉜 씬 번갈아 배정
        idxs = [i for i, (o, _) in enumerate(owner) if o is oc]
        if len(idxs) < 2 or not all(split_swappable(i) for i in idxs):
            continue
        base = scenes[idxs[0]]["template"]
        for k, i in enumerate(idxs):
            want = base if k % 2 == 0 else _other(base)
            if scenes[i]["template"] != want and _can_be(scenes[i], want):
                cand = next((c for c in owner[i][0].meta[owner[i][1]].cands if c.template == want), None)
                if cand is not None:
                    _apply(owner, scenes, i, cand, "split_alternate")

    kinds = {"run": "swap_run", "family": "swap_family", "dark": "swap_dark"}
    for i in range(len(scenes)):  # 2) 연속 방지
        for _ in range(len(scenes)):
            templates = [s["template"] for s in scenes]
            found = [v for v in _violations(templates) if _ends_at(v, i)]
            if not found:
                break
            window: set[int] = set()
            for kind, start in found:
                window |= set(range(start, start + (2 if kind == "dark" else RUN_LIMIT)))
            order = sorted((c for c in window if swappable(c)), key=lambda c: (owner[c][0].reasons[owner[c][1]] != "default", -c))
            found_all = _violations(templates)
            before = len(found_all)
            done = False
            for c in order:
                oc, j = owner[c]
                for cand in oc.meta[j].cands:
                    if cand.template == templates[c]:
                        continue
                    trial = [*templates[:c], cand.template, *templates[c + 1 :]]
                    after = _violations(trial)
                    if len(after) < before and set(after) <= set(found_all):  # 줄어들되 새 위반(예: 새 3연속)은 만들지 않는다
                        _apply(owner, scenes, c, cand, kinds[found[0][0]])
                        done = True
                        break
                if done:
                    break
            if not done:
                break


# ---------------------------------------------------------------- 설명형 스타일 (--style explainer)


def _ex_try(template: str, scene: dict, bullets: list[str], extra: dict, corpus: list[str]) -> tuple[Cand | None, str | None]:
    """설명형 후보 하나를 만들어 계약(check_explainer)과 원문 보존을 확인한다. (후보, None) 또는 (None, 이유 코드)."""
    if not tb.title_fits(scene["title"]):
        return None, "title_too_long"
    if not all(any(norm(b) in c for c in corpus) for b in bullets):
        return None, "not_in_source"
    if template == "explain_fanout" and not tb.hub_step(extra["hub"])["ok"]:
        return None, "hub_too_long"
    spec = TEMPLATES[template]
    if not spec.min_items <= len(bullets) <= spec.max_items:
        return None, "item_count"
    chk = check_explainer(template, {"title": scene["title"], "bullets": bullets, **extra})
    if chk.error:
        return None, {"explain_lines": "lines_too_long", "explain_fanout": "fanout_item_too_long",
                      "explain_flow": "flow_too_long", "explain_callout": "callout_too_long",
                      "explain_table": "table_too_long"}[template]  # fmt: skip
    return Cand(template, bullets, [], chk.fields), None


TRIM_MIN_CHARS = 4
_TRIM_BAD_END = ("는", "은", "질", "될", "을", "를", "의", "과", "와", "에", "로")  # 조사·관형형으로 끝나면 문장 중간이 잘린 조각


def _trim_ok(originals: list[str], bullets: list[str]) -> bool:
    """줄인 항목이 설명형 화면에 쓸 만한가: 항목마다 원문 전체이거나, 원문 맨 앞에서 구두점 앞까지의 온전한 조각
    (TRIM_MIN_CHARS 자 이상, 끊긴 조각이나 조사로 끝나는 말이 아님). 뒤쪽 어절만 남긴 조각(tail_window)은 거절한다."""
    if len(originals) != len(bullets):
        return False
    for o, b in zip(originals, bullets, strict=True):
        t, b = norm(o), norm(b)
        if b == t:
            continue
        segs = [x.strip() for x in _SEG_SPLIT.split(t)]
        if not (t.startswith(b) and b in segs and len(b) >= TRIM_MIN_CHARS and not is_fragment_keyword(b) and not b.endswith(_TRIM_BAD_END)):
            return False
    return True


def _ex_map(classic: str, scene: dict, meta: SceneMeta, corpus: list[str]) -> tuple[list[Cand], list[str]]:
    """classic 템플릿 하나를 EXPLAINER_MAP 순서로 옮긴다. (맞는 설명형 후보, 안 맞은 이유 코드). 원문은 자르지 않는다.

    원문이 한도에 하나도 안 맞고 classic 이 항목을 줄인 씬(shortened)이면, 줄인 키워드(원문의 연속 부분 문자열)로 한 번 더 시도한다.
    """
    cands, codes = _ex_map_with(classic, scene, meta, corpus, list(meta.originals))
    short = next((c for c in meta.cands if c.template == classic and c.bullets != meta.originals), None)
    if short is not None and not _trim_ok(meta.originals, short.bullets):
        short = None  # 문장 중간이 잘렸거나 너무 짧은 조각이면 줄이지 않고 classic 으로 둔다
    if not cands and short is not None and classic not in ("definition", "big_statement") and not meta.table:
        cands, _ = _ex_map_with(classic, scene, meta, corpus, list(short.bullets))
        for c in cands:
            c.shortened, c.trimmed = list(short.shortened), True
    return cands, codes


def _ex_map_with(classic: str, scene: dict, meta: SceneMeta, corpus: list[str], originals: list[str]) -> tuple[list[Cand], list[str]]:
    cands: list[Cand] = []
    codes: list[str] = []
    for target in (("explain_table",) if meta.table else ()) + EXPLAINER_MAP.get(classic, ()):
        bullets, extra = list(originals), {}
        if target == "explain_table" and meta.table:  # O/X 비교표·글 칸 표는 행 이름 그대로 표로
            extra = {"columns": list(meta.table[0]), ("texts" if meta.table_texts else "cells"): [list(r) for r in meta.table[1]]}
        elif classic == "definition" and meta.def_line:
            bullets = [meta.def_line]
            extra = {"marks": [tb.valid_mark(meta.def_line, meta.term)]}  # 용어를 밑줄 핵심어로 (12자 넘으면 밑줄 없음)
        elif classic == "big_statement" and meta.statement:
            tone = "warn" if meta.warn else "info"
            bullets, extra = [meta.statement], {"badge": CALLOUT_BADGES[tone], "tone": tone}
        elif classic == "steps":
            bullets = [strip_number_prefix(b)[0] for b in bullets]
        if target == "explain_fanout":
            if is_label_title(scene["title"]):  # 번호·라벨뿐인 제목은 가운데 상자 글이 아니다 (explain_lines 등으로)
                continue
            extra = {"hub": scene["title"]}  # 중심 개념 = 슬라이드 제목 (한도에 맞을 때만)
        cand, code = _ex_try(target, scene, bullets, extra, corpus)
        if cand is not None:
            cands.append(cand)
        elif code:
            code = "prose_too_long" if code == "lines_too_long" and meta.prose else code
            codes.append(code)
    return cands, codes


def _ex_scene(scene: dict, cand: Cand) -> dict:
    """설명형 씬 dict: section, title, template, bullets, <추가 필드(EXPLAINER_FIELDS 순서)>, 나머지 키."""
    head = {"section": scene["section"], "title": scene["title"], "template": cand.template, "bullets": list(cand.bullets)}
    fields = {k: cand.extra[k] for k in EXPLAINER_FIELDS[cand.template] if k in cand.extra}
    rest = {k: v for k, v in scene.items() if k not in head and k not in fields and k not in EXPLAINER_FIELDS.get(scene["template"], ())}
    return {**head, **fields, **rest}


def _ex_apply(owner: list[tuple["SlideOutcome", int]], scenes: list[dict], i: int, cand: Cand, how: str | None) -> None:
    oc, j = owner[i]
    if not is_explainer(scenes[i]["template"]):  # 설명형 글은 줄이지 않았으므로 classic 의 줄인 기록을 지운다 (줄여서 맞춘 후보는 그 기록을 쓴다)
        oc.shortened = [e for e in oc.shortened if e["scene"] != j] + [{"scene": j, **d} for d in cand.shortened]
    scenes[i] = _ex_scene(scenes[i], cand)
    if how:
        oc.ex_adjust[j] = how


def explainerize(outcomes: list["SlideOutcome"], scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """classic 이 고른 템플릿(연속 방지까지 끝난 것)을 설명형으로 옮긴다 (결정적).

    씬마다 지금 템플릿을 EXPLAINER_MAP 으로 옮기고, 안 맞으면 classic 그대로 두고 이유 코드만 남긴다.
    다른 classic 후보(SceneMeta.cands)를 옮긴 것은 설명형 연속 방지(diversify_explainer)의 후보가 된다.
    image_focus, section_title 은 그대로다.
    """
    for oc in outcomes:
        n = len(oc.scenes)
        oc.ex_from, oc.ex_rejects, oc.ex_adjust, oc.icon_source = [None] * n, [[] for _ in range(n)], [None] * n, [None] * n
    for i in range(len(scenes)):
        oc, j = owner[i]
        classic = scenes[i]["template"]
        oc.ex_from[j] = classic
        meta = oc.meta.get(j)
        if classic in EXPLAINER_KEEP or meta is None:
            continue
        primary, codes = _ex_map(classic, scenes[i], meta, oc.corpus)
        pool = list(primary)
        for c in meta.cands:  # 연속 방지용: 다른 classic 후보를 옮긴 것 (키워드는 같은 원문)
            if c.template != classic:
                more, _ = _ex_map(c.template, scenes[i], meta, oc.corpus)
                pool.extend(more)
        meta.ex_cands = [c for k, c in enumerate(pool) if all(c.template != d.template for d in pool[:k])]
        oc.ex_rejects[j] = codes
        if primary:
            _ex_apply(owner, scenes, i, primary[0], "shorten_to_fit" if primary[0].trimmed else None)


def diversify_explainer(outcomes: list["SlideOutcome"], scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """설명형 연속 방지 (결정적). 규칙은 같은 템플릿 RUN_LIMIT 연속(swap_run)만이다 (카드형·어두운 화면 규칙은 설명형에 없다).

    1) 한 슬라이드에서 나뉜 씬이 모두 lines/fanout 후보를 가지면 첫 씬을 기준으로 번갈아 (split_alternate).
    2) 같은 설명형 템플릿 RUN_LIMIT 연속이면 그 창 안의 씬 하나를 설명형 후보 안에서 바꾼다 (새 연속을 만들면 거절).
    강한 신호(steps, 요약 checklist), 순서형 슬라이드, classic 으로 남은 씬은 바꾸지 않는다.
    """
    pair = ("explain_lines", "explain_fanout")

    def cand_of(i: int, template: str) -> Cand | None:
        oc, j = owner[i]
        meta = oc.meta.get(j)
        return next((c for c in meta.ex_cands if c.template == template), None) if meta else None

    def swappable(i: int) -> bool:
        oc, j = owner[i]
        meta = oc.meta.get(j)
        return (meta is not None and not meta.strong and not oc.ordered and is_explainer(scenes[i]["template"])
                and len(meta.ex_cands) > 1)  # fmt: skip

    for oc in outcomes:  # 1) 나뉜 씬 번갈아
        idxs = [i for i, (o, _) in enumerate(owner) if o is oc]
        if len(idxs) < 2 or not all(swappable(i) and scenes[i]["template"] in pair and all(cand_of(i, t) for t in pair) for i in idxs):
            continue
        base = scenes[idxs[0]]["template"]
        for k, i in enumerate(idxs):
            want = base if k % 2 == 0 else pair[1 - pair.index(base)]
            if scenes[i]["template"] != want:
                _ex_apply(owner, scenes, i, cand_of(i, want), "split_alternate")

    def runs(templates: list[str]) -> list[int]:
        return [s for s in range(len(templates) - RUN_LIMIT + 1)
                if len(set(templates[s : s + RUN_LIMIT])) == 1 and is_explainer(templates[s])]  # fmt: skip

    for i in range(len(scenes)):  # 2) 같은 템플릿 연속
        templates = [s["template"] for s in scenes]
        found = [s for s in runs(templates) if s + RUN_LIMIT - 1 == i]
        if not found:
            continue
        before = runs(templates)
        window = range(found[0], found[0] + RUN_LIMIT)
        order = sorted((c for c in window if swappable(c)), key=lambda c: (owner[c][0].reasons[owner[c][1]] != "default", -c))
        done = False
        for c in order:
            oc, j = owner[c]
            for cand in oc.meta[j].ex_cands:
                if cand.template == templates[c]:
                    continue
                after = runs([*templates[:c], cand.template, *templates[c + 1 :]])
                if len(after) < len(before) and set(after) <= set(before):
                    _ex_apply(owner, scenes, c, cand, "swap_run")
                    done = True
                    break
            if done:
                break


def assign_icons_rule(scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """아이콘을 받는 설명형 씬의 항목마다 규칙(media/icon_pick.rule_icon)으로 고른다. 확실하지 않으면 null."""
    for i, sc in enumerate(scenes):
        if sc["template"] in ICON_TEMPLATES:
            oc, j = owner[i]
            sc_new = dict(sc)
            sc_new["icons"] = [icon_pick.rule_icon(b) for b in sc["bullets"]]
            scenes[i] = _ex_scene(sc_new, Cand(sc["template"], sc["bullets"], [], {k: sc_new[k] for k in EXPLAINER_FIELDS[sc["template"]] if k in sc_new}))
            oc.icon_source[j] = "rule"


def icon_items(scenes: list[dict]) -> list[tuple[str, str, str]]:
    """LLM 아이콘 고르기 입력: (id "씬번호.항목번호"(1부터), 제목, 항목 글)."""
    return [(f"{i + 1}.{k + 1}", sc["title"], b) for i, sc in enumerate(scenes) if sc["template"] in ICON_TEMPLATES
            for k, b in enumerate(sc["bullets"])]  # fmt: skip


def explainer_summary(scenes: list[dict], rejects_by_scene: list[list[str]]) -> dict:
    """설명형으로 바뀐 씬 수와 classic 으로 남은 씬 수(이유 코드별). image_focus, section_title 은 *_kept 코드."""
    reasons: dict[str, int] = {}
    n_ex = 0
    for sc, codes in zip(scenes, rejects_by_scene, strict=True):
        if is_explainer(sc["template"]):
            n_ex += 1
            continue
        code = f"{sc['template']}_kept" if sc["template"] in EXPLAINER_KEEP else (codes[0] if codes else "no_mapping")
        reasons[code] = reasons.get(code, 0) + 1
    return {"explainer_scenes": n_ex, "classic_scenes": len(scenes) - n_ex, "classic_reasons": dict(sorted(reasons.items()))}


def template_runs(scenes: list[dict]) -> list[dict]:
    """같은 템플릿이 RUN_LIMIT 개 이상 연속된 구간(section_title 은 제외), 카드형이 서로 다른 템플릿으로 RUN_LIMIT 개 이상 이어진 구간,
    big_statement 가 어두운 씬과 인접한 쌍. 씬 번호는 0부터."""
    out, start = [], 0
    for i in range(1, len(scenes) + 1):
        if i == len(scenes) or scenes[i]["template"] != scenes[start]["template"]:
            if i - start >= RUN_LIMIT and scenes[start]["template"] != "section_title":
                out.append({"code": "template_run", "template": scenes[start]["template"], "scenes": [start, i - 1],
                            "count": i - start})
            start = i
    start = 0
    for i in range(1, len(scenes) + 1):
        if i == len(scenes) or (scenes[i]["template"] in CARD_FAMILY) != (scenes[start]["template"] in CARD_FAMILY):
            run = {s["template"] for s in scenes[start:i]}
            if i - start >= RUN_LIMIT and scenes[start]["template"] in CARD_FAMILY and len(run) > 1:
                out.append({"code": "template_run", "template": "card_family", "scenes": [start, i - 1], "count": i - start})
            start = i
    out.extend({"code": "dark_adjacent", "scenes": [s, s + 1]} for kind, s in _violations([x["template"] for x in scenes]) if kind == "dark")
    return out


# ---------------------------------------------------------------- 덱 변환


def _slide_paragraphs(slide: dict, footers: set[int] | frozenset[int]) -> list[str]:
    """슬라이드의 글 문단 (읽는 순서: box 위 -> 왼쪽, 반복 푸터 제외, 정규화). 쌓아 보여 주기 비교용."""
    texts = sorted(
        (e for i, e in enumerate(slide.get("elements") or [])
         if i not in footers and e.get("type") == "text" and isinstance(e.get("box"), list) and norm(e.get("text", ""))),
        key=lambda e: (e["box"][1], e["box"][0]),
    )  # fmt: skip
    return [p.text for e in texts for p in _paragraphs(e)]


def _is_subsequence(short: list[str], long: list[str]) -> bool:
    it = iter(long)
    return all(any(x == y for y in it) for x in short)


def build_step_slides(
    slides: list[dict], visible: list[int], footers: dict[int, set[int]], base_dir: Path | None
) -> dict[int, int]:
    """쌓아 보여 주기(애니메이션 대신 슬라이드를 복사해 한 줄씩 늘린 것)의 앞 슬라이드 -> 그 내용을 모두 가진 다음 슬라이드.

    보이는 슬라이드 순서에서 바로 다음 슬라이드가 (1) 같은 첫 문단(제목)으로 시작하고 (2) 앞 슬라이드의 문단을 순서대로
    모두 가지며 더 많고 (3) 앞 슬라이드의 그림(바이트)을 모두 가지고 (4) 앞 슬라이드에 표가 없으면, 앞 슬라이드는 건너뛴다.
    첫 슬라이드(표지 후보)는 대상이 아니다. 앞 슬라이드는 내용이 다음 슬라이드에 모두 있으므로 화면 글은 잃지 않는다.
    """
    out: dict[int, int] = {}
    for a, b in zip(visible[1:], visible[2:]):
        sa, sb = slides[a], slides[b]
        pa, pb = _slide_paragraphs(sa, footers.get(a, set())), _slide_paragraphs(sb, footers.get(b, set()))
        if not pa or len(pb) <= len(pa) or pa[0] != pb[0] or not _is_subsequence(pa, pb):
            continue
        els_a = sa.get("elements") or []
        if any(e.get("type") == "table" for e in els_a) or int((sa.get("stats") or {}).get("table_count", 0)):
            continue
        imgs_b = {_file_sha(base_dir, str(e.get("path") or "")) for e in sb.get("elements") or [] if e.get("type") == "image"}
        imgs_a = [_file_sha(base_dir, str(e.get("path") or "")) for e in els_a if e.get("type") == "image"]
        if any(h is None or h not in imgs_b for h in imgs_a):
            continue
        out[a] = b
    return out


def convert_deck(
    data: object, chooser: Chooser, base_dir: Path | None = None, style: str = "classic"
) -> tuple[list[SlideOutcome], list[dict]]:
    """(슬라이드별 결과, 역할·분량이 채워진 씬 목록). style="explainer" 이면 classic 결과를 설명형으로 옮기고 theme 을 하나로."""
    if style not in STYLES:
        raise SlidesInputError(f"style 은 {'|'.join(STYLES)} 중 하나여야 합니다")
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list) or not data["slides"]:
        raise SlidesInputError("입력은 비어 있지 않은 'slides' 배열을 가진 slides.json 이어야 합니다")
    outcomes: list[SlideOutcome] = []
    repeated = repeated_hashes(data, base_dir)
    slide_size = data.get("slide_size") if isinstance(data.get("slide_size"), dict) else None
    footers = repeated_footer_indexes(data)
    slides = list(data["slides"])
    visible = [k for k, sl in enumerate(slides) if not sl.get("hidden")]  # 숨긴 슬라이드는 슬라이드쇼처럼 건너뛴다
    steps = build_step_slides(slides, visible, footers, base_dir)
    for a, b in steps.items():  # 앞 슬라이드의 노트는 다음 슬라이드로 넘긴다 (다음 슬라이드에 이미 있으면 그대로)
        na, nb = norm(slides[a].get("notes") or ""), norm(slides[b].get("notes") or "")
        if na and na not in nb:
            slides[b] = {**slides[b], "notes": f"{slides[a].get('notes')}\n{slides[b].get('notes') or ''}".strip()}
    for k, slide in enumerate(slides):
        if slide.get("hidden"):
            outcomes.append(SlideOutcome(index=int(slide["index"])).skip("hidden_slide"))
            continue
        if k in steps:
            oc = SlideOutcome(index=int(slide["index"])).skip("build_step")
            oc.merged_into = int(slides[steps[k]]["index"])
            outcomes.append(oc)
            continue
        outcomes.append(
            analyze_slide(
                slide, is_first=k == visible[0], chooser=chooser, base_dir=base_dir, repeated=repeated,
                slide_size=slide_size, footers=frozenset(footers.get(k, ())), text_tables=style == "explainer",
            )
        )

    scenes: list[dict] = []
    owner: list[tuple[SlideOutcome, int]] = []  # 씬 -> (슬라이드 결과, 그 안의 순번)
    for oc in outcomes:
        scenes.extend(dict(s) for s in oc.scenes)
        owner.extend((oc, j) for j in range(len(oc.scenes)))
    drop_trailing_dividers(scenes, owner)
    mark_repeated_titles(scenes, owner)
    resolve_divider_sections(scenes, owner)
    promote_last_checklist(scenes, owner)
    diversify(outcomes, scenes, owner)
    if style == "explainer":
        explainerize(outcomes, scenes, owner)
        diversify_explainer(outcomes, scenes, owner)
        assign_icons_rule(scenes, owner)
    normalize_sections(scenes, owner)
    label_dividers(scenes, owner)
    assign_themes(scenes, owner)
    if style == "explainer":  # 강의 전체(표지, 구분 씬 포함)에 색 하나 + v4 벤토 배치
        for sc in scenes:
            sc["theme"] = EXPLAINER_DEFAULT_THEME
            if LAYOUT_VERSION_PPT >= 2:
                sc["layout_version"] = LAYOUT_VERSION_PPT
        v4_shape.assign_shapes(scenes)  # v4 모양: 이웃과 같은 생김새 그룹·모양이 이어지지 않게 (배치 버전 4 설명형·표지만, media/v4_shape.py)
    for oc in outcomes:
        if oc.cover_text:  # 표지 title 이 너무 길어 씬이 되지 못한 경우: 첫 씬 source_text 앞에 합친다
            if scenes:
                scenes[0]["source_text"] = " ".join([oc.cover_text, scenes[0]["source_text"]]).strip()
            else:
                oc.action, oc.reason = "skipped", "cover_only"
    for i, sc in enumerate(scenes):
        role = "intro" if i == 0 else "outro" if i == len(scenes) - 1 else "body"
        no_text = sc.get("image") and not sc["bullets"] and not sc["source_text"].strip()  # 표지가 합쳐진 뒤 기준
        if sc["template"] == DIVIDER_TEMPLATE and i > 0 and not sc["source_text"].strip():
            target = SECTION_TITLE_EMPTY_TARGET_CHARS
            owner[i][0].warnings.append({"code": "empty_divider_short", "count": 1})
        elif sc["template"] == DIVIDER_TEMPLATE:
            target = SECTION_TITLE_TARGET_CHARS["first" if i == 0 else "other"]
        else:
            target = (IMAGE_ONLY_TARGET_CHARS if no_text else TARGET_CHARS)[role]
        sc["role"], sc["target_chars"] = role, target
    if scenes and scenes[-1]["template"] == DIVIDER_TEMPLATE:  # 불변식: 구분 씬 뒤에는 항상 본문이 온다
        raise SectionTitleInvariantError("마지막 씬이 section_title 입니다 (끝 구분 씬 제거가 동작하지 않음)")
    return outcomes, scenes


def mark_repeated_titles(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """서로 다른 슬라이드의 씬이 같은 제목으로 연달아 나오면 (예: "인터뷰 내용 요약" 두 장) 구분하거나 기록한다.

    묶음의 슬라이드마다 서로 다른 부제(subtitle_to_source)가 있고 "제목 · 부제"가 제목 한도(MAX_TITLE_CHARS, 설명형 한 줄)에
    들어가면 그 슬라이드의 씬 제목을 "제목 · 부제"로 바꾼다 (title_with_subtitle). 아니면 둘째 슬라이드부터 repeated_title 만 남긴다
    (대본은 앞 장면 제목이 같으면 이어지는 장면으로 다룬다: script_gen context same_title). 구분 씬과 표지는 대상이 아니다.
    """
    i = 0
    while i < len(scenes):
        title = norm(scenes[i]["title"])
        j = i
        while j + 1 < len(scenes) and norm(scenes[j + 1]["title"]) == title and scenes[j + 1]["template"] != DIVIDER_TEMPLATE:
            j += 1
        slides: list[SlideOutcome] = []
        for k in range(i, j + 1):
            if all(owner[k][0] is not o for o in slides):
                slides.append(owner[k][0])
        if len(slides) >= 2 and scenes[i]["template"] != DIVIDER_TEMPLATE and not slides[0].cover:
            subs = [o.subtitle for o in slides]
            named = {id(o): f"{scenes[i]['title']} · {o.subtitle}" for o in slides}
            if all(subs) and len(set(subs)) == len(subs) and all(
                len(t) <= MAX_TITLE_CHARS and tb.title_fits(t) for t in named.values()
            ):
                for k in range(i, j + 1):
                    scenes[k]["title"] = named[id(owner[k][0])]
                for o in slides:
                    o.warnings.append({"code": "title_with_subtitle", "count": 1})
            else:
                for o in slides[1:]:
                    o.warnings.append({"code": "repeated_title", "count": 1})
        i = j + 1


def drop_trailing_dividers(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """끝에 오는 section_title 씬을 모두 뺀다 (뒤따르는 본문이 없는 구분 슬라이드는 말할 내용이 없다).

    구분 씬은 trailing_divider_skipped(개수 1)로 건너뛴다. 표지만 마지막이 되면 씬이 하나도 남지 않는 옛 cover_only 동작이다.
    """
    while scenes and scenes[-1]["template"] == DIVIDER_TEMPLATE:
        oc, _ = owner[-1]
        if oc.cover:
            oc.skip("cover_only")
            oc.cover = False
        else:
            oc.skip("trailing_divider_skipped", count=1)
        scenes.pop()
        owner.pop()


def resolve_divider_sections(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """label 이 없는 title_only 구분 씬의 section 을 다음 씬의 section 으로 정한다 (자기 제목은 section 이 아니다)."""
    for i in range(len(scenes) - 2, -1, -1):
        oc, _ = owner[i]
        if oc.section_deferred:
            scenes[i]["section"] = scenes[i + 1]["section"]


def section_numbers(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> list[int | None]:
    """씬마다 섹션 번호 n: 정규화된 섹션 이름의 첫 등장 순번 (1부터, 떨어져서 다시 나와도 같은 n). 표지는 None."""
    numbers: dict[str, int] = {}
    out: list[int | None] = []
    for sc, (oc, _) in zip(scenes, owner, strict=True):
        if oc.cover:
            out.append(None)
            continue
        out.append(numbers.setdefault(section_key(sc["section"]), len(numbers) + 1))
    return out


def label_dividers(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """구분 씬에 label "SECTION n · 이름"을 붙인다 (표지는 label 이 없다).

    n = section_numbers (정규화된 섹션 이름의 첫 등장 순번). 이름은 정규화 뒤의 section.
    접두사까지 포함해 MAX_LABEL_CHARS 를 넘으면 "SECTION n" 만 쓴다.
    """
    for sc, n in zip(scenes, section_numbers(scenes, owner), strict=True):
        if n is not None and sc["template"] == DIVIDER_TEMPLATE:
            label = f"SECTION {n} · {sc['section']}"
            sc["label"] = label if len(label) <= MAX_LABEL_CHARS else f"SECTION {n}"


def assign_themes(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """씬마다 팔레트 ID 를 배정한다: 섹션 번호 n 이면 PALETTE_IDS[(n-1) % 4], 표지는 burgundy.

    같은 섹션의 씬은 모두 같은 theme 이고 (구분 씬은 자기 section = 다음 씬의 section 의 n), 떨어져서 다시 나오는 같은 이름도 같다.
    burgundy 도 키를 명시한다. n 은 SlideOutcome.section_nos 에 남겨 plan.json 이 쓴다.
    """
    for oc in {id(o): o for o, _ in owner}.values():
        oc.section_nos = [None] * len(oc.scenes)
    for sc, (oc, j), n in zip(scenes, owner, section_numbers(scenes, owner), strict=True):
        sc["theme"] = COVER_THEME if n is None else PALETTE_IDS[(n - 1) % len(PALETTE_IDS)]
        oc.section_nos[j] = n


def build_plan(outcomes: list[SlideOutcome], scenes: list[dict], llm_info: dict, style: str = "classic") -> dict:
    slides = []
    explainer = style == "explainer"
    cursor = 0
    for oc in outcomes:
        n = len(oc.scenes)
        idxs = list(range(cursor, cursor + n))
        cursor += n
        entry: dict = {"index": oc.index, "action": oc.action}
        if oc.reason:
            entry["reason"] = oc.reason
        if oc.merged_into is not None:
            entry["merged_into"] = oc.merged_into
        entry["scenes"] = n
        if idxs:
            entry["scene_indexes"] = idxs
            entry["roles"] = [scenes[i]["role"] for i in idxs]
            entry["templates"] = [scenes[i]["template"] for i in idxs]
            entry["template_reasons"] = oc.reasons
            entry["template_adjust"] = oc.adjust
            entry["section_numbers"] = oc.section_nos  # 섹션 번호 n (표지는 null). 섹션 이름은 넣지 않는다
            entry["themes"] = [scenes[i]["theme"] for i in idxs]
            metas = [oc.meta.get(j) for j in range(n)]
            entry["template_rejects"] = [m.rejects if m else [] for m in metas]  # 신호는 있으나 자격 미달인 사유 (코드만)
            entry["template_candidates"] = [[c.template for c in m.cands] if m else [scenes[idxs[j]]["template"]]
                                            for j, m in enumerate(metas)]
            entry["notes_used"] = oc.notes_used
            if explainer:  # 설명형 기록 (코드와 아이콘 이름만, 본문 없음)
                entry["explainer_from"] = oc.ex_from
                entry["explainer_rejects"] = oc.ex_rejects
                entry["explainer_candidates"] = [[c.template for c in m.ex_cands] if m else [] for m in metas]
                entry["explainer_adjust"] = oc.ex_adjust
                entry["icons"] = [scenes[i].get("icons") if scenes[i]["template"] in ICON_TEMPLATES else None for i in idxs]
                entry["icon_source"] = oc.icon_source
        if oc.image:
            entry["image"] = oc.image
        entry["warnings"] = oc.warnings
        entry["shortened_keywords"] = oc.shortened
        slides.append(entry)
    warnings = []
    if len(scenes) > DEFAULT_MAX_SCENES:
        warnings.append({"code": "exceeds_script_gen_default_max", "scenes": len(scenes), "max": DEFAULT_MAX_SCENES})
    if len(scenes) == 1:
        warnings.append({"code": "single_scene_is_intro_only"})
    trailing = sum(1 for o in outcomes if o.reason == "trailing_divider_skipped")
    if trailing:
        warnings.append({"code": "trailing_divider_skipped", "count": trailing})
    warnings.extend(template_runs(scenes))
    warnings.extend(v4_shape.shape_repeats(scenes))  # 피할 수 없던 v4 이웃 반복 (v4_shape_repeat 같은 모양 | v4_group_repeat 같은 그룹)
    plan = {
        "constants": {
            "skip_empty_shape_threshold": SKIP_EMPTY_SHAPE_THRESHOLD,
            "max_bullets_per_scene": MAX_ITEMS,
            "max_prose_bullets": PROSE_MAX_ITEMS,
            "code_slide": {"min_units": CODE_MIN_UNITS, "min_ratio": CODE_MIN_RATIO, "temporary": True},
            "image": {
                "min_short_px": IMAGE_MIN_SHORT_PX,
                "min_area_ratio": IMAGE_MIN_AREA_RATIO,
                "logo_min_slides": IMAGE_LOGO_MIN_SLIDES,
                "max_captions": IMAGE_MAX_CAPTIONS,
                "image_only_target_chars": IMAGE_ONLY_TARGET_CHARS,
                "weak_criteria": True,  # 샘플 한 개에 맞춘 약한 기준
            },
            "body_filter": {  # 본문에서 장식으로 버리는 기준 (is_decoration)
                "decor_max_chars": DECOR_MAX_CHARS,
                "keep_two_char_words": True,  # 한글·영문 글자로만 된 2글자 텍스트는 버리지 않는다
                "arrow_glyph_count": len(ARROW_GLYPHS),
            },
            "template_selection": {
                "steps_title_keywords": len(STEPS_TITLE_KEYWORDS),
                "cards_short_max_chars": CARDS_SHORT_MAX_CHARS,
                "cards_short_min_items": CARDS_SHORT_MIN_ITEMS,
                "run_limit": RUN_LIMIT,
                "priority": ["image_focus", "steps", "checklist", "definition", "big_statement", "cards", "title_bullets"],
                "checklist": {  # 자르지 않고 자격을 따진다: 원문이 item_chars 이하일 때만
                    "title_keywords": len(CHECKLIST_TITLE_KEYWORDS),
                    "min_items": TEMPLATES["checklist"].min_items,
                    "max_items": TEMPLATES["checklist"].max_items,
                    "item_max_chars": TEMPLATES["checklist"].max_chars(0),
                },
                "definition": {"term_max_chars": TEMPLATES["definition"].max_chars(0),
                               "def_max_chars": TEMPLATES["definition"].max_chars(1)},
                "big_statement": {"max_chars": TEMPLATES["big_statement"].max_chars(0)},
                "families": {"dark": sorted(DARK_FAMILY), "card": sorted(CARD_FAMILY)},
                "strong_reasons": list(STRONG_REASONS),
            },
            "theme": {"palette_ids": list(PALETTE_IDS), "cover": COVER_THEME},  # 섹션 번호 n -> palette_ids[(n-1) % len]
            "section_title": {  # 표지와 title_only 구분 슬라이드. label 과 제목 글자는 plan 에 남기지 않는다
                "cover_title_max_chars": COVER_TITLE_MAX_CHARS,
                "label_max_chars": MAX_LABEL_CHARS,
                "target_chars": SECTION_TITLE_TARGET_CHARS,
                "warning_codes": ["cover_title_too_long", "trailing_divider_skipped", *SECTION_TITLE_SKIP_CODES[:2]],
            },
            "max_keyword_chars": MAX_BULLET_CHARS,
            "target_chars": TARGET_CHARS,
            "aux_prefix_count": len(AUX_PREFIXES),
        },
        "llm": llm_info,
        "summary": {
            "slides": len(outcomes),
            "converted": sum(1 for o in outcomes if o.action == "converted"),
            "merged": sum(1 for o in outcomes if o.action == "merged_into_intro"),
            "skipped": sum(1 for o in outcomes if o.action == "skipped"),
            "scenes": len(scenes),
            "image_scenes": sum(1 for s in scenes if s.get("image")),
        },
        "section_merged_count": sum(o.section_merged for o in outcomes),
        "template_counts": {name: sum(1 for s in scenes if s["template"] == name) for name in TEMPLATES
                            if any(s["template"] == name for s in scenes)},
        "warnings": warnings,
        "slides": slides,
    }
    if explainer:  # classic plan.json 은 바이트까지 그대로 (이 키들이 없다)
        plan["style"] = "explainer"
        plan["constants"]["explainer"] = {
            "map": {k: list(v) for k, v in EXPLAINER_MAP.items()},
            "keep": list(EXPLAINER_KEEP),
            "theme": EXPLAINER_DEFAULT_THEME,
            "callout_badges": CALLOUT_BADGES,
            "warn_signal_count": len(WARN_SIGNALS),
            "run_limit": RUN_LIMIT,
            "icon_rule": {"min_ko_chars": icon_pick.MIN_KO_CHARS, "ambiguous_ko_count": len(icon_pick.AMBIGUOUS_KO)},
        }
        rejects: list[list[str]] = []
        for oc in outcomes:
            rejects.extend(oc.ex_rejects[: len(oc.scenes)])
        plan["summary"]["explainer"] = explainer_summary(scenes, rejects)
    return plan


def relabel_icons_with_llm(out_dir: Path, llm: LLMProvider, say: Callable[[str], None] = print) -> dict:
    """설명형 scenes_input.json 의 아이콘을 LLM 한 번 호출로 다시 고르고 plan.json 의 icons, icon_source 도 고친다.

    이름은 허용 목록 안에서만 (밖이면 null). 호출이 실패하면 규칙 결과를 그대로 두고 icon_source 를 rule_fallback 으로.
    반환: {"icon_calls", "icon_items", "icon_outside_catalog", "icon_fallback"} (plan.json llm 에도 같은 값).
    """
    scenes_path, plan_path = Path(out_dir) / "scenes_input.json", Path(out_dir) / "plan.json"
    scenes = json.loads(scenes_path.read_text(encoding="utf-8"))["scenes"]
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    items = icon_items(scenes)
    info = {"icon_calls": 0, "icon_items": len(items), "icon_outside_catalog": 0, "icon_fallback": False}
    if items:
        info["icon_calls"] = 1
        try:
            picks, outside = icon_pick.llm_icons(llm, items)
            info["icon_outside_catalog"] = outside
            source = "llm"
        except LLMError as e:
            say(f"아이콘 고르기 호출 실패, 규칙 결과를 씀 ({type(e).__name__})")
            picks, source, info["icon_fallback"] = None, "rule_fallback", True
        for i, sc in enumerate(scenes):
            if sc["template"] in ICON_TEMPLATES and picks is not None:
                sc["icons"] = [picks.get(f"{i + 1}.{k + 1}") for k in range(len(sc["bullets"]))]
        for entry in plan["slides"]:
            for j, i in enumerate(entry.get("scene_indexes", [])):
                if scenes[i]["template"] in ICON_TEMPLATES:
                    entry["icons"][j] = scenes[i]["icons"]
                    entry["icon_source"][j] = source
    plan["llm"].update(info)
    validate_slides({"scenes": scenes})
    scenes_path.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def run_slides_to_scenes(
    input_path: Path,
    out_dir: Path,
    *,
    llm: LLMProvider | None,
    model_label: str,
    max_calls: int | None = DEFAULT_MAX_SCENES,
    say: Callable[[str], None] = print,
    style: str = "classic",
    icon_llm: LLMProvider | None = None,
) -> dict:
    """llm=None 이면 규칙 기반만 (외부 호출 0회). max_calls: LLM 후보 고르기 호출 상한 (슬라이드 수 기준).

    style="explainer": 설명형으로 옮긴다. icon_llm 이 있으면 아이콘을 덱 하나에 한 번 호출로 고른다 (없으면 규칙).
    """
    try:
        data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SlidesInputError(f"입력 파일을 읽을 수 없습니다: {type(e).__name__}") from None

    base_dir = Path(input_path).parent  # 그림(media/...)은 slides.json 옆에 있다
    dry = Chooser(dry=True)
    convert_deck(data, dry, base_dir, style)  # 호출 없이 LLM 이 필요한 슬라이드 수만 센다
    n_slides = len(data["slides"])
    if llm is None:
        say(f"슬라이드 {n_slides}장, 모델 mock(규칙 기반), 외부 호출 0회")
    else:
        if max_calls is not None and dry.eligible > max_calls:
            raise SlidesLimitError(
                f"LLM 후보 고르기 {dry.eligible}회가 상한 {max_calls}회를 넘어 호출하지 않았습니다 (--max-scenes로 변경)"
            )
        say(f"슬라이드 {n_slides}장, 모델 {model_label}, 후보 고르기 예상 호출 {dry.eligible}회")
    if style == "explainer" and icon_llm is not None:
        say("설명형: 아이콘 고르기 예상 호출 1회")

    chooser = Chooser(llm)
    outcomes, scenes = convert_deck(data, chooser, base_dir, style)
    for oc in outcomes:
        extra = ""
        if oc.reason == "complex_shapes":
            w = oc.warnings[0]
            extra = f" (경고: 도형 {w['empty_shape_count']}개 >= 기준 {w['threshold']}개)"
        if oc.action == "skipped":
            say(f"슬라이드 {oc.index} 건너뜀: {oc.reason}{extra}")
        elif oc.action == "merged_into_intro":
            say(f"슬라이드 {oc.index}: 표지, 첫 씬 source_text 에 합침")
        elif oc.warnings:
            say(f"슬라이드 {oc.index} 경고: " + ", ".join(w["code"] for w in oc.warnings))
    if not scenes:
        raise SlidesInputError("변환된 씬이 없습니다 (모든 슬라이드를 건너뜀)")

    plan = build_plan(outcomes, scenes, {"model": model_label, "calls": chooser.calls, "eligible": chooser.eligible}, style)
    out_dir.mkdir(parents=True, exist_ok=True)
    for sc in scenes:  # 그림은 이 단계의 <out>/media/ 로 복사하고 JSON 에는 상대경로만 둔다
        if sc.get("image"):
            sc["image"] = copy_into(base_dir, sc["image"], out_dir)
    (out_dir / "scenes_input.json").write_text(
        json.dumps({"scenes": scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    validate_slides({"scenes": scenes})  # script_gen 입력 검증 (실패하면 예외)
    if style == "explainer" and icon_llm is not None:
        relabel_icons_with_llm(out_dir, icon_llm, say)
        plan = json.loads((out_dir / "plan.json").read_text(encoding="utf-8"))
    return plan


def icon_settings(settings):  # noqa: ANN001, ANN201
    """아이콘 고르기 호출용 설정: 허용 목록이 들어가므로 입력·출력 상한만 넓힌다 (모델, 캐시는 같다)."""
    return settings.model_copy(update={
        "llm_max_input_chars": max(settings.llm_max_input_chars, ICON_LLM_MAX_INPUT_CHARS),
        "llm_max_tokens": max(settings.llm_max_tokens, ICON_LLM_MAX_TOKENS),
    })  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.slides_to_scenes", description="slides.json -> scenes_input.json")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--model", help="모델 ID (기본: 설정 LLM_MODEL)")
    ap.add_argument("--style", choices=STYLES, default="classic", help="explainer 는 설명형 템플릿으로 옮긴다 (기본 classic)")
    ap.add_argument(
        "--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help="real 모드 LLM 후보 고르기 호출 상한 (기본 10)"
    )
    args = ap.parse_args(argv)
    try:
        if args.llm == "real":
            settings = get_settings().model_copy(update={"provider_mode": "real"})
            if args.model:
                settings = settings.model_copy(update={"llm_model": args.model})
            llm: LLMProvider | None = get_llm(settings)
            label, limit = settings.llm_model, args.max_scenes
            icon_llm = get_llm(icon_settings(settings)) if args.style == "explainer" else None
        else:
            llm, label, limit, icon_llm = None, "mock", None, None
        run_slides_to_scenes(args.input, args.out, llm=llm, model_label=label, max_calls=limit, style=args.style,
                             icon_llm=icon_llm)  # fmt: skip
    except (SlidesInputError, SlidesLimitError, ScriptInputError, LLMError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'scenes_input.json'}, {args.out / 'plan.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
