"""pipeline.sources / media.source_parse: 참고 자료 → sources.json (외부 호출 없음)."""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from media.source_parse import CHUNK_MAX, SourceReadError, decode_text, markdown_sections, pack, text_sections
from pipeline import sources as S

SERVER = Path(__file__).resolve().parents[1]
SAMPLES = SERVER.parent / "samples"
SRC_DIR = SAMPLES / "sources"
GOOD = SAMPLES / "good_deck.pptx"

needs_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext 없음")


def make_pdf(path: Path, pages: list[str | None]) -> Path:
    """우리가 쓴 영문 글로 아주 작은 PDF 를 만든다. None 쪽은 글 없이 사각형만 (스캔본 흉내)."""
    objs: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        if text is None:
            stream = b"0 0 0 rg 72 72 400 600 re f"
        else:
            lines = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in text.split("\n")]
            body = " T* ".join(f"({ln}) Tj" for ln in lines)
            stream = f"BT /F1 12 Tf 14 TL 72 720 Td {body} ET".encode()
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {5 + 2 * i} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for no, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % no + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def build(paths, root, **limits):
    return S.build_sources([Path(p) for p in paths], root=root, limits=S.Limits(**limits) if limits else None)


def codes(data):
    return [w["code"] for w in data["warnings"]]


# ---------- TXT / MD ----------


def test_markdown_heading_path_and_lines():
    md = "# 제목\n\n머리말\n\n## 1. 가\n\n가 본문 첫째\n\n가 본문 둘째\n\n### 1.1 나\n\n```\n# 코드 속 샵\n```\n\n## 2. 다\n\n다 본문\n"
    pieces = pack(markdown_sections(md))
    assert [p.heading for p in pieces] == ["제목", "제목 > 1. 가", "제목 > 1. 가 > 1.1 나", "제목 > 2. 다"]
    assert [p.loc for p in pieces] == [{"line": 3}, {"line": 7}, {"line": 13}, {"line": 19}]
    assert pieces[1].text == "가 본문 첫째\n\n가 본문 둘째"
    assert "# 코드 속 샵" in pieces[2].text  # 코드 블록 안의 # 은 제목이 아니다
    assert all("##" not in p.text for p in pieces)  # 제목 줄은 글에 넣지 않는다


def test_markdown_sample(tmp_path):
    data = build([SRC_DIR / "security_rules.md"], SAMPLES)
    (src,) = data["sources"]
    assert src["kind"] == "md" and src["encoding"] == "utf-8" and data["warnings"] == []
    assert len(src["chunks"]) >= 10
    rules = "\n".join(c["text"] for c in src["chunks"])
    for rule in ("90일마다", "모래톡", "노란 스티커", "MS-GUEST", "파쇄함 B", "승인 번호"):
        assert rule in rules
    assert all(c["char_count"] <= CHUNK_MAX for c in src["chunks"])


def test_txt_headings_and_trailing_short_line_kept():
    secs = text_sections("요약\n\n본문 문장입니다.\n\n둘째 제목\n\n둘째 본문.\n\n끝")
    assert [(s.heading, [p.text for p in s.paras]) for s in secs] == [
        ("요약", ["본문 문장입니다."]),
        ("둘째 제목", ["둘째 본문."]),
        (None, ["끝"]),  # 본문 없는 '제목' 은 버리지 않고 글로 남긴다
    ]


def test_txt_cp949_sample():
    data = build([SRC_DIR / "security_rules_cp949.txt"], SAMPLES)
    (src,) = data["sources"]
    assert src["kind"] == "txt" and src["encoding"] == "cp949"
    assert codes(data) == ["encoding_fallback"] and data["warnings"][0]["source"] == src["id"]
    assert "90일마다" in "".join(c["text"] for c in src["chunks"])


@pytest.mark.parametrize(
    "raw,enc",
    [
        ("가나다".encode("utf-8"), "utf-8"),
        (b"\xef\xbb\xbf" + "가나다".encode("utf-8"), "utf-8"),
        ("가나다 똠방각하".encode("cp949"), "cp949"),
        ("가나다".encode("euc-kr"), "cp949"),  # EUC-KR 바이트는 상위 집합인 CP949 로 먼저 읽힌다 (같은 글)
    ],
)
def test_decode_order(raw, enc):
    text, used = decode_text(raw)
    assert used == enc and text.startswith("가나다")


def test_decode_failed_and_crlf(tmp_path):
    with pytest.raises(SourceReadError) as e:
        decode_text(b"\x00\x01\x02binary")
    assert e.value.code == "decode_failed"
    assert decode_text(b"a\r\nb\rc")[0] == "a\nb\nc"
    bad = tmp_path / "bin.txt"
    bad.write_bytes(b"\x00\xff\x00")
    data = build([bad], tmp_path)
    assert data["sources"] == [] and codes(data) == ["decode_failed"]


@pytest.mark.parametrize("content", [b"", b"   \n\n\t\n"])
def test_empty_file(tmp_path, content):
    f = tmp_path / "empty.md"
    f.write_bytes(content)
    data = build([f], tmp_path)
    assert data["sources"] == [] and codes(data) == ["empty_source"]


def test_long_paragraph_split_keeps_whitespace():
    sent = "가" * 300 + "다."
    para = f"{sent} {sent}\n{sent}"  # 문장 사이 공백 하나, 줄바꿈 하나
    pieces = pack(text_sections(para + "\n\n" + "나" * 2000 + "."))
    assert [len(p.text) for p in pieces] == [302 * 2 + 1, 302, 800, 800, 401]
    assert pieces[0].text == f"{sent} {sent}"  # 원문 공백 그대로, 자른 자리만 뗌
    assert all(p.loc == {"line": 1} for p in pieces[:2]) and all(p.loc == {"line": 4} for p in pieces[2:])


# ---------- PDF ----------


@needs_pdftotext
def test_pdf_pages(tmp_path):
    pdf = make_pdf(tmp_path / "rules.pdf", ["Visitor Rules\nGuests use the MS-GUEST network only.", "Shred bin B is blue."])
    data = build([pdf], tmp_path)
    (src,) = data["sources"]
    assert src["kind"] == "pdf" and src["pages"] == 2 and data["warnings"] == []
    assert [(c["id"].split(":", 1)[1], c["loc"], c["heading"]) for c in src["chunks"]] == [
        ("p1:1", {"page": 1}, "Visitor Rules"),
        ("p2:1", {"page": 2}, None),
    ]
    assert "MS-GUEST" in src["chunks"][0]["text"]


@needs_pdftotext
def test_pdf_scanned_like_is_skipped(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [None, None, "p3"])
    data = build([pdf], tmp_path)
    assert data["sources"] == [] and codes(data) == ["pdf_no_text"]


@needs_pdftotext
def test_pdf_page_limit(tmp_path):
    pdf = make_pdf(tmp_path / "many.pdf", [f"Page {i} has enough words to count as text." for i in range(1, 6)])
    data = build([pdf], tmp_path, pdf_max_pages=3)
    (src,) = data["sources"]
    assert src["pages"] == 5 and [c["loc"]["page"] for c in src["chunks"]] == [1, 2, 3]
    assert codes(data) == ["pdf_pages_truncated"]


def test_pdf_not_a_pdf(tmp_path):
    f = tmp_path / "fake.pdf"
    f.write_text("hello", encoding="utf-8")
    data = build([f], tmp_path)
    assert data["sources"] == [] and codes(data) == ["pdf_unreadable"]


@needs_pdftotext
def test_pdf_korean_sample():
    data = build([SRC_DIR / "security_rules.pdf"], SAMPLES)
    (src,) = data["sources"]
    assert src["pages"] == 7 and [c["loc"]["page"] for c in src["chunks"]] == list(range(1, 8))
    assert src["chunks"][2]["heading"] == "2. 계정과 비밀번호"
    text = "".join(c["text"] for c in src["chunks"])
    assert "모래톡" in text and "MS-GUEST" in text


# ---------- PPTX ----------


@pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")
def test_pptx_body_and_notes():
    data = build([GOOD], SAMPLES)
    (src,) = data["sources"]
    assert src["kind"] == "pptx" and src["slides"] >= 1 and data["warnings"] == []
    ids = [c["id"] for c in src["chunks"]]
    assert len(ids) == len(set(ids))
    for c in src["chunks"]:
        assert c["id"].split(":")[1] == f"s{c['loc']['slide']}" and c["origin"] in ("body", "notes")
    assert {c["origin"] for c in src["chunks"]} <= {"body", "notes"}
    assert src["chunks"][0]["loc"] == {"slide": 1} and src["chunks"][0]["origin"] == "body"


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def test_pptx_zip_bomb_and_not_pptx(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_UNZIPPED_MB", "1")
    base = {"[Content_Types].xml": b"<x/>", "ppt/presentation.xml": b"<x/>", "ppt/slides/slide1.xml": b"<x/>"}
    bomb = _zip(tmp_path / "bomb.pptx", {**base, "ppt/media/zero.bin": b"\0" * (2 << 20)})
    junk = tmp_path / "junk.pptx"
    junk.write_text("not a zip", encoding="utf-8")
    data = build([bomb, junk], tmp_path)
    assert data["sources"] == []
    assert [(w["code"], w["detail"]) for w in data["warnings"]] == [("pptx_invalid", "zip_too_large"), ("pptx_invalid", "not_a_pptx")]


# ---------- 상한과 안전 ----------


def _md(tmp_path, name, body):
    f = tmp_path / name
    f.write_text(body, encoding="utf-8")
    return f


def test_path_safety(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    outside = _md(tmp_path, "outside.md", "밖의 글")
    link = inside / "link.md"
    link.symlink_to(outside)
    sub = inside / "dir.md"
    sub.mkdir()
    data = build([outside, link, sub, inside / "missing.md", inside / ".." / "outside.md"], inside)
    assert data["sources"] == []
    assert codes(data) == ["path_rejected"] * 5
    assert all("/" not in w["file"] for w in data["warnings"])  # 경로는 남기지 않는다


def test_unsupported_and_duplicate_and_file_too_large(tmp_path, monkeypatch):
    a = _md(tmp_path, "a.md", "같은 글")
    b = _md(tmp_path, "b.md", "같은 글")
    doc = _md(tmp_path, "c.docx", "x")
    big = _md(tmp_path, "big.txt", "가" * 100)
    monkeypatch.setitem(S.MAX_FILE_BYTES, "txt", 50)
    data = build([a, b, doc, big], tmp_path)
    assert [s["file"] for s in data["sources"]] == ["a.md"]
    assert codes(data) == ["duplicate_source", "unsupported_kind", "file_too_large"]


def test_too_many_files(tmp_path):
    files = [_md(tmp_path, f"f{i}.md", f"글 {i}") for i in range(4)]
    data = build(files, tmp_path, max_files=2)
    assert [s["file"] for s in data["sources"]] == ["f0.md", "f1.md"]
    assert codes(data) == ["too_many_files"] and data["warnings"][0]["file"] == "f2.md, f3.md"


def test_total_chars_is_split_fairly_so_every_file_gets_in(tmp_path):
    first = _md(tmp_path, "first.md", "\n\n".join(f"## 절 {i}\n\n" + "가" * 200 for i in range(5)))  # 1000자 이상
    second = _md(tmp_path, "second.md", "둘째 자료")
    data = build([first, second], tmp_path, max_total_chars=500)
    s1, s2 = data["sources"]  # 둘 다 들어간다 (예전에는 둘째가 통째로 빠졌다)
    assert s2["file"] == "second.md" and s2["truncated"] is False and s2["char_count"] == len("둘째 자료")
    assert s1["truncated"] is True and len(s1["chunks"]) >= 1 and s1["char_count"] <= 500 - s2["char_count"]
    (w,) = data["warnings"]
    assert w["code"] == "total_chars_truncated" and w["file"] == "first.md" and w["source"] == s1["id"]
    assert "source_skipped_limit" not in [x["code"] for x in data["warnings"]]
    assert data["total_chars"] == s1["char_count"] + s2["char_count"]


def test_split_budget_small_files_keep_all_and_big_files_share_the_rest():
    from pipeline.sources import _split_budget

    assert _split_budget([10, 20], 100) == [10, 20]  # 합이 상한 이하면 그대로
    assert _split_budget([10, 1000, 1000], 100) == [10, 45, 45]  # 작은 파일은 전부, 남은 몫은 큰 파일이 똑같이
    assert sum(_split_budget([300, 300, 300, 300], 500)) <= 500 and min(_split_budget([300, 300, 300, 300], 500)) == 125


def test_every_file_keeps_at_least_its_first_chunk_even_with_a_tiny_share(tmp_path):
    files = [_md(tmp_path, f"f{i}.md", f"{i}번 자료 " + "나" * 300) for i in range(4)]  # 내용이 같으면 중복으로 빠지므로 다르게
    data = build(files, tmp_path, max_total_chars=100)
    assert len(data["sources"]) == 4 and all(len(s["chunks"]) >= 1 for s in data["sources"])


# ---------- 결정성, CLI ----------


def _sample_inputs():
    files = [SRC_DIR / "security_rules.md", SRC_DIR / "security_rules_cp949.txt"]
    if shutil.which("pdftotext"):
        files.append(SRC_DIR / "security_rules.pdf")
    if GOOD.exists():
        files.append(GOOD)
    return files


def test_deterministic_ids_and_bytes(tmp_path):
    files = _sample_inputs()
    a = S.write_sources(files, tmp_path / "a", SAMPLES).read_bytes()
    b = S.write_sources(files, tmp_path / "b", SAMPLES).read_bytes()
    assert a == b
    rev = S.build_sources(list(reversed(files)), SAMPLES)
    ids = lambda d: {s["id"]: [c["id"] for c in s["chunks"]] for s in d["sources"]}  # noqa: E731
    assert ids(rev) == ids(json.loads(a))
    # 이름을 바꿔도 내용이 같으면 id 가 같다
    renamed = shutil.copy(SRC_DIR / "security_rules.md", tmp_path / "other_name.md")
    assert S.build_sources([Path(renamed)], tmp_path)["sources"][0]["id"] == json.loads(a)["sources"][0]["id"]


def test_cli(tmp_path):
    out = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, "-m", "pipeline.sources", str(SRC_DIR / "security_rules.md"), "--out", str(out)],
        cwd=SERVER, capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "sources.json").read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["sources"][0]["file"] == "security_rules.md"
    r = subprocess.run(
        [sys.executable, "-m", "pipeline.sources", str(tmp_path / "nope.md"), "--out", str(out), "--root", str(tmp_path)],
        cwd=SERVER, capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 1 and "path_rejected" in r.stdout
