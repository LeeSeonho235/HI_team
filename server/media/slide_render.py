"""원본 슬라이드 그림 만들기 (slide_image 씬용): PPTX -> PDF (LibreOffice) -> 슬라이드별 PNG (pdftoppm).

표·도형이 많아 다시 그리기 어려운 슬라이드만 그린다 (pipeline.import_ 가 고른 번호). 외부 호출 없음, 서버에서 실행.
- LibreOffice 는 사용자 프로필을 임시 폴더에 따로 만들어 다른 실행과 충돌하지 않게 한다.
- 숨긴 슬라이드도 PDF 에 넣어(ExportHiddenSlides) 쪽 번호 = 슬라이드 번호가 되게 한다. 쪽 수가 슬라이드 수와 다르면 그리지 않는다.
- 실패(프로그램 없음, 시간 초과, 변환 실패)는 예외가 아니라 빈 결과와 이유로 돌려준다: 그 슬라이드는 예전처럼 건너뛴다.
- 글꼴: 서버에 맑은 고딕이 없어 LibreOffice 가 다른 한글 글꼴(나눔, Noto CJK)로 바꿔 그린다. 줄바꿈이 원본과 조금 다를 수 있다.
"""

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from core.proc import child_env

SLIDE_PX = 1920  # 그림 폭 (renderer 캔버스와 같다)
CONVERT_TIMEOUT_SEC = 240
PAGE_TIMEOUT_SEC = 60
PDF_FILTER = "pdf:impress_pdf_Export:" + json.dumps({"ExportHiddenSlides": {"type": "boolean", "value": "true"}})


@dataclass
class SlideRenderResult:
    images: dict[int, str] = field(default_factory=dict)  # 슬라이드 번호(1부터) -> out_dir 기준 상대경로 media/slide_NN.png
    reason: str | None = None  # 하나도 못 그렸을 때 이유 (코드)


def _pdf_pages(pdf: Path) -> int | None:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=PAGE_TIMEOUT_SEC, env=child_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if line.startswith("Pages:"):
            return int(line.split()[1])
    return None


def render_slide_pngs(pptx: Path, out_dir: Path, slides: list[int], slide_count: int) -> SlideRenderResult:
    """slides(1부터) 번호의 슬라이드를 out_dir/media/slide_NN.png 로 그린다."""
    res = SlideRenderResult()
    if not slides:
        return res
    soffice, pdftoppm = shutil.which("soffice"), shutil.which("pdftoppm")
    if not soffice or not pdftoppm:
        res.reason = "renderer_missing"
        return res
    with tempfile.TemporaryDirectory(prefix="slide_render_") as tmp:
        work = Path(tmp)
        src = work / "deck.pptx"
        shutil.copyfile(pptx, src)
        cmd = [soffice, f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless", "--norestore",
               "--convert-to", PDF_FILTER, "--outdir", str(work), str(src)]  # fmt: skip
        try:
            subprocess.run(cmd, capture_output=True, timeout=CONVERT_TIMEOUT_SEC, check=False, env=child_env())
        except (OSError, subprocess.TimeoutExpired):
            res.reason = "convert_failed"
            return res
        pdf = work / "deck.pdf"
        if not pdf.is_file():
            res.reason = "convert_failed"
            return res
        if _pdf_pages(pdf) != slide_count:  # 쪽 번호와 슬라이드 번호가 맞지 않으면 엉뚱한 그림이 들어가므로 쓰지 않는다
            res.reason = "page_count_mismatch"
            return res
        (out_dir / "media").mkdir(parents=True, exist_ok=True)
        for n in sorted(set(slides)):
            rel = f"media/slide_{n:02d}.png"
            prefix = work / f"p{n}"
            try:
                subprocess.run([pdftoppm, "-png", "-singlefile", "-f", str(n), "-l", str(n), "-scale-to-x", str(SLIDE_PX),
                                "-scale-to-y", "-1", str(pdf), str(prefix)],
                               capture_output=True, timeout=PAGE_TIMEOUT_SEC, check=False, env=child_env())  # fmt: skip
            except (OSError, subprocess.TimeoutExpired):
                continue
            png = prefix.with_suffix(".png")
            if png.is_file():
                shutil.move(str(png), out_dir / rel)
                res.images[n] = rel
        if not res.images:
            res.reason = "page_render_failed"
    return res
