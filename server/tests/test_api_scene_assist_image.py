"""AI 도우미의 사진 한 장 (이미지 포함 요청 -> image_focus 제안 -> 적용) 과 사진 빼기. 가짜 LLM·가짜 렌더러만 쓴다. 실제 호출 없음.

기존 도우미 테스트(test_api_scene_assist.py)의 fixture 를 그대로 쓰고, 거기 있는 테스트는 건드리지 않는다.
"""

import io
import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_api import FakeRender  # noqa: F401
from test_api_scene_assist import SCENE, Assist, FakeLLM, ctx, names_free, tree  # noqa: F401
from test_api_scene_edit import EditRender
from test_api_scene_edit_doc import approved, build_doc

from api import scene_assist
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from media.images import MAX_IMAGE_BYTES
from providers.llm.assist_mock import AssistMockLLM


def pic(fmt="PNG", size=(400, 300), color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


class SpyLLM(AssistMockLLM):
    """AI 에 간 사진(경로, 크기, 형식)을 기록한다."""

    def __init__(self):
        super().__init__()
        self.sent = []

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        for p in images or []:
            with open(p, "rb") as f, Image.open(f) as im:
                self.sent.append((os.path.basename(p), im.format, im.size))
        return super().generate_json(system, prompt, schema, images, timeout)


def ask_photo(a, data=None, name="a.png", ctype="image/png", n=SCENE, prompt="이 사진을 넣어 주세요", extra=None):
    data = pic() if data is None else data
    return a.c.post(a.url(n), data={"prompt": prompt, **(extra or {})}, files={"image": (name, data, ctype)})


def media_dir(env):
    return env.video / "2_script" / "media"


# ---------------------------------------------------------------- 제안


def test_photo_suggest_sends_small_copy_and_changes_nothing(ctx):
    llm = ctx.use(SpyLLM())
    before = tree(ctx.env.dir)
    r = ask_photo(ctx, pic(size=(3000, 2000)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["after"]["template"] == "image_focus" and body["template_changed"] is True
    assert len(body["after"]["bullets"]) <= 3
    assert body["image"]["action"] == "add" and body["image"]["thumb"].startswith("data:image/jpeg;base64,") and body["image"]["before_thumb"] is None
    assert body["voice_kept"] is True  # 대본 글자는 그대로 (마커만 다시 넣었다)
    assert "photo_tone_differs" in body["notes"] and "photo_not_in_pptx" in body["notes"]
    assert llm.sent == [("photo.jpg", "JPEG", (768, 512))]  # AI 에는 줄인 사본만
    after = tree(ctx.env.dir)
    new = set(after) - set(before)
    assert len(new) == 2 and all(k.startswith(scene_assist.PROPOSAL_DIR + "/") for k in new)  # 제안 + 임시 사진 (3_script/media 에는 아직 없다)
    assert {k: v for k, v in after.items() if k not in new} == before
    assert ctx.env.render.scenes == [] and names_free(r.text)
    assert not any("assist-img-" in str(p) for p in ctx.env.dir.rglob("*"))


def test_text_only_response_shape_is_unchanged(ctx):
    ctx.use(AssistMockLLM())
    body = ctx.ask().json()
    assert "image" not in body and "voice_kept" not in body


def test_photo_prompt_asks_for_image_focus_and_context_is_one_scene(ctx):
    llm = ctx.use(AssistMockLLM())
    other = ctx.env.scenes()["scenes"][0]["title"]
    assert ask_photo(ctx).status_code == 200
    system, user = llm.calls[0]
    assert "image_focus" in system and "{{e1}}" in system and other not in user and "<scene>" in user


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [
        (b"not an image", "a.png", "assist_image_invalid"),
        (pic("GIF"), "a.gif", "assist_image_type"),
        (pic("PNG"), "a.txt", "assist_image_type"),
        (pic("PNG"), "a.jpg", "assist_image_type"),  # 확장자와 실제 형식이 다르다
        (pic("PNG", size=(10, 10)), "a.png", "assist_image_invalid"),  # 너무 작다
        (pic("JPEG"), "noext", "assist_image_type"),
    ],
)
def test_bad_photos_are_refused_before_any_call(ctx, data, name, code):
    llm = ctx.use(FakeLLM({}))
    before = tree(ctx.env.dir)
    r = ask_photo(ctx, data, name)
    assert r.status_code == STATUS_CODES[code] and r.json() == {"error": code, "message": ERROR_MESSAGES[code]}
    assert not llm.calls and tree(ctx.env.dir) == before and names_free(r.text)


def test_too_large_and_too_many_pixels(ctx, monkeypatch):
    llm = ctx.use(FakeLLM({}))
    monkeypatch.setattr(scene_assist, "MAX_IMAGE_BYTES", 1000)
    monkeypatch.setattr("api.main.MAX_IMAGE_BYTES", 1000)
    r = ask_photo(ctx, pic(size=(600, 600)))
    assert r.status_code == 413 and r.json()["error"] == "assist_image_too_large"
    monkeypatch.undo()
    monkeypatch.setattr(scene_assist, "MAX_IMAGE_PIXELS", 10_000)
    r = ask_photo(ctx, pic(size=(300, 300)))
    assert r.status_code == 413 and r.json()["error"] == "assist_image_pixels"
    assert not llm.calls
    assert MAX_IMAGE_BYTES == 20 * 1024 * 1024  # 기존 업로드 이미지 검사의 한도를 그대로 쓴다


def test_form_must_have_prompt_and_only_known_fields(ctx):
    llm = ctx.use(FakeLLM({}))
    assert ctx.c.post(ctx.url(SCENE), data={"x": "1"}, files={"image": ("a.png", pic(), "image/png")}).status_code == 400
    r = ask_photo(ctx, extra={"llm": "y"})
    assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
    r = ctx.c.post(ctx.url(SCENE), data={"prompt": ""}, files={"image": ("a.png", pic(), "image/png")})
    assert r.status_code == 400 and r.json()["error"] == "assist_prompt_invalid"
    two = [("image", ("a.png", pic(), "image/png")), ("image", ("b.png", pic(), "image/png"))]
    assert ctx.c.post(ctx.url(SCENE), data={"prompt": "x"}, files=two).status_code in (400, 422)
    assert not llm.calls


def test_remove_image_flag_rules(ctx):
    llm = ctx.use(AssistMockLLM())
    r = ctx.c.post(ctx.url(SCENE), json={"prompt": "사진을 빼 주세요", "remove_image": True})
    assert r.status_code == 409 and r.json()["error"] == "assist_no_photo"  # 사진이 없는 장면
    for body in ({"prompt": "x", "remove_image": "yes"}, {"prompt": "x", "other": 1}, {"remove_image": True}):
        assert ctx.c.post(ctx.url(SCENE), json=body).status_code == 400
    assert not llm.calls


# ---------------------------------------------------------------- 적용


def apply_photo(a, n=SCENE, data=None):
    llm = a.use(AssistMockLLM())
    body = ask_photo(a, data, n=n).json()
    r = a.apply(body["proposal_id"], n=n)
    assert r.status_code == 202, r.text
    a.env.wait_edit()
    assert a.env.manager.wait_idle()
    return body, llm


def test_apply_photo_writes_media_and_scene_image(ctx):
    env = ctx.env
    scenes_path, input_path = env.video / "2_script" / "scenes.json", env.video / "1_scenes" / "scenes_input.json"
    others = [s for i, s in enumerate(env.read(scenes_path)["scenes"], 1) if i != SCENE]
    body, _ = apply_photo(ctx)
    new, new_in = env.read(scenes_path)["scenes"], env.read(input_path)["scenes"]
    scene = new[SCENE - 1]
    assert scene["template"] == new_in[SCENE - 1]["template"] == "image_focus"
    ref = scene["image"]
    assert set(ref) == {"path"} and ref["path"].startswith("media/assist_") and ref["path"].endswith(".png")
    saved = media_dir(env) / ref["path"].removeprefix("media/")
    assert saved.is_file() and Image.open(saved).format == "PNG"
    assert [s for i, s in enumerate(new, 1) if i != SCENE] == others
    assert scene["script"] == body["after"]["script"]
    assert not list((env.dir / scene_assist.PROPOSAL_DIR).glob("*"))  # 제안과 임시 사진은 지운다
    assert env.scenes()["scenes"][SCENE - 1]["template"] == "image_focus"
    assert not (env.video / "edits" / scene_assist.PENDING_INPUT).exists()


def test_apply_photo_with_same_script_reuses_voice(ctx):
    env = ctx.env
    before = env.scenes()["scenes"][SCENE - 1]["script"]
    body, _ = apply_photo(ctx)
    assert body["voice_kept"] is True and scene_assist._clean_text(body["after"]["script"]) == scene_assist._clean_text(before)
    history = env.read(env.video / "edits" / "history.json")["edits"][-1]
    assert history["state"] == "done" and history["template"]["after"] == "image_focus"
    # 설명형이 아닌 장면이 되면 이웃의 전환 효과가 달라져 이웃도 다시 렌더된다 (미리보기의 rerender 가 미리 알려 준 만큼)
    assert body["rerender"]["scenes"] == len(set(env.render.scenes)) == 1 + body["rerender"]["neighbors"]
    assert SCENE in env.render.scenes


def test_failed_photo_apply_restores_files_and_removes_new_photo(tmp_path):
    ok = EditRender()
    app, manager, settings, _ = build_doc(tmp_path, edit_render=ok)
    with TestClient(app) as c:
        a = Assist(approved(c, manager, settings, ok))
        env = a.env
        a.use(AssistMockLLM())
        body = ask_photo(a).json()
        paths = [env.video / "2_script" / "scenes.json", env.video / "1_scenes" / "scenes_input.json"]
        before = [p.read_bytes() for p in paths]
        manager.edit_fn.keywords["render"] = EditRender(fail=True)
        assert a.apply(body["proposal_id"]).status_code == 202
        done = env.wait_edit(states=("failed",))
        assert done["edit"]["state"] == "failed"
        assert [p.read_bytes() for p in paths] == before
        assert not media_dir(env).exists() or not list(media_dir(env).glob("assist_*"))  # 새 사진 파일도 되돌린다
        assert (env.dir / scene_assist.PROPOSAL_DIR / f"{body['proposal_id']}.json").exists()  # 제안은 남아 다시 시도할 수 있다


def test_remove_photo_returns_to_explainer_and_replace_works(ctx):
    env = ctx.env
    apply_photo(ctx)
    scenes_path = env.video / "2_script" / "scenes.json"
    old_ref = env.read(scenes_path)["scenes"][SCENE - 1]["image"]
    # 사진이 있는 장면: 글만 고치는 요청은 그대로 안 된다 (사진 빼기나 새 사진으로 바꾸기만)
    r = ctx.ask()
    assert r.status_code == 409 and r.json()["error"] == "assist_unsupported"
    # 새 사진으로 바꾸기
    llm = ctx.use(AssistMockLLM())
    body = ask_photo(ctx, pic(color=(10, 200, 10))).json()
    assert body["image"]["action"] == "replace" and body["image"]["before_thumb"].startswith("data:image/jpeg")
    # 사진 빼기
    r = ctx.c.post(ctx.url(SCENE), json={"prompt": "사진을 빼 주세요", "remove_image": True})
    assert r.status_code == 200, r.text
    rm = r.json()
    assert rm["image"] == {"action": "remove", "thumb": None, "before_thumb": rm["image"]["before_thumb"]} and rm["image"]["before_thumb"]
    assert rm["after"]["template"] in scene_assist.ALLOWED_TEMPLATES and rm["before"]["template"] == "image_focus"
    assert "image_focus" in llm.calls[-1][0] and "사진은 빼야" in llm.calls[-1][0]
    assert ctx.apply(rm["proposal_id"]).status_code == 202
    env.wait_edit()
    assert env.manager.wait_idle()
    scene = env.read(scenes_path)["scenes"][SCENE - 1]
    assert "image" not in scene and scene["template"] == rm["after"]["template"]
    assert (media_dir(env) / old_ref["path"].removeprefix("media/")).is_file()  # 이전 사진 파일은 지우지 않는다 (되돌리기용)


def test_photo_proposal_tampering_is_refused(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    pid = ask_photo(ctx).json()["proposal_id"]
    pfile = env.dir / scene_assist.PROPOSAL_DIR / f"{pid}.json"
    data = json.loads(pfile.read_text(encoding="utf-8"))
    for bad in ("../../x.png", "assist_zz.png", "evil.png"):
        data["image"] = {"name": bad}
        pfile.write_text(json.dumps(data), encoding="utf-8")
        r = ctx.apply(pid)
        assert r.status_code == 404 and r.json()["error"] == "proposal_not_found"
    # 사진 파일이 없어도 거절
    data["image"] = {"name": data["new_scene"]["image"]["path"].removeprefix("media/")}
    pfile.write_text(json.dumps(data), encoding="utf-8")
    next(pfile.parent.glob("*.img.*")).unlink()
    assert ctx.apply(pid).status_code == 404


def test_photo_apply_after_scene_changed_is_stale(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    pid = ask_photo(ctx).json()["proposal_id"]
    assert env.post(SCENE + 1, "edit", env.new_script(SCENE + 1)).status_code == 202
    env.wait_edit()
    assert env.manager.wait_idle()
    r = ctx.apply(pid)
    assert r.status_code == 409 and r.json()["error"] == "proposal_stale"


# ---------------------------------------------------------------- 임시 사진 정리


def test_old_and_orphan_photos_are_cleaned_and_capped(ctx):
    env = ctx.env
    ctx.use(AssistMockLLM())
    first = ask_photo(ctx).json()["proposal_id"]
    d = env.dir / scene_assist.PROPOSAL_DIR
    old = time.time() - scene_assist.PROPOSAL_TTL_SEC - 10
    for p in d.glob(f"{first}.*"):
        os.utime(p, (old, old))
    orphan = d / ("f" * 32 + ".img.png")
    orphan.write_bytes(b"x")
    os.utime(orphan, (old, old))
    fresh_orphan = d / ("e" * 32 + ".img.png")
    fresh_orphan.write_bytes(b"x")
    assert ask_photo(ctx).status_code == 200  # 새 제안을 저장할 때 정리한다
    assert not list(d.glob(f"{first}.*")) and not orphan.exists() and fresh_orphan.exists()
    assert ctx.apply(first).status_code == 404
    fresh_orphan.unlink()
    for _ in range(scene_assist.MAX_PROPOSALS + 3):
        assert ask_photo(ctx).status_code == 200
    assert len(list(d.glob("*.json"))) <= scene_assist.MAX_PROPOSALS and len(list(d.glob("*.img.*"))) <= scene_assist.MAX_PROPOSALS


def test_expired_photo_proposal_is_removed_on_apply(ctx):
    ctx.use(AssistMockLLM())
    pid = ask_photo(ctx).json()["proposal_id"]
    d = ctx.env.dir / scene_assist.PROPOSAL_DIR
    old = time.time() - scene_assist.PROPOSAL_TTL_SEC - 10
    for p in d.glob(f"{pid}.*"):
        os.utime(p, (old, old))
    assert ctx.apply(pid).status_code == 404
    assert not list(d.glob(f"{pid}.*"))


# ---------------------------------------------------------------- 그 밖

def test_new_error_messages_are_plain_and_name_free():
    codes = ("assist_image_type", "assist_image_too_large", "assist_image_pixels", "assist_image_invalid", "assist_no_photo")
    for c in codes:
        assert c in STATUS_CODES and names_free(ERROR_MESSAGES[c]) and ERROR_MESSAGES[c].endswith(".")
    assert "20MB" in ERROR_MESSAGES["assist_image_too_large"]


def test_prepare_image_normalizes_and_strips_metadata():
    buf = io.BytesIO()
    im = Image.new("RGB", (500, 400), (1, 2, 3))
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    im.save(buf, "JPEG", exif=exif)
    p = scene_assist.prepare_image(buf.getvalue(), "Photo.JPEG")
    assert p.name.startswith("assist_") and p.name.endswith(".jpg") and len(p.name) == len("assist_") + 16 + 4
    assert b"SecretCamera" not in p.store and Image.open(io.BytesIO(p.store)).size == (500, 400)
    assert p.ref == {"path": f"media/{p.name}"}
    q = scene_assist.prepare_image(buf.getvalue(), "other.jpg")
    assert q.name == p.name  # 같은 내용은 같은 이름
    big = scene_assist.prepare_image(pic(size=(4000, 1000)), "b.png")
    assert max(Image.open(io.BytesIO(big.store)).size) == scene_assist.STORE_MAX_SIDE
    webp = scene_assist.prepare_image(pic("WEBP"), "c.webp")
    assert webp.name.endswith(".webp")
