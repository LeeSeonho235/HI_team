"""나만의 용어 사전의 "표시 글자": LLM 이 대본을 만든 직후, 낱말(원문)을 표시 글자로 바꿔 쓴다.

- 대본(script.json 의 scenes.json)의 글자가 바뀌므로 자막은 대본에서 그대로 나온다. 목소리는 읽는 법(용어집 words·phrases)이 따로 정한다.
- 마커 {{e1}} 는 건드리지 않고 마커 사이 글자만 바꾼다. 한 번에 훑어 바꾸므로 바뀐 글자를 다시 바꾸지 않는다.
- 긴 낱말부터. 영어는 단어 경계(AI 는 MAIN 안에서 안 바뀐다), 한글은 어절 첫머리에서 낱말 그대로 (뒤에 조사가 붙어도 된다: 엘지씨엔에스는 -> LG CNS는).
- 바꾼 대본이 마커·문장 50자·분량 검사에서 새로 걸리면 그 장면만 바꾸지 않는다 (result.json 의 display_terms.skipped).
- 용어집이 없거나 표시 글자가 비었으면 아무것도 읽지도 쓰지도 않는다 (파일이 바이트까지 같다).
"""

import json
import re
from pathlib import Path

from media.cues import parse_markers
from media.speech import _pattern, term_kind
from pipeline.script_gen import ANY_ORDER_TEMPLATES, scene_markers, split_sentences, validate_script

_MARKER = re.compile(r"(\{\{.*?\}\})", re.DOTALL)


def _tables(display: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """낱말 -> 표시 글자를 (영어 낱말, 그 밖의 구절) 로 나눈다. 영어 낱말은 ELEVENLABS·elevenlabs·Elevenlabs 에도 적용 (직접 등록한 표기가 우선)."""
    words = {k: v for k, v in display.items() if term_kind(k) == "words"}
    phrases = {k: v for k, v in display.items() if term_kind(k) == "phrases"}
    for k, v in list(words.items()):
        for var in (k.upper(), k.lower(), k.capitalize()):
            if var != k and var not in display:
                words.setdefault(var, v)
    return words, phrases


def apply_display(script: str, display: dict[str, str]) -> str:
    """script 의 낱말을 표시 글자로. display 가 비었거나 걸리는 낱말이 없으면 입력 문자열을 그대로 돌려준다."""
    if not display or not script:
        return script
    words, phrases = _tables(display)
    pat = _pattern(words, phrases)
    if pat is None:
        return script
    table = {**words, **phrases}
    parts = _MARKER.split(script)  # 홀수 번째가 마커
    out = [p if i % 2 else pat.sub(lambda m: table[m.group(0)], p) for i, p in enumerate(parts)]
    return "".join(out)


def _kinds(script: str, scene_in: dict, template: str | None) -> set[str]:
    return {v.kind for v in validate_script(script, scene_in["target_chars"], len(scene_markers(scene_in)), template in ANY_ORDER_TEMPLATES)}


def apply_display_terms(script_dir: Path, scenes_input: Path, display: dict[str, str]) -> dict:
    """script_dir/scenes.json 의 장면 대본에 표시 글자를 적용한다 (scenes_input: 같은 순서의 장면 입력, 검사에 쓴다).
    display 가 비었으면 아무 파일도 읽거나 쓰지 않고 {} 를 돌려준다. 돌려주는 것: {"changed": [장면 번호], "skipped": [장면 번호]} (0부터)."""
    if not display:
        return {}
    scenes_path, result_path = Path(script_dir) / "scenes.json", Path(script_dir) / "result.json"
    data = json.loads(scenes_path.read_text(encoding="utf-8"))
    ins = json.loads(Path(scenes_input).read_text(encoding="utf-8"))["scenes"]
    result = json.loads(result_path.read_text(encoding="utf-8"))
    changed: list[int] = []
    skipped: list[int] = []
    for i, sc in enumerate(data["scenes"]):
        old = sc["script"]
        new = apply_display(old, display)
        if new == old:
            continue
        if _kinds(new, ins[i], sc.get("template")) - _kinds(old, ins[i], sc.get("template")):
            skipped.append(i)
            continue
        sc["script"] = new
        changed.append(i)
        stat = next((s for s in result.get("scenes", []) if s.get("scene_index") == i), None)
        if stat is not None:
            clean = parse_markers(new).clean_text
            stat["clean_chars"], stat["sentences"] = len(clean), len(split_sentences(clean))
    if changed:
        scenes_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result["display_terms"] = {"changed": changed, "skipped": skipped}
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"changed": changed, "skipped": skipped}
