"""media.page_reader + pipeline.sources 의 AI 읽기 결과 반영 (스텁 LLM, 실제 호출 없음)."""

import json
import logging
import shutil
from pathlib import Path

import pytest

from api.doc_flow import input_notices
from media import page_reader as PR
from pipeline import sources as S
from test_sources import make_pdf, needs_pdftotext

needs_poppler = pytest.mark.skipif(shutil.which("pdftoppm") is None or shutil.which("pdfinfo") is None, reason="poppler 없음")


class StubLLM:
    model = "stub-model"

    def __init__(self, fail_on_call=None, wrong_pages=False):
        self.calls = []
        self.fail_on_call = fail_on_call
        self.wrong_pages = wrong_pages

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        self.calls.append({"prompt": prompt, "n": len(images or []), "timeout": timeout, "paths": list(images or [])})
        if self.fail_on_call == len(self.calls):
            raise RuntimeError("boom")
        first = int(prompt.split("문서의 ")[1].split("쪽부터")[0])
        last = int(prompt.split("쪽부터 ")[1].split("쪽까지")[0])
        nos = list(range(first, last + 1))
        if self.wrong_pages:
            nos = nos[:-1] + [last + 7]
        return schema(pages=[{"page": n, "text": f"## 제목 {n}\n본문 내용입니다 {n} " + "가나다라마바사 " * 10} for n in nos])


def scan(tmp_path, n, name="scan.pdf"):
    return make_pdf(tmp_path / name, [None] * n)


@needs_poppler
def test_bundles_of_five_progress_and_file_format(tmp_path):
    pdf, rd, llm, seen = scan(tmp_path, 12), tmp_path / "read", StubLLM(), []
    out = PR.read_pdf_pages(pdf, rd, llm, on_progress=lambda a, b: seen.append((a, b)))
    assert [c["n"] for c in llm.calls] == [5, 5, 2]
    assert all(c["timeout"] == 180.0 for c in llm.calls)
    assert seen == [(0, 12), (5, 12), (10, 12), (12, 12)]
    saved = json.loads((rd / f"{PR.pdf_sha256(pdf)}.json").read_text(encoding="utf-8"))
    assert saved == out
    assert set(saved) == {"sha256", "pages", "model", "prompt_version", "truncated"}
    assert [p["page"] for p in saved["pages"]] == list(range(1, 13))
    assert saved["model"] == "stub-model" and saved["prompt_version"] == PR.PROMPT_VERSION and saved["truncated"] is False
    assert not list(rd.glob("*.partial.json")) and not list(rd.glob("*.tmp"))


@needs_poppler
def test_page_number_mismatch_rejected_for_that_bundle(tmp_path):
    with pytest.raises(PR.PageReadError) as e:
        PR.read_pdf_pages(scan(tmp_path, 3), tmp_path / "read", StubLLM(wrong_pages=True))
    assert e.value.code == "page_mismatch"
    assert not list((tmp_path / "read").glob("*.json"))


@needs_poppler
def test_page_limit_truncates(tmp_path):
    llm = StubLLM()
    out = PR.read_pdf_pages(scan(tmp_path, 8), tmp_path / "read", llm, max_pages=6)
    assert out["truncated"] is True and len(out["pages"]) == 6
    assert [c["n"] for c in llm.calls] == [5, 1]
    assert PR.MAX_PAGES == 60 and PR.TRUNCATED_CODE == "pdf_pages_truncated"


@needs_poppler
def test_resume_reuses_finished_bundles(tmp_path):
    pdf, rd = scan(tmp_path, 11), tmp_path / "read"
    first = StubLLM(fail_on_call=2)
    with pytest.raises(RuntimeError):
        PR.read_pdf_pages(pdf, rd, first)
    assert len(first.calls) == 2  # 자동 재호출 없음
    second = StubLLM()
    out = PR.read_pdf_pages(pdf, rd, second)
    assert [c["prompt"].split("문서의 ")[1][:2] for c in second.calls] == ["6쪽", "11"]
    assert len(out["pages"]) == 11
    third = StubLLM()
    assert PR.read_pdf_pages(pdf, rd, third) == out and third.calls == []  # 끝난 결과는 다시 부르지 않음


@needs_poppler
def test_no_paths_or_images_in_logs_errors_and_temp_cleanup(tmp_path, caplog):
    pdf, llm = scan(tmp_path, 2), StubLLM()
    caplog.set_level(logging.DEBUG)
    PR.read_pdf_pages(pdf, tmp_path / "read", llm)
    assert not any(Path(p).exists() for c in llm.calls for p in c["paths"])  # 임시 이미지는 지워짐
    assert str(tmp_path) not in caplog.text
    with pytest.raises(PR.PageReadError) as e:
        PR.read_pdf_pages(scan(tmp_path, 3, "b.pdf"), tmp_path / "read2", StubLLM(wrong_pages=True))
    msg = str(e.value)
    assert str(tmp_path) not in msg and ".jpg" not in msg and "pageread-" not in msg


@needs_poppler
@needs_pdftotext
def test_sources_use_read_result_and_warn(tmp_path):
    pdf = scan(tmp_path, 3)
    rd = tmp_path / "out" / "read"
    PR.read_pdf_pages(pdf, rd, StubLLM())
    data = S.build_sources([pdf], root=tmp_path, read_dir=rd)
    assert len(data["sources"]) == 1
    src = data["sources"][0]
    assert {c["loc"]["page"] for c in src["chunks"]} == {1, 2, 3}
    assert all(":p" in c["id"] for c in src["chunks"])
    w = [x for x in data["warnings"] if x["code"] == "pdf_read_by_ai"]
    assert len(w) == 1 and w[0]["file"] == "scan.pdf" and "3쪽" in w[0]["detail"]
    # 안내(notices)에 나온다
    notices = input_notices(data, lambda n: n, {})
    assert {"code": "pdf_read_by_ai", "files": ["scan.pdf"]} in notices


@needs_poppler
@needs_pdftotext
def test_sources_identical_without_read_result(tmp_path):
    pdf = scan(tmp_path, 2)
    plain = S.build_sources([pdf], root=tmp_path)
    for rd in (None, tmp_path / "nothing"):
        assert json.dumps(S.build_sources([pdf], root=tmp_path, read_dir=rd), sort_keys=True) == json.dumps(plain, sort_keys=True)
    assert plain["sources"] == [] and plain["warnings"][0]["code"] == "pdf_no_text"
    # write_sources 도 읽기 결과가 없으면 같은 결과
    out = S.write_sources([pdf], tmp_path / "o", root=tmp_path)
    assert json.loads(out.read_text(encoding="utf-8")) == plain
