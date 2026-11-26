"""비용 한도 끄기(0 또는 off = 제한 없음): 설정, 하루·계정 카운터, 예상, 대본 수정 한도, 10분 분량 문서 흐름.
진짜 Claude·ElevenLabs 호출 없음: 네트워크 함수는 부르면 실패하게 막고, 영상은 가짜 렌더러와 가짜 provider(가짜 http 포함)로 만든다.
한도를 안 끈 기본값의 결과는 기존 테스트가 고정하고, 여기서는 기본값이 그대로인지와 끈 상태를 본다."""

import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from test_api import GOOD, FakeRender, wait_state
from test_api_doc import MD, post_doc
from test_api_real import HDR, VOICE, build, estimate, no_network, read, wait_done  # noqa: F401  (no_network: 자동 적용 fixture)
from test_api_real_auto import usage_file

from api import doc_flow, real_run, scene_edit
from api.pronunciation import _batches
from api.settings import ApiSettings
from api.uploads import ApiError
from pipeline.deck_to_video import DeckParamError, DeckSettings, build_estimate, format_estimate, run_deck_to_video
from pipeline.outline_to_scenes import load_context, make_scenes
from pipeline.outline_to_video import build_video_estimate, run_outline_to_video
from pipeline.script_gen import ScriptOut, template_script, validate_slides
from providers.llm.claude import ClaudeLLM
from tests.test_deck_to_video import FakeTTS

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")

AUTO = {"web_real_auto": True}
OFF = {"real_daily_chars": 0, "real_daily_jobs": 0, "real_max_scenes": 0, "real_max_chars": 0,
       "real_edit_max_chars": 0, "real_edit_max_count": 0, "user_daily_chars": 0, "user_daily_jobs": 0}  # fmt: skip


def long_md(tmp: Path, items: int = 60) -> Path:
    """10분 분량(핵심 내용 22개 + 도입·정리 = 씬 24개, 글자 4,300자 안팎)이 나오는 긴 문서 (제목 없이 항목만)."""
    lines = ["# 사내 정보 보안 교육 자료", ""]
    for n in range(1, items + 1):
        lines += [f"- 항목 {n}: 담당자는 매 분기마다 점검표를 작성하고 보안팀에 제출하며 위반 사례 {n}건은 즉시 보고한다.", ""]
    f = tmp / "long.md"
    f.write_text("\n".join(lines), encoding="utf-8")
    return f


# ---------------------------------------------------------------- 설정: 기본값 그대로, 0 또는 off 는 제한 없음


def test_defaults_are_unchanged():
    s = ApiSettings(_env_file=None)
    assert (s.real_daily_chars, s.real_daily_jobs, s.user_daily_chars, s.user_daily_jobs) == (6000, 15, 2000, 3)
    assert (s.real_max_scenes, s.real_max_chars, s.real_edit_max_chars, s.real_edit_max_count) == (12, 2500, 600, 5)
    assert s.speak_max_chars_per_job == 0  # 미리 듣기는 원래 0 = 제한 없음


@pytest.mark.parametrize("value", ["0", "off", "OFF", "none", "unlimited"])
def test_env_zero_or_off_means_unlimited(monkeypatch, value):
    names = ["REAL_DAILY_CHARS", "REAL_DAILY_JOBS", "USER_DAILY_CHARS", "USER_DAILY_JOBS", "REAL_MAX_SCENES", "REAL_MAX_CHARS",
             "REAL_EDIT_MAX_CHARS", "REAL_EDIT_MAX_COUNT", "SPEAK_MAX_CHARS_PER_JOB"]
    for n in names:
        monkeypatch.setenv(n, value)
    s = ApiSettings(_env_file=None)
    assert all(getattr(s, n.lower()) == 0 for n in names)


def test_negative_limit_is_refused():
    with pytest.raises(ValueError):
        ApiSettings(_env_file=None, real_daily_chars=-1)


# ---------------------------------------------------------------- 하루·계정 카운터와 예약·환불


def test_usage_reserve_has_no_daily_cap_when_off(tmp_path):
    u = real_run.Usage(tmp_path)
    day = u.day()
    u.reserve("a", 10_000_000, 0, day)  # limit 0 = 제한 없음
    u.reserve("b", 10_000_000, 0, day, max_starts=None)
    assert u.used(day) == 20_000_000 and u.starts(day) == 0  # 시작 횟수는 세지 않는다
    u.release("a", day)  # 환불 계산은 그대로
    assert u.used(day) == 10_000_000
    assert u.show(0)["remaining"] is None


def test_usage_default_cap_still_refuses(tmp_path):
    u = real_run.Usage(tmp_path)
    with pytest.raises(ApiError) as e:
        u.reserve("a", 6001, 6000, u.day())
    assert e.value.extra["exceeded"] == ["daily_chars_exceeded"]


def test_user_limits_off_leave_owner_tracking_out(tmp_path):
    u = real_run.Usage(tmp_path)
    u.user_chars, u.user_jobs = None, None  # create_app 이 0 을 None 으로 바꿔 넣는다
    u.reserve("a", 99_999, 0, u.day(), owner="who@example.com")
    assert u.user_used("who@example.com") == 0 and "owners" not in read(tmp_path / f"usage-{u.day()}.json")


# ---------------------------------------------------------------- 예상: 상한 0 은 초과가 없고 문구는 "제한 없음"


def scenes_of(n: int, chars: int = 200) -> list[dict]:
    return [{"section": "s", "target_chars": chars} for _ in range(n)]


def estimate_of(n: int, max_scenes: int, max_chars: int) -> dict:
    return build_estimate(scenes_of(n), llm_mode="real", tts_mode="real", model="claude-haiku-5-5", voice="V", settings=DeckSettings(_env_file=None),
                          max_scenes=max_scenes, max_chars=max_chars, max_lectures=None)  # fmt: skip


def test_build_estimate_limits_off_and_default():
    assert estimate_of(30, 12, 2500)["exceeded"] == ["max_scenes_exceeded", "max_chars_exceeded"]  # 기본 상한은 그대로
    est = estimate_of(30, 0, 0)
    assert est["exceeded"] == [] and est["limits"]["max_scenes"] == 0
    text = "\n".join(format_estimate(est, for_confirm=False))
    limit_line = next(line for line in text.splitlines() if "상한:" in line)
    assert limit_line == "  상한: 씬 제한 없음, 글자 제한 없음"  # "0개", "0자" 가 아니다
    assert "씬 12개, 글자 2,500자(real TTS)" in "\n".join(format_estimate(estimate_of(3, 12, 2500), for_confirm=False))


def test_negative_pipeline_limit_is_refused(tmp_path):
    with pytest.raises(DeckParamError) as e:
        run_deck_to_video(GOOD, tmp_path / "o", max_scenes=-1, dry_run=True, say=lambda m: None, settings=DeckSettings(_env_file=None))
    assert e.value.code == "bad_limit"


def test_quote_without_daily_cap_has_no_remaining(tmp_path):
    s = ApiSettings(_env_file=None, web_allow_real=True, web_admin_token=SecretStr("t"), **{**OFF, "real_storage_dir": tmp_path})
    est = estimate_of(30, 0, 0)
    est["scenes_prompt"] = None
    q = real_run.make_quote(s, DeckSettings(_env_file=None), "V", flow="doc", job_id="j", digest="d", est=est,
                            usage=real_run.Usage(tmp_path), busy=False, notice="n")  # fmt: skip
    assert q.view["estimate"]["daily"]["remaining_after"] is None and q.view["estimate"]["limits"] == {"max_scenes": 0, "max_chars": 0}


# ---------------------------------------------------------------- 대본 수정·낡은 씬 재생성 한도


def test_edit_limits_off(monkeypatch):
    monkeypatch.setattr(scene_edit, "real_edit_count", lambda rd: 99)
    plan = {"new_chars": 10_000, "speech_chars": 10_000, "scenes": [{"speech_chars": 400, "cached": False}]}
    on = scene_edit.plan_preview(None, plan, ApiSettings(_env_file=None), None)
    assert on["exceeded"] == ["edit_count_exceeded", "edit_chars_exceeded"]
    off = scene_edit.plan_preview(None, plan, ApiSettings(_env_file=None, **OFF), real_run.Usage(Path("/nonexistent-usage-root")))
    assert off["exceeded"] == []


def test_stale_batches_are_one_batch_without_a_char_cap():
    chars = {1: 400, 2: 400, 3: 400}
    assert [b["scenes"] for b in _batches([1, 2, 3], chars, 600, True)] == [[1], [2], [3]]
    assert [b["scenes"] for b in _batches([1, 2, 3], chars, float("inf"), True)] == [[1, 2, 3]]


# ---------------------------------------------------------------- 10분 분량 문서: mock 흐름과 웹 자동 진짜 실행


def test_ten_minute_doc_default_limits_still_refuse(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        jid = post_doc(c, files=(long_md(tmp_path),), minutes="10").json()["job_id"]
        assert wait_state(c, jid, {"review", "failed"})["state"] == "review"
        r = c.post(f"/api/jobs/{jid}/approve")
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded"
        assert set(r.json()["exceeded"]) == {"max_scenes_exceeded", "max_chars_exceeded"}


def test_ten_minute_doc_passes_mock_flow_and_recommends_ten(tmp_path):
    e = build(tmp_path)
    md = long_md(tmp_path)
    with TestClient(e.app) as c:
        rec = c.post("/api/doc-recommend", files=[("files", ("long.md", md.read_bytes(), "application/octet-stream"))]).json()
        assert rec["minutes"] == 9 and rec["over"] is False and rec["points"] == 21  # 상한이 꺼져 있으면 상한 없이 추천한다 (글자 수로 어림: 약 3.7천 자 → 핵심 내용 21개 → (21+2)x25.1초 = 577초가 9분 한도 594초 안. 통일 계산이라 예전 10분(목차 칸 22개 기준)과 다르다)
        jid = post_doc(c, files=(md,), minutes="10").json()["job_id"]
        assert wait_state(c, jid, {"review", "failed"})["state"] == "review"
        assert c.post(f"/api/jobs/{jid}/approve").status_code == 202
        assert wait_done(c, jid)["state"] == "done"
        assert e.manager.wait_idle()
    scenes = read(e.root / jid / "video" / "2_script" / "scenes.json")["scenes"]
    assert len(scenes) == 24 and 4000 <= sum(len(sc["script"]) for sc in scenes) <= 5000  # 10분 분량이 mock 흐름을 통과한다


def test_ten_minute_doc_passes_web_auto_real_with_limits_off(tmp_path):
    e = build(tmp_path, **AUTO, **OFF)
    with TestClient(e.app) as c:
        assert c.get("/api/config").json()["real_auto"] == {"max_chars": 0, "max_scenes": 0}
        usage_file(e).parent.mkdir(parents=True, exist_ok=True)
        usage_file(e).write_text(json.dumps({"date": e.usage.day(), "reserved_chars": 10**7, "jobs": {"old": 10**7}}), encoding="utf-8")
        jid = post_doc(c, files=(long_md(tmp_path),), minutes="10").json()["job_id"]
        assert wait_state(c, jid, {"review", "failed"})["state"] == "review"
        est = estimate(c, jid)  # 관리자 예상도 초과 없이 나온다
        assert est.status_code == 200, est.text
        view = est.json()["estimate"]
        assert view["scenes"] > 12 and view["tts"]["chars"] > 2500 and view["daily"]["remaining_after"] is None
        assert view["limits"] == {"max_scenes": 0, "max_chars": 0}
        assert c.post(f"/api/jobs/{jid}/approve").status_code == 202
        done = wait_done(c, jid)
        assert done["state"] == "done" and done["mode"] == "real"
        assert e.manager.wait_idle()
    [kw] = e.video.real_runs
    assert kw["max_scenes"] == 0 and kw["max_chars"] == 0
    data = read(usage_file(e))
    assert "starts" not in data and data["jobs"][jid] > 0  # 시작 횟수는 세지 않고, 글자는 예약·기록한다


def test_upload_gate_ignores_a_full_day_when_off(tmp_path):
    e = build(tmp_path, **AUTO, **OFF)
    with TestClient(e.app) as c:
        usage_file(e).parent.mkdir(parents=True, exist_ok=True)
        usage_file(e).write_text(json.dumps({"date": e.usage.day(), "reserved_chars": 10**8, "jobs": {"old": 10**8}, "starts": 10**6}), encoding="utf-8")
        e.app.state.usage.reserve("x", 1, 0, e.usage.day())  # 카운터 파일이 가득 차도 거절하지 않는다
        r = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")})
        assert r.status_code == 202, r.text
        assert wait_done(c, r.json()["job_id"])["state"] == "done"


# ---------------------------------------------------------------- 파이프라인: 가짜 http 공급자로 진짜 경로를 끝까지 (한도 0)


class HttpFake:
    """Anthropic 메시지 API 모양의 응답을 돌려주는 가짜 http. 장면 구성 호출은 첫 장면(도입)만 주고 나머지는 규칙으로 채우게 하며,
    대본 호출은 장면 입력 순서대로 mock 대본을 준다. 네트워크는 쓰지 않는다."""

    def __init__(self, scenes_path: Path) -> None:
        self.scenes_path, self.posts, self.scripts, self.script_posts = scenes_path, 0, None, 0

    def __call__(self, url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
        self.posts += 1
        assert url.startswith("https://api.anthropic.com/")
        if not self.scenes_path.is_file():  # 아직 장면이 없다 = 장면 구성 호출
            text = json.dumps({"scenes": [{"role": "intro", "points": [], "template": "explain_lines", "title": "시작", "bullets": ["오늘 배울 내용", "보안 수칙"]},
                                          {"role": "outro", "points": [], "template": "explain_lines", "title": "정리", "bullets": ["수칙을 지켜요", "신고는 바로"]}]},
                              ensure_ascii=False)  # fmt: skip
        else:
            if self.scripts is None:
                sc = json.loads(self.scenes_path.read_text(encoding="utf-8"))["scenes"]
                self.scripts = [template_script(s) for s in validate_slides({"scenes": sc})]
            text = json.dumps(ScriptOut(script=self.scripts[self.script_posts]).model_dump(), ensure_ascii=False)
            self.script_posts += 1
        return 200, json.dumps({"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 100, "output_tokens": 50}, "stop_reason": "end_turn"}).encode()


def test_ten_minute_doc_through_fake_http_provider_with_limits_off(tmp_path, monkeypatch):
    md = long_md(tmp_path)
    from pipeline.outline_md import apply_md

    # 목차: 웹 문서 흐름이 만든 것을 그대로 쓴다 (API 로 만들고 폴더를 가져온다)
    e = build(tmp_path)
    with TestClient(e.app) as c:
        jid = post_doc(c, files=(md,), minutes="10").json()["job_id"]
        assert wait_state(c, jid, {"review", "failed"})["state"] == "review"
        assert e.manager.wait_idle()
    job = e.root / jid
    sources = job / doc_flow.SOURCES_DIR / "sources.json"
    apply_md(job / doc_flow.OUTLINE_DIR / "outline.md", sources_path=sources, approve=True, by="test")
    outline = job / doc_flow.OUTLINE_DIR / "outline.json"
    out = tmp_path / "video"
    http = HttpFake(out / "1_scenes" / "scenes_input.json")
    settings = DeckSettings(_env_file=None, anthropic_api_key=SecretStr("sk-ant-FAKE"), elevenlabs_api_key=SecretStr("el-FAKE"))
    llm = ClaudeLLM("sk-ant-FAKE", http_post=http, cache_dir=tmp_path / "llm_cache", cost_log_path=tmp_path / "cost.jsonl", max_input_chars=20000, max_tokens=2000)
    scenes_llm = ClaudeLLM("sk-ant-FAKE", http_post=http, cache_dir=tmp_path / "llm_cache2", cost_log_path=tmp_path / "cost.jsonl", max_input_chars=200000, max_tokens=8000)
    render, tts = FakeRender(), FakeTTS()
    progress: list[tuple[str, str]] = []
    res = run_outline_to_video(outline, out, sources_path=sources, llm_mode="real", tts_mode="real", voice=VOICE, max_scenes=0, max_chars=0,
                               allow_length_warning=True, yes=True, pptx=True, llm=llm, scenes_llm=scenes_llm, tts=tts, render=render, probe=render.probe,
                               concat=render.concat, settings=settings, say=lambda m: None, on_progress=lambda st, state, info: progress.append((st, state)))  # fmt: skip
    n = res["stages"]["scenes"]["scene_count"]
    assert n > 12 and render.calls == n and (out / "deck.pptx").is_file()
    assert http.posts == 1 + n and http.script_posts == n  # 장면 구성 1회 + 대본 씬마다 1회 (한도 0 이라 씬 수 상한에 걸리지 않는다)
    chars = sum(len(s["script"]) for s in json.loads((out / "2_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"])
    assert chars > 2500  # 글자 상한 없이 통과
    assert ("lecture", "running") in progress and progress[-1] == ("lecture", "done")  # 단계 진행 알림이 끝까지 간다
    with zipfile.ZipFile(out / "deck.pptx") as z:
        assert z.testzip() is None


def test_fit_calls_are_counted_in_the_planned_max_calls(tmp_path):
    # 분량(minutes)이 있는 목차의 진짜 예상에는 길이 맞춤의 다시 쓰기(장면당 최대 1회)가 최대 호출에 들어간다 (mock 은 0)
    from tests.test_outline_to_scenes import make_outline, write_outline, write_sources, SAMPLES

    src = write_sources([SAMPLES / "security_rules.md"], tmp_path / "s")
    outline = write_outline(tmp_path, make_outline(src))
    ctx = load_context(outline, src)
    scenes, _ = make_scenes(ctx, None)
    base = dict(llm_mode="real", tts_mode="real", model="claude-haiku-5-5", voice="V", settings=DeckSettings(_env_file=None), max_scenes=12, max_chars=2500)
    est = build_video_estimate(ctx, scenes, **base)
    n = len(scenes)
    assert est["llm"]["fit_calls"] == n and est["llm"]["max_calls"] == 2 * n + 3 + n and est["llm"]["min_calls"] == n + 1
    mock = build_video_estimate(ctx, scenes, **{**base, "llm_mode": "mock", "tts_mode": "mock"})
    assert "fit_calls" not in mock["llm"] and mock["llm"]["max_calls"] == 0


def test_recommend_stays_inside_what_passes(tmp_path):
    """자동 진짜 실행 서버: 상한이 켜져 있으면 통과하는 분량(씬 12개 이하 = 5분)까지만, 꺼져 있으면 10분까지 추천한다. 꺼진 서버(mock)는 그대로 10분."""
    md = long_md(tmp_path)
    files = [("files", ("long.md", md.read_bytes(), "application/octet-stream"))]
    for kw, minutes, over in (({}, 9, False), (AUTO, 5, True), ({**AUTO, **OFF}, 9, False)):  # 9분이면 다 담기고, 5분 상한이면 일부만
        e = build(tmp_path / f"r{len(kw)}", **kw)
        with TestClient(e.app) as c:
            rec = c.post("/api/doc-recommend", files=files).json()
        assert rec["minutes"] == minutes and rec["over"] is over, (kw, rec)
