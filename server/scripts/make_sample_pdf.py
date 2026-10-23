"""samples/sources/security_rules.md 로 글이 있는 시험용 PDF(samples/sources/security_rules.pdf)를 만든다.

결과 PDF 는 저장소에 커밋되어 있다. 원본 MD 를 고쳤을 때만 다시 실행한다.
서버의 LibreOffice 에는 Writer 가 없어서(Impress·Draw 만 있음) MD 의 `## ` 구역마다 슬라이드 한 장을
python-pptx 로 만든 뒤 Impress 로 PDF 를 만든다. 쪽 = 구역 하나. 외부 호출 없음.
필요: LibreOffice(soffice), 한글 폰트(Nanum 또는 Noto CJK).

사용 (저장소 루트에서): server/.venv/bin/python server/scripts/make_sample_pdf.py
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Pt

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "samples" / "sources" / "security_rules.md"
DEST = ROOT / "samples" / "sources" / "security_rules.pdf"
FONT = "NanumGothic"  # 한글·영문·문장부호를 한 글꼴로 (섞이면 pdftotext 가 "규정이다 ." 처럼 띄어 쓴다)


def sections(md: str) -> list[tuple[str, list[str]]]:
    """`# `/`## ` 줄마다 새 구역. 나머지 줄은 마크다운 기호(###, **, >)만 떼고 그대로 둔다."""
    out: list[tuple[str, list[str]]] = []
    for line in md.splitlines():
        if line.startswith("# ") or line.startswith("## "):
            out.append((line.lstrip("#").strip(), []))
        elif out and line.strip():
            out[-1][1].append(line.lstrip("#> ").replace("**", "").strip())
    return out


def _set_font(run, size: int, bold: bool = False) -> None:
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", FONT)


def build_pptx(path: Path) -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(595), Pt(842)  # A4 세로
    layout = prs.slide_layouts[6]  # 빈 화면
    for title, lines in sections(SRC.read_text(encoding="utf-8")):
        slide = prs.slides.add_slide(layout)
        box = slide.shapes.add_textbox(Pt(50), Pt(50), Pt(495), Pt(740))
        tf = box.text_frame
        tf.word_wrap = True
        tf.text = title
        _set_font(tf.paragraphs[0].runs[0], 18, bold=True)
        for line in lines:
            p = tf.add_paragraph()
            p.text = line
            _set_font(p.runs[0], 11)
            p.space_before = Pt(8)
    prs.save(str(path))


def main() -> int:
    with tempfile.TemporaryDirectory() as work:
        w = Path(work)
        pptx = w / "security_rules.pptx"
        build_pptx(pptx)
        subprocess.run(
            ["soffice", "--headless", f"-env:UserInstallation=file://{w}/profile",
             "--convert-to", "pdf", "--outdir", str(w), str(pptx)],
            check=True, capture_output=True, timeout=180,
        )  # fmt: skip
        shutil.move(str(w / "security_rules.pdf"), DEST)
    print(f"wrote {DEST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
