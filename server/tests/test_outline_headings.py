"""웹 문서 흐름의 mock 목차가 Markdown ## 제목을 따르는지 (pipeline.outline.heading_outline, follow_headings). 실제 API 호출 없음.

분량 우선 + 앞에서 자르기: 핵심 내용·섹션 수는 분량 허용 범위 안, 앞 제목부터 섹션을 통째로 넣고(짝·단계 안 쪼갬),
들어가지 못한 뒤 제목은 heading_dropped 경고. 제목이 없거나 Markdown 이 아닌 자료는 예전 mock 그대로.
"""

from pathlib import Path

import pytest

from pipeline.outline import budget, heading_outline, load_sources, mock_outline, run_outline
from pipeline.sources import write_sources

EMAIL_MD = """# 이메일 기본 예절

업무 메일을 쓸 때 지키면 좋은 기본 습관을 모았습니다.

## 제목 줄 쓰기

나쁜 예는 내용을 알 수 없는 짧은 제목 하나만 적는 것입니다.
좋은 예는 무엇을 부탁하는지 제목만 보고도 알 수 있게 쓰는 것입니다.

## 받는 사람 고르기

꼭 읽어야 하는 사람만 받는 사람 칸에 넣습니다.
참고만 하면 되는 사람은 참조 칸으로 옮겨 둡니다.

## 보내기 전 세 단계

첫째, 받는 사람 주소가 맞는지 다시 확인합니다.
둘째, 첨부 파일이 빠지지 않았는지 살펴봅니다.
셋째, 본문을 소리 내어 읽고 어색한 문장을 고칩니다.

## 답장하기

받은 메일에는 늦지 않게 짧게라도 답을 보냅니다.
바로 답하기 어려우면 언제까지 답할지 먼저 알려 줍니다.

## 끝인사 쓰기

본문 끝에는 고마운 마음을 담은 인사를 짧게 남깁니다.
이름과 연락할 방법을 마지막 줄에 함께 적어 둡니다.
"""

PAIR = ["나쁜 예는 내용을 알 수 없는 짧은 제목 하나만 적는 것입니다.",
        "좋은 예는 무엇을 부탁하는지 제목만 보고도 알 수 있게 쓰는 것입니다."]  # fmt: skip
STEPS = ["첫째, 받는 사람 주소가 맞는지 다시 확인합니다.", "둘째, 첨부 파일이 빠지지 않았는지 살펴봅니다.",
         "셋째, 본문을 소리 내어 읽고 어색한 문장을 고칩니다."]  # fmt: skip


def _sources(tmp_path: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    doc = tmp_path / "docs" / name
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(text, encoding=encoding)
    return write_sources([doc], tmp_path / f"src_{name}", root=tmp_path / "docs")


def _run(tmp_path: Path, src: Path, minutes: int, name: str, **kw) -> dict:
    return run_outline(topic="이메일 예절", out_dir=tmp_path / name, sources_path=src, minutes=minutes, say=lambda _m: None, **kw)


@pytest.fixture
def email_src(tmp_path):
    return _sources(tmp_path, "email.md", EMAIL_MD)


def texts(sec: dict) -> list[str]:
    return [p["text"] for p in sec["points"]]


def test_four_minutes_follows_headings_and_keeps_pair_and_steps(tmp_path, email_src):
    o = _run(tmp_path, email_src, 4, "o", follow_headings=True)
    assert [s["title"] for s in o["sections"]] == ["제목 줄 쓰기", "받는 사람 고르기", "보내기 전 세 단계"]
    assert texts(o["sections"][0]) == PAIR and texts(o["sections"][2]) == STEPS
    assert all(p["sources"] for s in o["sections"] for p in s["points"])
    assert [w["code"] for w in o["warnings"]] == ["heading_dropped"]
    assert "'답장하기', '끝인사 쓰기'" in o["warnings"][0]["detail"]
    assert "⚠ heading_dropped" in (tmp_path / "o" / "outline.md").read_text(encoding="utf-8")


def test_two_minutes_cuts_from_the_back(tmp_path, email_src):
    o = _run(tmp_path, email_src, 2, "o", follow_headings=True)
    assert [s["title"] for s in o["sections"]] == ["제목 줄 쓰기", "받는 사람 고르기"]
    assert texts(o["sections"][0]) == PAIR
    assert sum(len(s["points"]) for s in o["sections"]) <= budget(2).points_range[1]
    assert [w["code"] for w in o["warnings"]] == ["heading_dropped"]
    assert "'보내기 전 세 단계', '답장하기', '끝인사 쓰기'" in o["warnings"][0]["detail"]


def test_long_first_section_takes_only_its_share(tmp_path):
    # 2분: 핵심 상한 4, 섹션 상한 3 -> 몫 2. 긴 첫 섹션이 분량을 독차지하지 않는다
    md = "# 제목\n\n## 긴 섹션\n\n" + "\n\n".join(f"{w} 문단은 이메일을 쓸 때 기억할 내용입니다." for w in "가나다라마바") + \
         "\n\n## 짧은 섹션\n\n짧은 섹션의 첫 문장은 충분히 깁니다.\n짧은 섹션의 둘째 문장도 충분히 깁니다.\n"  # fmt: skip
    o = _run(tmp_path, _sources(tmp_path, "long.md", md), 2, "o", follow_headings=True)
    assert [(s["title"], len(s["points"])) for s in o["sections"]] == [("긴 섹션", 2), ("짧은 섹션", 2)]
    assert o["warnings"] == [] and "headings_dropped" not in o


def test_paragraph_bigger_than_share_stays_whole(tmp_path):
    # 3분: 몫 2. 세 단계 문단(3문장)은 몫보다 커도 통째로, 그 뒤 문단은 넣지 않는다
    md = "# 이메일\n\n## 보내기 전 세 단계\n\n" + "\n".join(STEPS) + "\n\n" + PAIR[0] + "\n\n## 짝\n\n" + "\n".join(PAIR) + "\n"
    o = _run(tmp_path, _sources(tmp_path, "big.md", md), 3, "o", follow_headings=True)
    assert texts(o["sections"][0]) == STEPS and texts(o["sections"][1]) == PAIR


def test_security_rules_sample_spreads_sections():
    from core.config import REPO_ROOT

    src = REPO_ROOT / "samples" / "sources" / "security_rules.md"
    if not src.exists():
        pytest.skip("samples/ missing")
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        sources = load_sources(write_sources([src], Path(d), root=src.parent))
    for minutes, n in ((3, 2), (4, 3), (5, 4)):
        out, _ = heading_outline("t", None, budget(minutes), sources)
        b = budget(minutes)
        assert len(out.sections) == n, minutes
        assert b.points_range[0] <= sum(len(s.points) for s in out.sections) <= b.points_range[1]


def test_dropped_record_survives_approval_and_clears_when_added(tmp_path, email_src):
    from pipeline.outline import OutlineOut, PointOut, SectionOut, heading_dropped_violations
    from pipeline.outline_md import apply_md

    o = _run(tmp_path, email_src, 4, "o", follow_headings=True)
    assert o["headings_dropped"] == ["답장하기", "끝인사 쓰기"]
    a = apply_md(tmp_path / "o" / "outline.md", sources_path=email_src, approve=True, by="확인")
    assert a["warnings"] == o["warnings"] and a["headings_dropped"] == o["headings_dropped"]
    out = OutlineOut(title="t", objectives=["x"], sections=[SectionOut(title="답장하기", points=[PointOut(text="a")])])
    vs, rec = heading_dropped_violations(o, out)
    assert [v.detail["titles"] for v in vs] == [["끝인사 쓰기"]] and rec == ["답장하기", "끝인사 쓰기"]
    assert heading_dropped_violations({}, out) == ([], None)


def test_deterministic(tmp_path, email_src):
    for name in ("a", "b"):
        _run(tmp_path, email_src, 4, name, follow_headings=True)
    for f in ("outline.json", "outline.md"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()


def _same_as_old(tmp_path: Path, src: Path, minutes: int = 4) -> None:
    _run(tmp_path, src, minutes, "old")
    _run(tmp_path, src, minutes, "new", follow_headings=True)
    for f in ("outline.json", "outline.md"):
        assert (tmp_path / "old" / f).read_bytes() == (tmp_path / "new" / f).read_bytes()


def test_default_is_old_mock(tmp_path, email_src):
    o = _run(tmp_path, email_src, 4, "o")
    sources = load_sources(email_src)
    old = mock_outline("이메일 예절", None, budget(4), sources)
    assert [s["title"] for s in o["sections"]] == [s.title for s in old.sections]
    assert heading_outline("이메일 예절", None, budget(4), sources) is not None  # 켜면 결과가 있는 문서인데도 기본은 예전 mock


def test_text_without_markdown_headings_unchanged(tmp_path):
    txt = "이메일 기본 예절\n\n" + "\n".join(STEPS) + "\n\n" + "\n".join(PAIR) + "\n"
    _same_as_old(tmp_path, _sources(tmp_path, "email_cp949.txt", txt, "cp949"))


def test_markdown_with_one_section_unchanged(tmp_path):
    md = "# 이메일\n\n## 보내기 전 세 단계\n\n" + "\n".join(STEPS) + "\n" + "\n".join(PAIR) + "\n"
    _same_as_old(tmp_path, _sources(tmp_path, "one.md", md), minutes=2)


def test_mixed_sources_unchanged(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "email.md").write_text(EMAIL_MD, encoding="utf-8")
    (docs / "more.txt").write_text("\n".join(PAIR) + "\n", encoding="utf-8")
    src = write_sources([docs / "email.md", docs / "more.txt"], tmp_path / "src", root=docs)
    assert heading_outline("t", None, budget(4), load_sources(src)) is None
    _same_as_old(tmp_path, src)


def test_web_doc_flow_follows_headings(tmp_path):
    from fastapi.testclient import TestClient
    from test_api_doc import make, review_job

    doc = tmp_path / "email_etiquette.md"
    doc.write_text(EMAIL_MD, encoding="utf-8")
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(doc,), minutes="4")
        assert body["state"] == "review", body
        outline = c.get(f"/api/jobs/{job_id}/outline").json()
    assert [s["title"] for s in outline["sections"]] == ["제목 줄 쓰기", "받는 사람 고르기", "보내기 전 세 단계"]
