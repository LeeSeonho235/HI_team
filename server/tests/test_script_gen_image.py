"""그림 씬(image_focus)의 script_gen 테스트. 실제 호출 없음 (가짜 LLM + 소켓 차단, 생성한 단색 png 만 사용)."""

import hashlib
import json
import socket
import urllib.request

import pytest
from PIL import Image

from pipeline import script_gen as sg

# 그림이 없는 씬의 프롬프트(system, user, 재요청 포함)를 그림 지원을 넣기 전 코드(HEAD)로 계산한 해시. 바뀌면 안 된다.
NO_IMAGE_PROMPT_HASHES = json.loads(
    r'''{"section_title|0|body|nosrc": "5931bb60ac8f701a", "section_title|0|body|src": "f0cc8c9b7fa0d61b", "section_title|0|intro|nosrc": "24579b080205f135", "section_title|0|intro|src": "44ec2f58a8ba6298", "section_title|0|outro|nosrc": "c04b1ab82d91a474", "section_title|0|outro|src": "abc669038095742b", "title_bullets|1|body|nosrc": "2ab4105cc7d93d5d", "title_bullets|1|body|src": "c93c8d22c631667e", "title_bullets|1|intro|nosrc": "923978215b8c4654", "title_bullets|1|intro|src": "1b43c46be7635350", "title_bullets|1|outro|nosrc": "8a4032bc0abc8581", "title_bullets|1|outro|src": "e7ec437cc0b0b832", "title_bullets|2|body|nosrc": "e386194aad0ee92f", "title_bullets|2|body|src": "f63885402bf2221d", "title_bullets|2|intro|nosrc": "702b6a27394007d4", "title_bullets|2|intro|src": "f0cd9a55b4885b07", "title_bullets|2|outro|nosrc": "8dd5c23661e7fe7c", "title_bullets|2|outro|src": "ebd0b2c658f8d46f", "title_bullets|3|body|nosrc": "6710bc50553cef87", "title_bullets|3|body|src": "eaf2e6189c8f833d", "title_bullets|3|intro|nosrc": "8165b153a475773c", "title_bullets|3|intro|src": "f2f8ef46a56b7ef8", "title_bullets|3|outro|nosrc": "466435a35e3cf665", "title_bullets|3|outro|src": "43a209ee2d78f186", "title_bullets|4|body|nosrc": "f765f971dfa7b343", "title_bullets|4|body|src": "f25004348e31bceb", "title_bullets|4|intro|nosrc": "e7fc24594fec3fa2", "title_bullets|4|intro|src": "b61134c03726310f", "title_bullets|4|outro|nosrc": "f40f669d2398a2a4", "title_bullets|4|outro|src": "14f32ad341ea2050"}'''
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
