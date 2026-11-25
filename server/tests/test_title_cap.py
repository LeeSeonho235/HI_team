"""새 작업의 제목 보조 상한(공백 포함 20자, 낱말 경계)과 영상 합치기 faststart, 영상 응답 캐시 헤더."""

import json
from pathlib import Path

from api import doc_flow
from api.doc_flow import TITLE_MAX_CHARS, cap_title
from pipeline import lecture


def test_short_title_is_unchanged():
    assert cap_title("짧은 제목") == "짧은 제목"
    assert cap_title("가" * 20) == "가" * 20  # 딱 20자는 그대로


def test_long_title_is_cut_at_a_word_boundary_within_20_chars():
    out = cap_title("이 영상을 만든 프로그램의 제한, 기업에서는 이렇게 풀린다")
    assert len(out) <= TITLE_MAX_CHARS
    assert out == "이 영상을 만든 프로그램의 제한"  # 20자 안에서 마지막 온전한 낱말("제한,")까지, 끝의 쉼표는 뗀다 ("기업에서는"은 20자를 넘어 뺀다)
    assert not out.endswith((" ", ","))


def test_boundary_exactly_after_a_word():
    # 20번째 글자 바로 뒤가 공백이면 그 낱말은 온전히 남는다
    text = "가나다라마바사아자차 카타파하가나다라마 뒤쪽 더"  # 앞 10자 + 공백 + 9자 = 20자째 뒤에 공백
    assert text[20] == " "
    assert cap_title(text) == "가나다라마바사아자차 카타파하가나다라마"


def test_no_space_long_word_is_cut_at_limit():
    assert cap_title("가" * 30) == "가" * 20


def test_extra_whitespace_is_collapsed_and_empty_is_empty():
    assert cap_title("  a   b  ") == "a b"
    assert cap_title("") == ""


def test_do_outline_caps_new_title_and_display_name(tmp_path, monkeypatch):
    """규칙 목차 경로: 첫 heading 이 길면 outline.json 제목과 display_name 이 20자 이내가 된다 (job.json 의 다른 값은 그대로)."""
    d = tmp_path / "job"
    (d / "inputs").mkdir(parents=True)
    long_title = "이 영상을 만든 프로그램의 제한, 기업에서는 이렇게 풀린다"
    (d / "inputs" / "01.md").write_text(f"# {long_title}\n\n## 소개\n\n첫 번째 소개 문장은 이렇게 충분히 깁니다. 두 번째 소개 문장도 충분히 깁니다.\n\n## 본론\n\n본론의 첫 문장도 이렇게 충분히 깁니다. 본론의 둘째 문장도 충분히 깁니다.\n", encoding="utf-8")
    meta = {"flow": "doc", "topic": "", "audience": "", "minutes": 2, "files": ["a.md"], "owner": "x@example.com", "display_name": "원래 이름"}
    (d / "job.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    doc_flow.run_until_review(d, lambda *a, **k: None)
    after = json.loads((d / "job.json").read_text(encoding="utf-8"))
    outline = json.loads((d / "outline" / "outline.json").read_text(encoding="utf-8"))
    assert len(outline["title"]) <= TITLE_MAX_CHARS
    assert after["display_name"] == outline["title"]
    assert after["files"] == ["a.md"] and after["minutes"] == 2 and after["topic_auto"] is True


def test_existing_display_name_is_not_touched_by_cap(tmp_path):
    """cap_title 은 do_outline 에서만 불린다: 이미 있는 작업의 이름을 읽기만 하는 함수들은 길이를 줄이지 않는다."""
    long_name = "이 영상을 만든 프로그램의 제한, 기업에서는 이렇게 풀린다"
    meta = {"display_name": long_name, "topic": long_name, "topic_auto": True}
    d = tmp_path / "old"
    d.mkdir()
    (d / "job.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    assert doc_flow.continue_form(d)["topic"] == ""  # 자동 주제는 비운다는 예전 동작
    assert json.loads((d / "job.json").read_text(encoding="utf-8"))["display_name"] == long_name


def test_concat_adds_faststart_in_copy_and_reencode(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(lecture, "_remotion", lambda tool, args: calls.append((tool, args)))
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    for reencode in (False, True):
        lecture.ffmpeg_concat([(clip, 1.0)], tmp_path / "l.txt", tmp_path / "o.mp4", reencode)
    assert len(calls) == 2
    for tool, args in calls:
        assert tool == "ffmpeg"
        i = args.index("-movflags")
        assert args[i + 1] == "+faststart"
        assert args[-1].endswith("o.mp4") and i < len(args) - 1  # 출력 파일 앞에 둔 옵션
    assert "-c" in calls[0][1] and "copy" in calls[0][1] and "libx264" in calls[1][1]


def test_prompt_mentions_title_limit_and_prose_rule():
    text = (Path(__file__).resolve().parents[1] / "prompts" / "outline.md").read_text(encoding="utf-8")
    assert "공백을 포함해 20자 이내" in text and "줄글" in text
