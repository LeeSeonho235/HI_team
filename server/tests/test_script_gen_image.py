"""그림 씬(image_focus)의 script_gen 테스트. 실제 호출 없음 (가짜 LLM + 소켓 차단, 생성한 단색 png 만 사용)."""

import hashlib
import json
import socket
import urllib.request

import pytest
from PIL import Image

from pipeline import script_gen as sg

# 그림이 없는 씬의 프롬프트(system, user, 재요청 포함)를 그림 지원을 넣기 전 코드(HEAD)로 계산한 해시. 바뀌면 안 된다.
# 2026-10-29 갱신 (대본 말투 C1안·순서 표현): script.md 규칙 1(역할별 말투, 씬 안에서 섞지 않기, 맞장구 말투 금지),
# 역할 문구 3개(도입·마무리 합니다체, 본론 해요체, 마무리 예고 예시 "뵙겠습니다"), 새 규칙 8(rules:order)만 바뀌었다.
# 30가지 모두 이전 프롬프트(3de8e2c)에서 이 부분만 다른 것을 확인한 뒤 값을 바꿨다. 다른 문구가 바뀌면 여전히 실패해야 한다.
# 2026-10-30 갱신 (마커 단어 누락): 마커가 있는 title_bullets 24가지에 script.md 끝 markers:word_common 한 줄만 더해졌다.
# 마커가 없는 section_title 6가지는 그대로다. 이전 프롬프트(1e258eb)와 비교해 이 한 줄만 다른 것을 확인했다.
# 2026-10-30 갱신 (길이 안내·지어내지 않기·말하기): 규칙 2(쉼표로 잇지 않기, 같은 말끝 반복 금지), 3(STEP 표기),
# 5("정확히 N문장, 문장당 약 c자, 어떤 문장도 45자 이하"), 6(평가·효과·인과·순위 금지, 빈 원문)과 마커 단어 규칙 줄의 들여쓰기만 바뀌었다.
# 30가지 모두 이전 프롬프트(c77321d)에서 이 부분만 다른 것을 확인했다.
# 2026-10-30 갱신 (빈 원문 문구): 규칙 6의 "아직 정해지지 않았다고만 말합니다"를 "말하지 않고 넘어갑니다"로 바꾼 한 줄만 다르다
# (정해지지 않았다는 말도 원문에 없는 주장이라 J1 에 걸렸다). 함께 규칙 3의 STEP 표기 문구를 "번호로 세지 말고 그 단계의 이름으로
# 바꿔 말합니다"로 바꿨다 ("두 번째 단계"처럼 말해 규칙 8 순서 표현과 부딪혔다). 30가지 모두 이전 프롬프트(de30194)와 비교해
# 이 두 줄만 다른 것을 확인했다.
# 2026-10-31 갱신 (마커 순서): 마커가 2개 이상인 title_bullets 18가지에 script.md 끝 markers:screen_order 한 줄(원문 순서와 달라도
# 화면 키워드 순서대로 말하기)이 더해지고, 재요청의 marker_order 안내가 마커마다 키워드를 짚는 문구로 바뀌었다(OSI 씬이 원문 순서를
# 따라 두 번 다 e3, e2, e1 로 실패). 마커 0~1개(section_title 6, title_bullets 1개 6)는 그대로다. 이전 프롬프트(cfc8b03)와
# 비교해 이 두 줄만 다른 것을 확인했다.
# 2026-11-24 갱신 (마무리 문구): script.md role:outro 문단(다음 강의 예고 -> 자료에 맞는 짧은 마무리, 후속 암시 금지)과 guide:recap 끝 문장만 바뀌었다.
# 해시가 바뀐 것은 outro 역할 프롬프트뿐이고 intro·body 는 그대로다 (스크립트로 확인).
# 2026-12-02 갱신 (숫자·단위 표기): script.md 규칙 7에 숫자와 단위를 원문 표기 그대로 쓰는 줄이 더해졌다. 30가지 모두 이전 프롬프트(b801f70)와 비교해 이 한 줄만 다른 것을 확인했다.
NO_IMAGE_PROMPT_HASHES = json.loads(
    r'''{"section_title|0|body|nosrc": "ab11b0b1b46e5e39", "section_title|0|body|src": "0c3c801d70361e69", "section_title|0|intro|nosrc": "0abb424aaf7b05c3", "section_title|0|intro|src": "b8b6868dd4cd11ce", "section_title|0|outro|nosrc": "0ad6953cfe3788a6", "section_title|0|outro|src": "9db8427d8af151c4", "title_bullets|1|body|nosrc": "b743b1c35db0b0cf", "title_bullets|1|body|src": "5d38a07f91e3d8f9", "title_bullets|1|intro|nosrc": "4ea2bd7e672c83bf", "title_bullets|1|intro|src": "f6611a0bd14a58e1", "title_bullets|1|outro|nosrc": "f7b94841e36e15b9", "title_bullets|1|outro|src": "2bb2b00b6bce02bf", "title_bullets|2|body|nosrc": "a70aae4135c7ac94", "title_bullets|2|body|src": "9db8233f8ffb4cf7", "title_bullets|2|intro|nosrc": "82492ffabacfa05c", "title_bullets|2|intro|src": "2d3f612880549feb", "title_bullets|2|outro|nosrc": "6ff47ccfced7f8c0", "title_bullets|2|outro|src": "1b334b87cacfbbdf", "title_bullets|3|body|nosrc": "f83042cc4c3245ea", "title_bullets|3|body|src": "fe262b787b5b992e", "title_bullets|3|intro|nosrc": "35bc395f2291f5ec", "title_bullets|3|intro|src": "b017f6be28a261dd", "title_bullets|3|outro|nosrc": "9fe2ddcf97121101", "title_bullets|3|outro|src": "64687179d1f50f00", "title_bullets|4|body|nosrc": "3d4d260f955a4dee", "title_bullets|4|body|src": "0de8de5aa2d43ab7", "title_bullets|4|intro|nosrc": "ce699dc9ea9d52c6", "title_bullets|4|intro|src": "8a1a37eceb5bd267", "title_bullets|4|outro|nosrc": "fab89a035925b29e", "title_bullets|4|outro|src": "26e659210d81e894"}'''
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


class FakeLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, system, prompt, schema, images=None):
        self.calls.append((system, prompt))
        return schema(script=self.responses.pop(0))


def png(path, size=(64, 48), color=(200, 30, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def img_scene(**kw):
    base = {
        "section": "S", "title": "그림 제목", "template": "image_focus", "bullets": ["캡션 하나", "캡션 둘"],
        "image": {"path": "media/fig.png"}, "source_text": "원문 설명입니다.", "role": "body", "target_chars": 200,
    }  # fmt: skip
    return {**base, **kw}


def write_input(tmp_path, scenes):
    png(tmp_path / "media" / "fig.png")
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return p


def run(tmp_path, scenes, llm=None, **kw):
    return sg.run_script_gen(write_input(tmp_path, scenes), tmp_path / "out", llm=llm, model_label="mock",
                             max_scenes=None, say=lambda s: None, **kw)  # fmt: skip


# ---------------------------------------------------------------- 입력 검증


@pytest.mark.parametrize("n", [0, 1, 2, 3])
def test_image_scene_passes_validation(n):
    scenes = sg.validate_slides({"scenes": [img_scene(bullets=["캡션"] * n)]})
    assert scenes[0]["image"] == {"path": "media/fig.png"} and scenes[0]["template"] == "image_focus"


def test_image_is_only_kept_when_given():
    sc = sg.validate_slides({"scenes": [{"section": "S", "title": "T", "bullets": ["a"]}]})[0]
    assert "image" not in sc  # 그림이 없는 씬의 출력 dict 는 그대로


def test_image_ref_is_normalized_to_path_only():
    sc = sg.validate_slides({"scenes": [img_scene(image={"path": "media/fig.png", "width": 9999})]})[0]
    assert sc["image"] == {"path": "media/fig.png"}  # 단계 사이에는 path 만 전달한다


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"image": None}, "image 가 필요합니다"),  # 그림이 필요한데 없는 image_focus
        ({"template": "title_bullets"}, "image 를 쓸 수 없습니다"),  # 그림이 있는데 title_bullets
        ({"template": "steps", "bullets": ["a", "b"]}, "image 를 쓸 수 없습니다"),
        ({"bullets": ["a", "b", "c", "d"]}, "0~3개"),  # 캡션은 최대 3개
        ({"image": {"path": "/etc/fig.png"}}, "절대경로"),
        ({"image": {"path": "../fig.png"}}, r"\.\."),
        ({"image": {"path": "media/fig.bmp"}}, "확장자"),
        ({"image": {"path": "media/fig.PNG"}}, "확장자"),
        ({"image": "media/fig.png"}, "객체"),
        ({"image": {}}, "image.path"),
    ],
)
def test_invalid_image_scene_is_rejected(patch, needle):
    with pytest.raises(sg.ScriptInputError, match=needle):
        sg.validate_slides({"scenes": [img_scene(**patch)]})


def test_missing_image_file_is_rejected_before_any_call(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [img_scene()]}, ensure_ascii=False), encoding="utf-8")  # media/fig.png 없음
    llm = FakeLLM()
    with pytest.raises(sg.ScriptInputError, match="찾을 수 없"):
        sg.run_script_gen(p, tmp_path / "out", llm=llm, model_label="x", say=lambda s: None)
    assert llm.calls == [] and not (tmp_path / "out" / "scenes.json").exists()


def test_image_path_escaping_input_dir_is_rejected(tmp_path):
    png(tmp_path / "outside" / "fig.png")
    base = tmp_path / "base"
    (base / "media").mkdir(parents=True)
    (base / "media" / "fig.png").symlink_to(tmp_path / "outside" / "fig.png")
    p = base / "in.json"
    p.write_text(json.dumps({"scenes": [img_scene()]}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(sg.ScriptInputError, match="밖"):
        sg.run_script_gen(p, tmp_path / "out", llm=None, model_label="mock", say=lambda s: None)


# ---------------------------------------------------------------- 마커 N+1개 (e1 = 그림)


@pytest.mark.parametrize(("n", "markers"), [(0, ["e1"]), (1, ["e1", "e2"]), (2, ["e1", "e2", "e3"]), (3, ["e1", "e2", "e3", "e4"])])
def test_markers_are_n_plus_one(n, markers):
    sc = sg.validate_slides({"scenes": [img_scene(bullets=["캡션"] * n)]})[0]
    assert sg.scene_markers(sc) == markers


def test_validate_script_requires_image_marker_first():
    ok = "{{e1}}이 그림을 보면 구조가 보여요. 이어서 {{e2}}캡션을 볼게요."
    assert sg.validate_script(ok, len(sg.parse_markers(ok).clean_text), 2) == []
    swapped = "{{e2}}캡션을 먼저 볼게요. {{e1}}이 그림을 보면 구조가 보여요."
    assert [v.kind for v in sg.validate_script(swapped, len(sg.parse_markers(swapped).clean_text), 2)] == ["marker_order"]
    missing = "{{e2}}캡션을 볼게요."
    assert "marker_set" in [v.kind for v in sg.validate_script(missing, len(sg.parse_markers(missing).clean_text), 2)]


# ---------------------------------------------------------------- 프롬프트


def _prompt(scene):
    sc = sg.validate_slides({"scenes": [scene]})[0]
    return sg.build_prompts(sc)


def test_image_prompt_has_picture_rules_and_item_list():
    system, user = _prompt(img_scene())
    assert "e1은 그림입니다" in system
    assert "그림 내용을 설명하지 말고" in system and "원문 텍스트와 발표자 노트 범위 안에서만" in system
    assert "이 그림을 보면" in system
    assert "{{e1}}, {{e2}}, {{e3}}를 각각 정확히 한 번씩" in system and "e1 → e2 → e3" in system
    assert "키워드 2개(e2부터)" in system
    assert user.index("e1: (그림") < user.index("e2: 캡션 하나") < user.index("e3: 캡션 둘")
    assert "원문 설명입니다." in user


def test_picture_only_prompt_has_single_marker_and_no_caption_text():
    system, user = _prompt(img_scene(bullets=[]))
    assert "마커 {{e1}}을 정확히 한 번" in system and "e2" not in system and "e3" not in system
    assert "화면에는 제목과 그림 1장(e1)만 보이고" in system
    assert "e1: (그림" in user and "e2:" not in user


def test_picture_only_without_source_tells_not_to_describe_picture():
    _, user = _prompt(img_scene(bullets=[], source_text=""))
    assert "그림 내용은 설명하지 마세요" in user
    _, user2 = _prompt(img_scene(source_text=""))
    assert "그림 내용은 설명하지 마세요" in user2


def test_retry_prompt_for_image_scene_names_all_markers():
    sc = sg.validate_slides({"scenes": [img_scene()]})[0]
    _, user = sg.build_prompts(sc, [sg.Violation("marker_set", {"found": 1, "expected": 3})], "이전")
    assert "{{e1}}, {{e2}}, {{e3}}를 각각 정확히 한 번씩" in user


@pytest.mark.parametrize("template", ["title_bullets", "section_title"])
def test_prompts_of_scenes_without_image_are_unchanged(template):
    words = ["하나", "둘", "셋", "넷"]
    checked = 0
    for n in range(5):
        if (template == "section_title") != (n == 0):
            continue
        for role in ("intro", "body", "outro"):
            for src in ("", "원문 설명입니다."):
                sc = sg.validate_slides({"scenes": [{"section": "S", "title": "제목", "bullets": words[:n], "template": template,
                                                     "source_text": src, "role": role, "target_chars": 200}]})[0]
                system, user = sg.build_prompts(sc)
                retry = sg.build_prompts(sc, [sg.Violation("marker_order")], "이전 대본")
                digest = hashlib.sha256(json.dumps([system, user, retry], ensure_ascii=False).encode()).hexdigest()[:16]
                assert digest == NO_IMAGE_PROMPT_HASHES[f"{template}|{n}|{role}|{'src' if src else 'nosrc'}"], (n, role, src)
                checked += 1
    assert checked == (6 if template == "section_title" else 24)


# ---------------------------------------------------------------- mock 대본


@pytest.mark.parametrize("n", [0, 1, 2, 3])
@pytest.mark.parametrize("role", ["intro", "body", "outro"])
def test_mock_script_for_image_scene_passes_validate_script(n, role):
    target = {"intro": 230, "body": 200, "outro": 230}[role]
    sc = sg.validate_slides({"scenes": [img_scene(bullets=["캡션 항목"] * n, role=role, target_chars=target)]})[0]
    script = sg.template_script(sc)
    assert sg.validate_script(script, target, n + 1) == []
    assert [m.id for m in sg.parse_markers(script).markers] == [f"e{i}" for i in range(1, n + 2)]


@pytest.mark.parametrize(("role", "target"), [("intro", 100), ("body", 60), ("outro", 100)])
def test_mock_script_for_picture_only_low_targets(role, target):
    sc = sg.validate_slides({"scenes": [img_scene(bullets=[], role=role, target_chars=target, source_text="")]})[0]
    script = sg.template_script(sc)
    assert sg.validate_script(script, target, 1) == []
    assert sg.parse_markers(script).markers[0].id == "e1"


def test_mock_script_without_image_is_unchanged_for_title_bullets():
    sc = sg.validate_slides({"scenes": [{"section": "S", "title": "제목", "bullets": ["하나", "둘", "셋"], "role": "body",
                                         "target_chars": 140}]})[0]
    script = sg.template_script(sc)
    assert script.startswith("{{e1}}하나부터 볼게요.") and "{{e2}}둘을 볼게요" in script and "마지막은 {{e3}}셋이에요" in script


# ---------------------------------------------------------------- scenes.json 의 image 와 media 복사


def test_scenes_json_carries_relative_image_and_copies_media(tmp_path):
    result = run(tmp_path, [img_scene(), {"section": "S", "title": "일반", "bullets": ["하나", "둘"], "role": "outro", "target_chars": 230}])
    out = tmp_path / "out"
    scenes = json.loads((out / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    assert scenes[0]["template"] == "image_focus" and scenes[0]["image"] == {"path": "media/fig.png"}
    assert "image" not in scenes[1]
    assert (out / "media" / "fig.png").read_bytes() == (tmp_path / "media" / "fig.png").read_bytes()
    raw = (out / "scenes.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in raw and "/tmp/" not in raw
    assert result["scenes"][0]["markers"] == ["e1", "e2", "e3"] and result["scenes"][0]["image"] is True
    assert "image" not in result["scenes"][1]
    assert any("그림의 내용을 보지 못한다" in n for n in result["notes"])


def test_notes_have_no_image_line_without_image_scenes(tmp_path):
    result = run(tmp_path, [{"section": "S", "title": "일반", "bullets": ["하나", "둘", "셋"], "role": "body", "target_chars": 140}])
    assert result["notes"] == sg.LIMITATION_NOTES


def test_real_llm_path_uses_image_prompt_and_validates_markers(tmp_path):
    script = "{{e1}}이 그림을 보면 흐름이 보여요. 이어서 {{e2}}캡션 하나를 볼게요. 마지막은 {{e3}}캡션 둘이에요."
    n = len(sg.parse_markers(script).clean_text)
    llm = FakeLLM(script)
    result = run(tmp_path, [img_scene(target_chars=n)], llm=llm)
    assert len(llm.calls) == 1 and "e1은 그림입니다" in llm.calls[0][0]
    assert result["scenes"][0]["markers"] == ["e1", "e2", "e3"]


def test_real_llm_retry_when_image_marker_is_missing(tmp_path):
    bad = "{{e2}}캡션 하나를 볼게요. 마지막은 {{e3}}캡션 둘이에요."
    good = "{{e1}}이 그림을 보면 흐름이 보여요. 이어서 {{e2}}캡션 하나를 볼게요. 마지막은 {{e3}}캡션 둘이에요."
    n = len(sg.parse_markers(good).clean_text)
    llm = FakeLLM(bad, good)
    run(tmp_path, [img_scene(target_chars=n)], llm=llm)
    assert len(llm.calls) == 2 and "{{e1}}, {{e2}}, {{e3}}를 각각 정확히 한 번씩" in llm.calls[1][1]
