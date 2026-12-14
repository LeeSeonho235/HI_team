"""E2E 시험 자료를 만든다: 2장짜리 PPT 와 짧은 TXT (이 폴더에 쓴다).

실행 (저장소 루트에서): server/.venv/bin/python e2e/fixtures/make_fixtures.py
만든 파일은 커밋한다 (테스트는 이 스크립트를 부르지 않고 만든 파일을 그대로 올린다).
문장은 모두 시험용으로 직접 쓴 가상의 내용이다 (실제 기관·저작물과 관계없다).
다시 만들면 zip 안의 시각 때문에 바이트는 달라질 수 있지만 내용은 같다.
"""

from datetime import datetime
from pathlib import Path

from pptx import Presentation

HERE = Path(__file__).resolve().parent
PPTX_NAME = "e2e_two_slides.pptx"
TXT_NAME = "e2e_short_doc.txt"
FIXED_TIME = datetime(2026, 1, 1, 0, 0, 0)

# 슬라이드 2장: 제목 장 + 글머리표 장
TITLE = "가상 동네 도서관 이용 안내"
SUBTITLE = "처음 오는 사람을 위한 짧은 소개"
BULLET_TITLE = "책 빌리기 순서"
BULLETS = [
    "회원증을 무인 대출기에 올린다",
    "빌릴 책을 받침대에 놓는다",
    "반납 날짜가 적힌 영수증을 받는다",
]

TXT = """가상 동네 도서관 이용 안내

이 글은 E2E 시험용으로 직접 쓴 가상의 도서관 안내다. 실제 기관과 관계없다.

회원증 만들기

회원증은 1층 안내 데스크에서 만든다. 신분증을 보여 주면 5분 안에 받을 수 있다.

책 빌리기

한 사람이 한 번에 다섯 권까지 빌린다. 대출 기간은 14일이고 한 번 연장할 수 있다.

반납하기

문이 닫힌 시간에는 정문 옆 반납함에 넣는다. 늦게 반납하면 늦은 날만큼 대출이 멈춘다.
"""


def make_pptx(path: Path) -> None:
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[0])  # 제목 슬라이드
    first.shapes.title.text = TITLE
    first.placeholders[1].text = SUBTITLE
    second = prs.slides.add_slide(prs.slide_layouts[1])  # 제목 + 내용
    second.shapes.title.text = BULLET_TITLE
    body = second.placeholders[1].text_frame
    body.text = BULLETS[0]
    for line in BULLETS[1:]:
        body.add_paragraph().text = line
    props = prs.core_properties
    props.title, props.author, props.last_modified_by = TITLE, "e2e", "e2e"
    props.created = props.modified = FIXED_TIME
    prs.save(path)


def main() -> None:
    make_pptx(HERE / PPTX_NAME)
    (HERE / TXT_NAME).write_text(TXT, encoding="utf-8")
    print(f"wrote {PPTX_NAME}, {TXT_NAME}")


if __name__ == "__main__":
    main()
