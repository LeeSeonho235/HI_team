"""웹 API 화면 배치 (POST .../edit 의 선택 필드 placement, GET .../scenes 의 placeable·placement, GET .../scenes/{n}/stage·image).

TestClient + 가짜 렌더러만. 진짜 음성 영상은 가짜 http 를 꽂은 ElevenLabsTTS 와 소켓 차단으로만 시험한다 (test_api_subtitle_size 와 같은 준비).
"""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, wait_state
from test_api_doc import MD
from test_api_scene_edit import OLD
from test_api_scene_edit import build as build_mock
from test_api_scene_edit_doc import build_doc, make_review_job
from test_api_scene_edit_real import usage_of
from test_api_subtitle_size import Job, deck_job, no_real_calls, real, settle, usage_file_bytes  # noqa: F401  (fixture)

from api.uploads import ERROR_MESSAGES, STATUS_CODES
from media.placement import PLACEABLE, is_v4, placeable

pytestmark = pytest.mark.skipif(not GOOD.exists() or not MD.exists(), reason="samples/ missing")

MOVE = {"title": {"dx": 40, "dy": -20, "s": 0.9}}


@pytest.fixture(autouse=True)
def _layout_v3(request, monkeypatch):
    """배치 기능은 버전 3 작업(템플릿마다 상자가 다른 렌더러)으로 시험하고, 이름에 v4 가 든 테스트만 기본값(v4) 작업을 쓴다."""
    if "v4" in request.node.name:
        return
    import pipeline.deck_to_video as d2v
    import pipeline.outline_to_scenes as o2s
    import pipeline.slides_to_scenes as s2s

    monkeypatch.setattr(o2s, "LAYOUT_VERSION_DOC", 3)
    monkeypatch.setattr(s2s, "LAYOUT_VERSION_PPT", 3)
    monkeypatch.setattr(d2v, "LAYOUT_VERSION_PPT", 3)


@pytest.fixture
def burn(tmp_path):
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        yield deck_job(tmp_path, c, manager, settings, render)
        assert manager.wait_idle()


def props_of(job: Job, n: int) -> bytes:
    return (job.out / "4_lecture" / "scenes" / f"{n:02d}" / "props.json").read_bytes()


def scenes_json(job: Job) -> list[dict]:
    return json.loads((job.out / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]


# ---------------------------------------------------------------- GET .../scenes


def test_view_lists_placeable_boxes_and_no_placement_by_default(burn):
    body = burn.scenes()
    for s, cur in zip(body["scenes"], scenes_json(burn), strict=True):
        want = [b for b in PLACEABLE[s["template"]] if not (b == "body" and s["template"] == "image_focus" and not cur.get("bullets"))]
        assert s["placeable"] == want
        assert "placement" not in s
    assert any("image" in s["placeable"] for s in body["scenes"])


# ---------------------------------------------------------------- POST .../edit


def test_placement_only_rerenders_that_scene_with_no_new_audio(burn):
    n = burn.first(not_template="image_focus")
    before = burn.scenes()["scenes"][n - 1]
    audio, props0 = burn.audio(), props_of(burn, n)
    r = burn.edit(n, {"placement": MOVE})
    assert r.status_code == 202 and r.json()["state"] == "running"
    assert burn.wait_edit()["edit"] == {"state": "done", "scene": n, "error": None}
    assert burn.render.scenes == [n] and burn.audio() == audio  # 그 장면만 다시 렌더, 음성은 그대로 (캐시)
    after = burn.scenes()["scenes"][n - 1]
    assert after["placement"] == MOVE and after["script"] == before["script"]
    props = json.loads(props_of(burn, n))
    assert props["placement"] == MOVE and props0 != props_of(burn, n)
    entry = burn.history()[-1]
    assert entry["kind"] == "placement" and entry["placement"] == {"boxes": 1} and entry["before_chars"] == entry["after_chars"]
    view = burn.scenes()["edits"]["history"][-1]
    assert view["kind"] == "placement" and view["boxes"] == 1 and view["scene"] == n


def test_back_to_default_restores_scene_and_props_bytes(burn):
    n = burn.first(not_template="image_focus")
    scenes0, props0 = (burn.out / "3_script" / "scenes.json").read_bytes(), props_of(burn, n)
    assert burn.edit(n, {"placement": MOVE}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    assert burn.edit(n, {"placement": {}}).status_code == 202  # {} = 기본 자리로
    assert burn.wait_edit()["edit"]["state"] == "done"
    assert "placement" not in scenes_json(burn)[n - 1]
    assert props_of(burn, n) == props0  # 키가 없으면 props 가 예전과 바이트까지 같다 (클립 지문도 같다)
    assert (burn.out / "3_script" / "scenes.json").read_bytes() == scenes0


def test_same_placement_is_not_rebuilt(burn):
    n = burn.first(not_template="image_focus")
    r = burn.edit(n, {"placement": {"title": {"dx": 0, "dy": 0, "s": 1}}})
    assert r.status_code == 200 and r.json()["changed"] is False and burn.render.scenes == []


def test_placement_with_script_and_subtitle_together(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    new = script.replace(OLD, "잠시 쉬었다가 다음 내용으로 넘어갈게요.") if OLD in script else script + " 잠시 쉬었다가 넘어갈게요."
    r = burn.edit(n, {"script": new, "subtitle": {"scale": 120}, "placement": MOVE})
    assert r.status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    s = burn.scenes()["scenes"][n - 1]
    assert s["placement"] == MOVE and s["subtitle"]["scale"] == 120 and s["script"] != script
    entry = burn.history()[-1]
    assert entry["kind"] == "script" and entry["placement"] == {"boxes": 1}  # 대본이 바뀌면 kind 는 script, 배치는 숫자만 덧붙인다


@pytest.mark.parametrize("value", [
    {"title": {"s": 0.39}}, {"title": {"s": 1.61}}, {"title": {"dx": "10"}}, {"title": {"dx": 1.5}}, {"title": {"dy": 2000}},
    {"image": {"dx": 10}}, {"subtitle": {"dx": 10}}, {"title": {"x": 1}}, [], "left", None, 3,
])  # fmt: skip
def test_bad_placement_is_refused_without_writing(burn, value):
    n = burn.first(not_template="image_focus")
    before = burn.files()
    r = burn.edit(n, {"placement": value})
    assert r.status_code == 400 and r.json() == {"error": "bad_placement", "message": ERROR_MESSAGES["bad_placement"]}
    assert burn.files() == before and burn.render.scenes == []


def test_unknown_fields_next_to_placement_are_refused(burn):
    n = burn.first(not_template="image_focus")
    before = burn.files()
    for body in ({"placement": MOVE, "tts": "real"}, {"placement": MOVE, "color": "red"}):
        r = burn.edit(n, body)
        assert r.status_code == 400 and r.json()["error"] == "bad_request"
    assert burn.files() == before


def test_image_box_moves_only_on_image_scenes(burn):
    n = burn.first(template="image_focus")
    r = burn.edit(n, {"placement": {"image": {"dx": 100, "dy": 0, "s": 0.8}}})
    assert r.status_code == 202 and burn.wait_edit()["edit"]["state"] == "done"
    assert burn.scenes()["scenes"][n - 1]["placement"] == {"image": {"dx": 100, "dy": 0, "s": 0.8}}


def test_error_code_is_registered():
    assert STATUS_CODES["bad_placement"] == 400 and "bad_placement" in ERROR_MESSAGES
    assert STATUS_CODES["image_not_found"] == 404 and "image_not_found" in ERROR_MESSAGES


# ---------------------------------------------------------------- GET .../stage, .../image


def test_stage_has_props_without_audio_cues_script(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    r = burn.c.get(burn.url(n, "stage"))
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"props", "placeable", "subtitle_line", "text_rules"}
    assert not {"audioSrc", "cues", "subtitles"} & set(body["props"])
    assert body["props"]["title"] and body["props"]["durationInSeconds"] > 0
    assert isinstance(body["subtitle_line"], str) and body["subtitle_line"]
    assert script not in json.dumps(body, ensure_ascii=False)  # 대본 본문은 나가지 않는다


def test_stage_and_image_of_a_photo_scene(burn):
    n = burn.first(template="image_focus")
    props = burn.c.get(burn.url(n, "stage")).json()["props"]
    assert props["image"]["src"] == f"/api/jobs/{burn.job_id}/scenes/{n}/image"
    r = burn.c.get(props["image"]["src"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/") and r.content
    m = burn.first(not_template="image_focus")
    r = burn.c.get(burn.url(m, "image"))
    assert r.status_code == 404 and r.json()["error"] == "image_not_found"


def test_stage_without_burned_subtitles_has_no_line(tmp_path):
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        job = deck_job(tmp_path, c, manager, settings, render, subtitles=None)
        n = job.first(not_template="image_focus")
        assert c.get(job.url(n, "stage")).json()["subtitle_line"] is None
        assert c.get(job.url(99, "stage")).json()["error"] == "scene_out_of_range"
        assert manager.wait_idle()


def test_longest_line_looks_at_every_language():
    from api.scene_layout import longest_subtitle_line

    ko = [{"start": 0, "end": 1, "lines": ["짧은 줄"]}, {"start": 1, "end": 2, "lines": ["조금 더 긴 자막 줄이에요", "둘"]}]
    en = [{"start": 0, "end": 1, "lines": ["A much longer English subtitle line here"]}]
    assert longest_subtitle_line([ko]) == "조금 더 긴 자막 줄이에요"
    assert longest_subtitle_line([ko, en]) == "A much longer English subtitle line here"
    assert longest_subtitle_line([]) is None and longest_subtitle_line([[{"lines": [" "]}]]) is None


# ---------------------------------------------------------------- 흐름 B, 진짜 음성


def test_doc_flow_placement_only(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = make_review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve", json={"subtitles": "burn"}).status_code == 202
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        job = Job(c, manager, settings, job_id, render, out_sub="video")
        n = next(s["n"] for s in job.scenes()["scenes"] if "body" in s["placeable"])
        audio = job.audio()
        assert job.edit(n, {"placement": {"body": {"dx": 0, "dy": -40, "s": 1}}}).status_code == 202
        assert job.wait_edit()["edit"]["state"] == "done" and render.scenes == [n] and job.audio() == audio
        assert job.scenes()["scenes"][n - 1]["placement"] == {"body": {"dx": 0, "dy": -40, "s": 1}}
        assert c.get(job.url(n, "stage")).json()["props"]["placement"] == {"body": {"dx": 0, "dy": -40, "s": 1}}
        assert manager.wait_idle()


def test_real_placement_only_reserves_nothing_and_sends_nothing(real):  # noqa: F811
    n = real.first(not_template="image_focus")
    settle(real, n)
    used, counter, audio = usage_of(real.settings).used(), usage_file_bytes(real.settings), real.audio()
    assert real.edit(n, {"placement": MOVE}).status_code == 202
    assert real.wait_edit()["edit"] == {"state": "done", "scene": n, "error": None}
    assert real.http.texts == []  # TTS 요청 0회
    assert usage_of(real.settings).used() == used == 0 and usage_file_bytes(real.settings) == counter
    assert real.render.scenes == [n] and real.audio() == audio
    entry = real.history()[-1]
    assert entry["kind"] == "placement" and "tts_mode" not in entry


# ---------------------------------------------------------------- v4 장면: 화면 배치


def test_v4_scenes_are_placeable_and_placement_reaches_props(tmp_path):
    """기본값(배치 버전 4) 작업: 설명형·표지 장면도 옮길 상자가 있고(media/placement.py placeable), 옮긴 값이 렌더 props 에 들어간다."""
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        job = deck_job(tmp_path, c, manager, settings, render)
        cur = scenes_json(job)
        body = job.scenes()
        assert all("placeable_reason" not in s for s in body["scenes"])
        v4 = [(s, sc) for s, sc in zip(body["scenes"], cur, strict=True) if is_v4(sc)]
        assert v4, "v4 설명형·표지 장면이 있어야 한다"
        for s, sc in v4:
            assert s["placeable"] == list(placeable(sc)) and s["placeable"]
        s, _ = next((s, sc) for s, sc in v4 if s["placeable"] == ["title", "body"])
        stage = c.get(f"/api/jobs/{job.job_id}/scenes/{s['n']}/stage")
        assert stage.status_code == 200 and stage.json()["placeable"] == ["title", "body"] and "placeable_reason" not in stage.json()
        assert job.edit(s["n"], {"placement": MOVE}).status_code == 202
        assert job.wait_edit()["edit"]["state"] == "done"
        props = json.loads(props_of(job, s["n"]))
        assert props["layoutVersion"] == 4 and props["placement"] == MOVE
        assert manager.wait_idle()
