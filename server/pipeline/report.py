"""deck_to_video 결과 폴더 -> 사람이 읽는 점검 보고서 (Markdown): python -m pipeline.report <결과 폴더> [--out 파일.md]

읽는 파일: status.json, 2_scenes/plan.json, deck_result.json(없으면 dry-run 이나 중간 실패로 보고 변환 결과까지만), 3_script/result.json(길이 경고 씬 번호만).
본문이 들어 있는 파일(slides.json, scenes_input.json, scenes.json)은 열지 않는다. 보고서에는 대본, 슬라이드 원문, 섹션 이름, 절대경로, 키가 없다.
섹션은 이름 대신 plan.json 의 섹션 번호로만 보여 준다 (이름은 슬라이드 제목 원문이다).
build_report(dict, 숫자와 코드만) 와 render_markdown(문자열) 을 나눠 둔다 (웹이 dict 를 그대로 쓸 수 있게).
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from pipeline.deck_to_video import STAGE_DIRS, STAGES

# 경고 코드와 건너뜀 사유 -> 쉬운 설명. 근거는 pipeline/slides_to_scenes.py 의 줄 (그 코드를 만드는 곳과 조건).
# slides_to_scenes.py 에 코드가 생기거나 없어지면 tests/test_report.py 가 알려 준다. 여기에 없는 코드는 보고서에 "알 수 없는 코드"로 나온다.
CODE_TEXT: dict[str, str] = {
    # 건너뜀 사유 (슬라이드 reason)
    "complex_shapes": "글·그림·표가 아닌 도형(선, 화살표, 빈 상자 등)이 10개 이상이라 도식이 복잡한 슬라이드로 보고 건너뛰었어요 (원본 슬라이드 그림도 만들지 못했어요)",  # :976-980, media/pptx_parse.py:168-178
    "table_slide": "2열 짧은 표나 O/X 비교표가 아닌 표가 들어 있어 건너뛰었어요 (원본 슬라이드 그림도 만들지 못했어요)",  # table_items, compare_table
    "no_title": "글은 있지만 제목으로 쓸 글(맨 위 글 상자가 한 문단, 글머리 없음, 80자 이하)이 없어 건너뛰었어요",  # :1042-1045
    "no_text": "글이 하나도 없어(반복 푸터 제외) 건너뛰었어요",  # :984-987, :1045
    "greeting_only": "본문 없이 제목만 있고 그 제목이나 본문이 인사말(감사합니다, 질문 있으신가요 등)뿐이라 건너뛰었어요",  # :1075-1077
    "code_slide": "본문이 대부분 코드(코드로 보이는 단위 3개 이상, 전체의 50% 이상)라 건너뛰었어요 (임시 기준)",  # :1078-1080, :749-765
    "keyword_not_in_source": "화면 글이 슬라이드나 노트 원문에서 그대로 찾아지지 않아 안전하게 건너뛰었어요",  # :1194-1199
    "validation_failed": "만든 씬이 대본 입력 검사(항목 개수, 글자 수 한도)를 통과하지 못해 건너뛰었어요",  # :1200-1203
    "cover_only": "표지만 남고 이어지는 본문 씬이 없어요 (영상으로 만들 씬이 0개)",  # :1658-1661, :1638-1639
    "trailing_divider_skipped": "덱 끝에 있는 구분 슬라이드(제목만 있음)라 뒤에 이어질 내용이 없어 뺐어요",  # :1658-1664, 최상위 합계 :1756-1758
    "cover": "첫 슬라이드를 표지로 봤어요 (글머리 없는 짧은 글 1~5개, 합계 120자 이하)",  # :1002-1007, :1015, :1022
    "hidden_slide": "PowerPoint에서 숨긴 슬라이드라 슬라이드쇼처럼 건너뛰었어요",  # convert_deck .skip("hidden_slide")
    "build_step": "다음 슬라이드가 이 슬라이드 내용을 모두 담고 한 줄씩 더 보여 주는 '쌓아 보여 주기' 단계라 다음 슬라이드에 합쳤어요 (노트는 다음 슬라이드로 옮김)",  # build_step_slides
    # 슬라이드 경고
    "repeated_footer": "3장 이상의 슬라이드에서 같은 아래쪽 위치에 반복되는 글(쪽 번호, 푸터)을 본문에서 뺐어요",  # :988-989, :674-720
    "cover_image_ignored": "표지 슬라이드의 그림은 쓰지 않았어요",  # :1008-1009
    "cover_title_too_long": "표지 제목이 30자를 넘어 표지 화면을 만들지 않고 첫 본문 씬의 대본 근거에 합쳤어요",  # :1013-1016
    "greeting_removed": "본문에서 짧은 인사 문장(30자 이하, 감사합니다 등)을 뺐어요",  # :1049-1071, :234-242
    "greeting_removed_notes": "발표자 노트에서 짧은 인사 문장(30자 이하)을 뺐어요",  # :1018-1020, :1087-1089
    "unsupported_image_format": "쓸 수 없는 그림 형식(png, jpg, jpeg, gif, webp 밖: emf, svg 등)이라 그 그림을 쓰지 않았어요. 이것만으로 건너뛰지는 않아요",  # :1035-1036, :636-638
    "image_not_usable": "그림 파일이 없거나, 3장 이상 반복되는 로고이거나, 짧은 변이 120px보다 작거나, 슬라이드 면적의 8%보다 작아 쓰지 않았어요",  # :1037-1038, :641-653, :585-586
    "extra_images_dropped": "쓸 만한 그림이 여러 장이라 가장 크게 보이는 1장만 쓰고 나머지는 뺐어요",  # :1039-1040, :589-592
    "title_duplicate_removed": "제목과 같거나 제목의 앞부분(6자 이상)인 본문 문단을 뺐어요",  # :1072-1074, :505-514, :723-726
    "wide_text_to_source": "여러 열로 놓인 슬라이드에서 폭이 넓고(화면 폭 60% 이상) 긴(20자 이상) 글은 화면 항목으로 만들지 않고 대본 근거로만 남겼어요",  # :1082-1084, :517-519
    "aux_item_keywords": "'참고:', '※', '예:' 같은 보조 표시가 붙은 항목이 화면 글이 됐어요 (표시는 떼고 씀)",  # :1136-1137, :1183-1184, :1241-1242
    "keywords_from_sentences": "글머리 없는 문단형 슬라이드라 문장에서 짧은 어구(최대 3개)를 뽑아 화면 글로 썼어요. 어색할 수 있어 사람이 확인해 주세요",  # :1139-1149, :1185-1187
    "split_scenes": "항목이 5개 이상이라 씬을 여러 개로 나눴어요 (한 씬에 최대 4개)",  # :1113-1123, :1188-1189
    "captions_trimmed": "그림 화면에는 캡션을 3개까지만 올리고 나머지 항목은 대본 근거에만 남겼어요",  # :1225-1226, :1243-1244
    "image_without_text": "그림만 있고 본문과 노트가 없어 대본 목표 길이를 줄였어요",  # :1247-1248, :1642-1646
    "eyebrow_title_replaced": "맨 위의 작은 소제목 바로 아래에 1.5배 이상 큰 글이 있어 그 글을 화면 제목으로 썼어요 (섹션 이름은 소제목 그대로)",  # analyze_slide, screen_title
    "table_to_items": "2열 짧은 표를 줄마다 화면 항목으로 바꿨어요. 첫 줄은 열 이름으로 보고 뺐고, 줄이 길면 첫 칸만 화면에 올리고 줄 전체는 대본 근거에 남겼어요",  # table_items
    "table_text": "글이 든 표를 행 이름 항목으로 바꿨어요. 설명형에서는 칸 글까지 표 화면(explain_table)으로 보여 줘요",  # text_table
    "table_compare": "O/X 비교표를 행 이름 항목으로 바꿨어요. 칸의 O/X는 대본 근거에 남기고, 설명형에서는 표 화면(explain_table)으로 보여 줘요",  # compare_table
    "label_as_item_head": "'첫 번째', 'STEP 02' 같은 라벨만 있는 글 대신 바로 뒤 글을 항목 제목으로 썼어요",  # analyze_slide, label_kind
    "subtitle_to_source": "제목 바로 아래의 짧은 부제 한 줄은 화면 항목으로 쓰지 않고 대본 근거 맨 앞에 남겼어요",  # _subtitle
    "heading_box_merged": "소제목 바로 아래의 내용 상자를 소제목과 한 항목으로 묶었어요 (화면 글은 소제목, 상자 내용은 대본 근거)",  # _is_heading_over_box
    "manual_bullet_removed": "글머리 기능 없이 손으로 친 기호('- ', '• ' 등)를 문단 앞에서 뗐어요",  # _MANUAL_BULLET
    "slide_image_table": "보여 줄 화면이 없는 표 슬라이드라 원본 슬라이드 그림으로 보여 줘요 (짧은 글 상자는 대본이 말할 때 그 자리를 강조)",  # _slide_image_scene
    "slide_image_shapes": "도형이 많은 도식 슬라이드라 원본 슬라이드 그림으로 보여 줘요 (짧은 글 상자는 대본이 말할 때 그 자리를 강조)",  # _slide_image_scene
    "empty_divider_short": "제목만 있고 노트가 없는 구분 장면이라, 대본이 내용을 지어내지 않게 한 문장 분량(35자)으로 줄였어요",  # convert_deck target_chars
    "empty_items": "제목만 있고 설명 글이 없는 항목이 있어, 대본이 이름만 말하고 내용을 지어내지 않도록 표시했어요",  # empty_item_flags
    "repeated_title": "바로 앞 슬라이드와 제목이 같아요. 대본이 같은 소개를 되풀이하지 않게 이어지는 장면으로 다뤄요",  # mark_repeated_titles
    "title_with_subtitle": "앞뒤 슬라이드와 제목이 같아 각 슬라이드의 부제를 붙여 '제목 · 부제'로 구분했어요",  # mark_repeated_titles
    "notes_split_by_items": "씬이 여러 개로 나뉠 때 발표자 노트 문장을 그 문장이 말하는 항목이 있는 씬으로 보냈어요 (순서는 그대로)",  # analyze_slide 노트 나누기
    # 덱 전체 경고 (plan.json 최상위)
    "template_run": "같은 화면 모양이 3번 이상 연달아 나오거나, 카드형 화면(cards, steps, checklist)이 섞여 3번 이상 이어져요",  # :1571-1587
    "dark_adjacent": "어두운 배경 화면(big_statement)이 다른 어두운 화면(section_title, big_statement)과 붙어 있어요",  # :1588, :1284-1287
    "exceeds_script_gen_default_max": "씬이 10개를 넘어요. 단독 script_gen 명령의 기본 상한(10)과 비교한 안내이고 deck_to_video 실행은 막지 않아요",  # :1752-1753
    "single_scene_is_intro_only": "씬이 1개뿐이라 그 씬이 도입 역할만 맡아요",  # :1754-1755
}

ACTION_TEXT = {"converted": "변환", "skipped": "건너뜀", "merged_into_intro": "첫 씬에 합침"}
STATE_TEXT = {"pending": "대기", "running": "실행 중", "done": "완료", "failed": "실패"}
UNKNOWN = "⚠ 알 수 없는 코드: report.py CODE_TEXT 목록에 없어요"


class ReportError(RuntimeError):
    """결과 폴더가 아니다 (status.json 이나 plan.json 이 없거나 읽을 수 없음)."""


def _read(path: Path, required: bool = True) -> dict | None:
    if not path.is_file():
        if required:
            raise ReportError(f"{path.name} 이 없습니다. deck_to_video 결과 폴더를 주세요")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReportError(f"{path.name} 을 읽을 수 없습니다") from None


def _code(w: object) -> str:
    return w.get("code", "unknown") if isinstance(w, dict) else str(w)


def explain(code: str) -> tuple[bool, str]:
    """(알려진 코드인지, 쉬운 설명)."""
    return (True, CODE_TEXT[code]) if code in CODE_TEXT else (False, UNKNOWN)


def _scene_span(scenes: list[int]) -> str:
    return "–" if not scenes else str(scenes[0]) if len(scenes) == 1 else f"{scenes[0]}~{scenes[-1]}"


def _sections(nos: list[int | None]) -> str:
    return ", ".join("표지" if n is None else str(n) for n in dict.fromkeys(nos)) or "–"


# ---------------------------------------------------------------- 보고서 dict (숫자와 코드만)


def build_report(folder: Path) -> dict:
    folder = Path(folder)
    status = _read(folder / "status.json")
    plan = _read(folder / STAGE_DIRS["scenes"] / "plan.json")
    result = _read(folder / "deck_result.json", required=False)
    script = _read(folder / STAGE_DIRS["script"] / "result.json", required=False)

    slides, scene_slide, scene_template, scene_section = [], {}, {}, {}
    for sl in plan["slides"]:
        nums = [i + 1 for i in sl.get("scene_indexes", [])]  # 보고서의 씬 번호는 1부터
        for j, n in enumerate(nums):
            scene_slide[n], scene_template[n], scene_section[n] = sl["index"], sl["templates"][j], sl["section_numbers"][j]
        slides.append({
            "index": sl["index"], "action": sl["action"], "reason": sl.get("reason"), "scenes": nums,
            "templates": sl.get("templates", []), "section_numbers": sl.get("section_numbers", []),
            "warnings": [_code(w) for w in sl.get("warnings", [])],
        })  # fmt: skip

    where: dict[str, list[str]] = {}  # 코드 -> 나온 곳
    counts: Counter = Counter()
    for sl in slides:
        for c in sl["warnings"]:
            counts[c] += 1
            where.setdefault(c, []).append(f"슬라이드 {sl['index']}")
    for w in plan.get("warnings", []):
        c = _code(w)
        counts[c] += 1
        span = w.get("scenes") if isinstance(w, dict) else None
        where.setdefault(c, []).append(f"씬 {span[0] + 1}~{span[1] + 1}" if isinstance(span, list) and len(span) == 2 else "덱 전체")
    warnings = [{"code": c, "count": n, "known": explain(c)[0], "text": explain(c)[1], "where": where[c]}
                for c, n in sorted(counts.items())]  # fmt: skip
    skipped = Counter(sl["reason"] or "unknown" for sl in slides if sl["action"] == "skipped")
    skip_codes = {sl["reason"] for sl in slides if sl["reason"]}
    unknown = sorted({w["code"] for w in warnings if not w["known"]} | {c for c in skip_codes if c not in CODE_TEXT})

    n_scenes = plan["summary"]["scenes"]
    estimated = result is not None and result["models"]["tts"] == "mock"
    lectures = None
    if result is not None:
        lectures = []
        for k, lec in enumerate(result["lectures"], 1):
            nums = [s["scene"] for s in lec["scenes"]]
            lectures.append({"no": k, "duration_sec": lec["duration_sec"], "scenes": nums,
                             "section_numbers": [scene_section.get(n) for n in nums], "warning_count": lec["warning_count"]})  # fmt: skip
    length = None
    if script is not None:
        stats = script.get("scenes", [])
        length = []
        for i in script.get("length_warning_scenes", []):  # 0부터 (script_gen)
            kinds = [v.get("kind") for v in (stats[i].get("length_warnings", []) if i < len(stats) else [])]
            length.append({"scene": i + 1, "slide": scene_slide.get(i + 1), "template": scene_template.get(i + 1),
                           "kinds": sorted(set(filter(None, kinds)))})  # fmt: skip

    return {
        "input": {"name": status.get("input_name"), "sha256_12": (status.get("input_sha256") or "")[:12]},
        "style": plan.get("style", "classic"),
        "models": {"llm": result["models"]["llm"], "tts": result["models"]["tts"]} if result else None,
        "stages": [{"name": s, "state": status["stages"][s]["state"], "reused": bool(status["stages"][s].get("reused")),
                    "error": status["stages"][s].get("error")} for s in STAGES],  # fmt: skip
        "summary": {
            "slides": plan["summary"]["slides"],
            "scenes": n_scenes,
            "skipped_slides": sum(skipped.values()),
            "skipped_reasons": dict(sorted(skipped.items())),
            "warning_count": sum(counts.values()),
            "lecture_count": len(lectures) if lectures is not None else None,
            "total_duration_sec": result["total_duration_sec"] if result else None,
            "duration_estimated": estimated,
            "length_warning_scenes": len(length) if length is not None else None,
        },
        "slides": slides,
        "warnings": warnings,
        "unknown_codes": unknown,
        "templates": dict(sorted(Counter(scene_template.values()).items())),
        "themes": dict(sorted(Counter(t for sl in plan["slides"] for t in sl.get("themes", [])).items())),
        "explainer": plan["summary"].get("explainer"),
        "lectures": lectures,
        "length_warnings": length,
    }


# ---------------------------------------------------------------- Markdown


def _reason_text(code: str) -> str:
    return f"{explain(code)[1]} (`{code}`)"


def render_markdown(rep: dict) -> str:
    s = rep["summary"]
    est = " (추정: mock 음성, 실제 목소리 아님)" if s["duration_estimated"] else ""
    models = f"대본 {rep['models']['llm']}, 음성 {rep['models']['tts']}" if rep["models"] else "대본·음성 단계 전"
    stages = " · ".join(
        f"{st['name']} {STATE_TEXT.get(st['state'], st['state'])}" + (" (재사용)" if st["reused"] else "")
        + (f" (오류 `{st['error']}`)" if st["error"] else "") for st in rep["stages"]
    )  # fmt: skip
    skipped = ", ".join(f"{c} {n}" for c, n in s["skipped_reasons"].items())
    if s["lecture_count"] is None:
        lecture_line = "대본·강의 단계 전 (dry-run 이거나 아직 끝나지 않음)"
    else:
        lecture_line = f"{s['lecture_count']}개, 총 {s['total_duration_sec']}초{est}"
    out = [
        f"# 점검 보고서: {rep['input']['name']}",
        "",
        f"입력 sha256 앞 12자 `{rep['input']['sha256_12']}`, 스타일 {rep['style']}, {models}",
        "",
        f"진행 상태: {stages}",
        "",
        "## 1. 한눈에 보기",
        "",
        "| 항목 | 값 |",
        "|---|---|",
        f"| 슬라이드 | {s['slides']}장 |",
        f"| 씬 | {s['scenes']}개 |",
        f"| 건너뛴 슬라이드 | {s['skipped_slides']}장" + (f" ({skipped})" if skipped else "") + " |",
        f"| 변환 경고 | {s['warning_count']}건 |",
        f"| 강의 | {lecture_line} |",
        "| 대본 길이 경고 씬 | " + ("대본 단계 전" if s["length_warning_scenes"] is None else f"{s['length_warning_scenes']}개") + " |",
    ]
    if rep["unknown_codes"]:
        out += ["", f"> {UNKNOWN} → " + ", ".join(f"`{c}`" for c in rep["unknown_codes"])]

    out += ["", "## 2. 슬라이드별 처리", "", "| 슬라이드 | 처리 | 씬 번호 | 템플릿 | 섹션 번호 | 경고 |", "|---|---|---|---|---|---|"]
    for sl in rep["slides"]:
        act = ACTION_TEXT.get(sl["action"], sl["action"])
        if sl["action"] == "skipped":
            act = f"**건너뜀**: {_reason_text(sl['reason'] or 'unknown')}"
        elif sl["action"] == "merged_into_intro":
            act = "첫 씬에 합침 (표지 제목이 길어요)"
        elif len(sl["scenes"]) > 1:
            act = f"변환 ({len(sl['scenes'])}개로 나눔)"
        elif sl["reason"] == "cover":
            act = "변환 (표지)"
        out.append(
            f"| {sl['index']} | {act} | {', '.join(map(str, sl['scenes'])) or '–'} | {', '.join(sl['templates']) or '–'} "
            f"| {_sections(sl['section_numbers'])} | {', '.join(sl['warnings']) or '–'} |"
        )

    out += ["", "## 3. 경고 풀이", ""]
    if rep["warnings"]:
        out += ["| 코드 | 건수 | 쉬운 설명 | 어디서 |", "|---|---|---|---|"]
        out += [f"| `{w['code']}` | {w['count']} | {w['text']} | {', '.join(w['where'])} |" for w in rep["warnings"]]
    else:
        out.append("경고 없음")
    if s["skipped_reasons"]:
        out += ["", "건너뜀 사유:", ""] + [f"- `{c}` {n}장: {explain(c)[1]}" for c, n in s["skipped_reasons"].items()]

    out += ["", "## 4. 템플릿과 테마 분포", "", "| 템플릿 | 씬 수 |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in rep["templates"].items()]
    out += ["", "| 테마 | 씬 수 |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rep["themes"].items()]
    if rep["explainer"]:
        ex = rep["explainer"]
        reasons = ", ".join(f"{k} {v}" for k, v in ex["classic_reasons"].items())
        out += ["", f"설명형 {ex['explainer_scenes']}씬, classic 으로 남은 씬 {ex['classic_scenes']}개" + (f" ({reasons})" if reasons else "")]

    out += ["", "## 5. 강의", ""]
    if rep["lectures"] is None:
        out.append("대본·강의 단계 전 (dry-run 이거나 아직 끝나지 않음)")
    else:
        unit = "초, 추정" if s["duration_estimated"] else "초"
        out += [f"| 강의 | 길이({unit}) | 씬 | 섹션 번호 | 강의 경고 |", "|---|---|---|---|---|"]
        out += [f"| {lec['no']} | {lec['duration_sec']} | {_scene_span(lec['scenes'])} | {_sections(lec['section_numbers'])} "
                f"| {lec['warning_count']} |" for lec in rep["lectures"]]  # fmt: skip
        if s["duration_estimated"]:
            out += ["", "길이는 mock 음성(글자 수로 만든 가짜 음성) 기준 **추정값**이에요. 실제 목소리로 만들면 달라져요."]

    out += ["", "## 6. 대본 길이 경고 씬", ""]
    if rep["length_warnings"] is None:
        out.append("대본 단계 전")
    elif not rep["length_warnings"]:
        out.append("없음")
    else:
        out += ["| 씬 | 슬라이드 | 템플릿 | 위반 종류 |", "|---|---|---|---|"]
        out += [f"| {w['scene']} | {w['slide'] or '–'} | {w['template'] or '–'} | {', '.join(w['kinds']) or '–'} |"
                for w in rep["length_warnings"]]  # fmt: skip

    out += ["", "---", "", "이 보고서에는 대본, 슬라이드 원문, 섹션 이름, 절대경로, 키가 들어 있지 않아요. 섹션은 번호로만 보여 줘요."]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.report", description="deck_to_video 결과 폴더 -> 점검 보고서 (Markdown)")
    ap.add_argument("folder", type=Path, help="deck_to_video --out 폴더")
    ap.add_argument("--out", type=Path, help="보고서 파일 (없으면 화면에 출력)")
    args = ap.parse_args(argv)
    try:
        rep = build_report(args.folder)
    except ReportError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    text = render_markdown(rep)
    if rep["unknown_codes"]:
        print("경고: 알 수 없는 코드 " + ", ".join(rep["unknown_codes"]) + " (report.py CODE_TEXT 에 풀이 추가 필요)", file=sys.stderr)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
