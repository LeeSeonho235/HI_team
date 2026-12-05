"""웹 API 화면 글 고치기 (POST .../edit 의 선택 필드 title·bullets·columns·texts·hub·badge·labels, api/scene_text.py).

검사는 도우미 [적용]과 같다 (media/screen_text.py). 대본이 그대로면 대본 검사·음성 예약 없이 그 장면만 다시 렌더한다.
TestClient + 가짜 렌더러만. 진짜 음성 영상은 가짜 http 를 꽂은 ElevenLabsTTS 와 소켓 차단으로만 시험한다 (test_api_subtitle_size 와 같은 준비).
"""

import json

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from test_api import GOOD, wait_state
from test_api_doc import MD
from test_api_scene_edit import build as build_mock
from test_api_scene_edit_doc import build_doc, make_review_job
from test_api_scene_edit_real import usage_of
from test_api_subtitle_size import Job, deck_job, no_real_calls, real, settle, usage_file_bytes  # noqa: F401  (fixture)

from api.uploads import ERROR_MESSAGES
from pipeline import edit_scene as es

pytestmark = pytest.mark.skipif(not GOOD.exists() or not MD.exists(), reason="samples/ missing")


@pytest.fixture
def burn(tmp_path):
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        yield deck_job(tmp_path, c, manager, settings, render)
        assert manager.wait_idle()


@pytest.fixture
def doc(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = make_review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve", json={"subtitles": "burn"}).status_code == 202
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        yield Job(c, manager, settings, job_id, render, out_sub="video")
        assert manager.wait_idle()


def scene_files(job: Job, script_dir: str = "3_script", input_dir: str = "2_scenes") -> tuple[list[dict], list[dict]]:
    rd = es.ResultDir(job.out, es.LAYOUT_DOC if job.out != job.dir else es.LAYOUT_DECK)
    return json.loads(rd.scenes.read_text(encoding="utf-8"))["scenes"], json.loads(rd.scenes_input.read_text(encoding="utf-8"))["scenes"]


def first(job: Job, template: str) -> int:
    return next(i for i, s in enumerate(scene_files(job)[0], 1) if s["template"] == template)


def classic(job: Job) -> int:
    """글자 수 한도가 있는 기본 템플릿 장면 (good_deck 은 사진 장면 image_focus 의 설명 글, 칸마다 15자)."""
    return next(i for i, s in enumerate(scene_files(job)[0], 1) if s["template"] == "image_focus" and len(s.get("bullets") or []) >= 2)


# ---------------------------------------------------------------- 기본 템플릿 (PPT로 만들기)


def test_title_only_rerenders_that_scene_without_new_audio(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    audio = burn.audio()
    r = burn.edit(n, {"title": "새로 고친 제목"})
    assert r.status_code == 202, r.text
    assert burn.wait_edit()["edit"] == {"state": "done", "scene": n, "error": None}
    assert burn.render.scenes == [n] and burn.audio() == audio  # 그 장면만, 음성은 그대로 (캐시)
    view = burn.scenes()["scenes"][n - 1]
    assert view["title"] == "새로 고친 제목" and view["script"] == script  # 대본은 그대로
    scenes, inputs = scene_files(burn)
    assert scenes[n - 1]["title"] == inputs[n - 1]["title"] == "새로 고친 제목"  # 입력 장면도 같이
    props = json.loads((burn.out / "4_lecture" / "scenes" / f"{n:02d}" / "props.json").read_text(encoding="utf-8"))
    assert props["title"] == "새로 고친 제목"
    entry = burn.history()[-1]
    assert entry["kind"] == "screen_text" and entry["screen_text"] == {"fields": 1} and "새로 고친 제목" not in json.dumps(entry, ensure_ascii=False)
    hist = burn.scenes()["edits"]["history"][-1]
    assert hist["kind"] == "screen_text" and hist["fields"] == 1
    assert not (burn.out / "edits" / es.INPUT_PENDING).exists()


def test_bullets_keep_their_count_and_limits(burn):
    n = classic(burn)
    bullets = scene_files(burn)[0][n - 1]["bullets"]
    before = burn.files()
    for body, status, code in (
        ({"bullets": bullets[:-1]}, 422, "assist_edit_invalid"),  # 개수를 바꿀 수 없다 (도우미로)
        ({"bullets": [*bullets[:-1], "열다섯 글자를 훌쩍 넘는 아주 긴 설명 글"]}, 422, "assist_edit_invalid"),  # 15자 한도
        ({"bullets": [*bullets[:-1], " "]}, 422, "assist_edit_invalid"),
        ({"title": "링크 https://example.com"}, 422, "assist_edit_invalid"),
        ({"hub": "가운데"}, 422, "assist_edit_invalid"),  # 이 장면에 없는 칸
        ({"title": 3}, 400, "bad_request"),
        ({"bullets": "글"}, 400, "bad_request"),
        ({"texts": ["가"]}, 400, "bad_request"),
    ):
        r = burn.edit(n, body)
        assert r.status_code == status and r.json() == {"error": code, "message": ERROR_MESSAGES[code]}, (body, r.text)
    assert burn.files() == before and burn.render.scenes == []
    r = burn.edit(n, {"bullets": [*bullets[:-1], "짧게 고침"]})
    assert r.status_code == 202 and burn.wait_edit()["edit"]["state"] == "done"
    assert scene_files(burn)[0][n - 1]["bullets"][-1] == "짧게 고침"


def test_same_text_is_not_rebuilt(burn):
    n = burn.first(not_template="image_focus")
    s = burn.scenes()["scenes"][n - 1]
    r = burn.edit(n, {"title": f" {s['title']} "})
    assert r.status_code == 200 and r.json()["changed"] is False and burn.render.scenes == []



@pytest.fixture
def layout_v3(monkeypatch):
    """화면 배치를 함께 보내는 테스트는 배치 버전 3 작업으로 (템플릿마다 상자가 다른 렌더러로 시험한다, media/placement.py)."""
    import pipeline.deck_to_video as d2v
    import pipeline.outline_to_scenes as o2s
    import pipeline.slides_to_scenes as s2s

    monkeypatch.setattr(o2s, "LAYOUT_VERSION_DOC", 3)
    monkeypatch.setattr(s2s, "LAYOUT_VERSION_PPT", 3)
    monkeypatch.setattr(d2v, "LAYOUT_VERSION_PPT", 3)

def test_text_with_placement_and_script_together(layout_v3, burn):
    n = burn.first(not_template="image_focus")
    r = burn.edit(n, {"title": "함께 고친 제목", "placement": {"title": {"dx": 0, "dy": 20, "s": 1}}})
    assert r.status_code == 202 and burn.wait_edit()["edit"]["state"] == "done"
    s = burn.scenes()["scenes"][n - 1]
    assert s["title"] == "함께 고친 제목" and s["placement"] == {"title": {"dx": 0, "dy": 20, "s": 1}}
    assert burn.history()[-1]["kind"] == "screen_text" and burn.history()[-1]["placement"] == {"boxes": 1}


def test_failure_restores_both_files(burn):
    n = burn.first(not_template="image_focus")
    rd = es.ResultDir(burn.out)
    scenes0, inputs0 = rd.scenes.read_bytes(), rd.scenes_input.read_bytes()
    burn.render.fail = True
    assert burn.edit(n, {"title": "실패할 제목"}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "failed"
    assert rd.scenes.read_bytes() == scenes0 and rd.scenes_input.read_bytes() == inputs0
    assert not (rd.edits / es.INPUT_PENDING).exists()
    burn.render.fail = False


def test_interrupted_input_is_recovered_before_the_next_edit(layout_v3, burn):
    """화면 글을 고치다 서버가 끊겨 입력 장면이 새 것인 채 남았으면, 다음 수정 전에 원본으로 되돌린다."""
    n = burn.first(not_template="image_focus")
    rd = es.ResultDir(burn.out)
    inputs0 = rd.scenes_input.read_bytes()
    rd.edits.mkdir(exist_ok=True)
    (rd.edits / es.INPUT_PENDING).write_bytes(inputs0)
    rd.scenes_input.write_bytes(inputs0.replace(b'"title": "', b'"title": "X', 1))
    assert burn.edit(n, {"placement": {"title": {"dx": 10, "dy": 0, "s": 1}}}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    assert rd.scenes_input.read_bytes() == inputs0 and not (rd.edits / es.INPUT_PENDING).exists()


def test_stage_has_text_rules(burn):
    n = classic(burn)
    body = burn.c.get(burn.url(n, "stage")).json()
    rules = body["text_rules"]
    assert rules["title_chars"] == 40 and rules["explainer"] is False and len(rules["item_chars"]) == len(body["props"]["bullets"])
    assert rules["item_chars"] == [15] * len(body["props"]["bullets"])
    lines = burn.c.get(burn.url(burn.first(template="explain_lines"), "stage")).json()["text_rules"]
    assert lines == {"title_chars": 40, "explainer": True, "item_chars": []}


# ---------------------------------------------------------------- 설명형 (문서로 만들기): 줄 수 한도, 강조 낱말, hub·badge, PPT


def test_doc_hub_badge_and_pptx(doc):
    fan, call = first(doc, "explain_fanout"), first(doc, "explain_callout")
    assert doc.edit(fan, {"hub": "새 중심 개념"}).status_code == 202
    assert doc.wait_edit()["edit"]["state"] == "done"
    assert doc.edit(call, {"badge": "꼭 확인"}).status_code == 202
    assert doc.wait_edit()["edit"]["state"] == "done"
    scenes, inputs = scene_files(doc)
    assert scenes[fan - 1]["hub"] == inputs[fan - 1]["hub"] == "새 중심 개념"
    assert scenes[call - 1]["badge"] == "꼭 확인"
    deck = Presentation(str(next(doc.out.rglob("deck.pptx"))))  # 흐름 B: 고친 화면 글로 PPT 받기 파일을 다시 내보낸다
    texts = [sh.text_frame.text for slide in deck.slides for sh in slide.shapes if sh.has_text_frame]
    assert any("새 중심 개념" in t for t in texts) and any("꼭 확인" in t for t in texts)
    too_long = doc.edit(fan, {"hub": "가나다라마바사아자차카타파하가나다라마바사아자차카타"})  # 2줄을 넘는 중심 개념
    assert too_long.status_code == 422 and too_long.json()["error"] == "assist_edit_invalid"


def test_doc_marks_follow_the_edited_text(doc):
    scenes, _ = scene_files(doc)
    n = next(i for i, s in enumerate(scenes, 1) if s["template"] == "explain_lines" and (s.get("marks") or [None])[0])
    mark = scenes[n - 1]["marks"][0]
    keep = f"{mark} 은 그대로 남겨요"
    assert doc.edit(n, {"bullets": [keep]}).status_code == 202
    assert doc.wait_edit()["edit"]["state"] == "done"
    assert scene_files(doc)[0][n - 1]["marks"] == [mark]  # 고친 글에 남아 있으면 강조 유지
    assert doc.edit(n, {"bullets": ["강조 낱말을 뺀 글이에요"]}).status_code == 202
    assert doc.wait_edit()["edit"]["state"] == "done"
    assert scene_files(doc)[0][n - 1]["marks"] == [None]  # 없으면 뺀다


def test_real_text_only_sends_nothing(real):  # noqa: F811
    n = real.first(not_template="image_focus")
    settle(real, n)
    used, counter, audio = usage_of(real.settings).used(), usage_file_bytes(real.settings), real.audio()
    assert real.edit(n, {"title": "진짜 음성 영상 제목"}).status_code == 202
    assert real.wait_edit()["edit"] == {"state": "done", "scene": n, "error": None}
    assert real.http.texts == []  # TTS 요청 0회
    assert usage_of(real.settings).used() == used == 0 and usage_file_bytes(real.settings) == counter
    assert real.render.scenes == [n] and real.audio() == audio
    assert real.history()[-1]["kind"] == "screen_text" and "tts_mode" not in real.history()[-1]
