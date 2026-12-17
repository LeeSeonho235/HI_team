"""승인된 목차 -> 강의 영상: python -m pipeline.outline_to_video --outline <outline.json> [--sources <sources.json>] --out <폴더> [--llm mock|real] [--tts mock|real] [--voice ID] [--pptx]

단계: scenes -> script -> lecture (출력 폴더 1_scenes, 2_script, 3_lecture). 각 단계는 기존 함수를 그대로 부른다
(pipeline.outline_to_scenes, pipeline.script_gen, pipeline.lecture). 안전장치는 pipeline.deck_to_video 와 같다:
기본은 전부 mock(무료), real 은 호출 전에 예상 호출을 보여 주고 확인을 받는다(--yes), 상한(--max-scenes, --max-chars),
--allow-length-warning, --dry-run(외부 호출 0회, 파일 안 씀).
status.json(진행)과 video_result.json(결과)에는 대본·자료 본문·키·절대경로를 쓰지 않는다.
--pptx: 대본 단계가 끝나면 <폴더>/deck.pptx 도 만든다 (pipeline.scenes_to_pptx, 외부 호출 없음). 없으면 출력은 그대로다.
--subtitles off|file|burn (기본 off): deck_to_video 와 같다. file 은 강의마다 3_lecture/lecture_N.srt·vtt, burn 은 화면 자막까지. off 면 결과와 재사용 키가 그대로다.
"""

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from core.config import get_settings, resolve_voice
from media.speech import GLOSSARY_FILE, PronunciationError, glossary_json, job_display, job_lexicon, load_glossary
from media.subtitles import SUBTITLE_MODES

from pipeline.deck_to_video import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_SCENES,
    SAFE_MESSAGE_TYPES,
    ConfirmUnavailable,
    DeckAborted,
    DeckError,
    DeckParamError,
    DeckSettings,
    _call_info,
    _CountingLLM,
    _CountingTTS,
    _error_id,
    _key,
    _now,
    _read_json,
    _scrub,
    _write_json_atomic,
    build_estimate,
    cli_confirm,
    lecture_progress,
    limit_text,
    summarize_lecture,
    summarize_script,
)
from pipeline.display_terms import apply_display_terms
from pipeline.error_archive import reset_stage_dir
from pipeline.lecture import ffmpeg_concat, probe_media, run_lecture
from pipeline.length_fit import fit_to_minutes
from pipeline.outline_md import OutlineNotApproved
from pipeline.outline_to_scenes import (
    MARKER_KINDS,
    MAX_FORMAT_ATTEMPTS,
    ScenesGenError,
    ScenesResponseError,
    ScenesInputError,
    estimate as scenes_estimate,
    load_context,
    make_scenes,
    make_scenes_llm,
    scene_rows_text,
    simplify_scene,
    write_format_failure,
    write_outputs,
    add_guide,
)
from pipeline.scene import Renderer, remotion_render
from pipeline.quality_report import safe_quality_report
from pipeline.scenes_to_pptx import ScenesPptxError, build_pptx
from pipeline.script_gen import ScriptGenError, run_script_gen, script_warning_count
from providers.base import LLMProvider, TTSProvider
from providers.factory import get_llm, get_tts
from providers.llm.claude import LLMError
from providers.tts.voice_config import fingerprint as tts_fingerprint

STAGES = ("scenes", "script", "lecture")
STAGE_DIRS = {"scenes": "1_scenes", "script": "2_script", "lecture": "3_lecture"}
STATUS_VERSION = 1
RESULT_VERSION = 1
PPTX_NAME = "deck.pptx"
COPYRIGHT_NOTICE = "목차와 참고 자료 내용이 외부 API(Anthropic, ElevenLabs)로 전송됩니다. 저작권 자료가 아닌지 확인하세요"
ERROR_IDS = {ScenesResponseError: "scenes_response_invalid", ScenesGenError: "scenes_failed", ScenesInputError: "scenes_input_invalid", OutlineNotApproved: "outline_not_approved",
             ScenesPptxError: "pptx_failed"}  # fmt: skip

ProgressFn = Callable[[str, str, dict], None]
ConfirmFn = Callable[[dict], bool]


class _Status:
    """deck_to_video 의 status.json 과 같은 모양 (단계만 scenes, script, lecture)."""

    def __init__(self, path: Path, data: dict) -> None:
        self.path, self.data = path, data

    @classmethod
    def new(cls, path: Path, input_key: str, input_name: str) -> "_Status":
        blank = {"state": "pending", "started_at": None, "finished_at": None, "scene_count": None,
                 "warning_count": None, "error": None, "inputs_key": None, "reused": False}  # fmt: skip
        data = {"version": STATUS_VERSION, "input_key": input_key, "input_name": input_name, "stage": STAGES[0],
                "state": "pending", "updated_at": _now(), "stages": {s: dict(blank) for s in STAGES}}  # fmt: skip
        st = cls(path, data)
        st.save()
        return st

    def stage(self, name: str) -> dict:
        return self.data["stages"][name]

    def save(self) -> None:
        states = [self.stage(s)["state"] for s in STAGES]
        overall = next((s for s in ("failed", "running") if s in states), None)
        self.data["state"] = overall or ("done" if all(x == "done" for x in states) else "pending")
        self.data["updated_at"] = _now()
        _write_json_atomic(self.path, self.data)

    def update(self, name: str, **fields: object) -> None:
        self.data["stage"] = name
        self.stage(name).update(fields)
        self.save()


def _err_id(e: BaseException) -> str:
    for typ, code in ERROR_IDS.items():
        if isinstance(e, typ):
            return code
    return _error_id(e)


def build_video_estimate(ctx, scenes: list[dict], *, llm_mode: str, tts_mode: str, model: str, voice: str | None,  # noqa: ANN001
                         settings: DeckSettings, max_scenes: int, max_chars: int) -> dict:  # fmt: skip
    """deck_to_video 의 예상에 장면 구성 호출(1회, 최대 3회)을 더한다. 씬 수와 글자 수는 mock 장면 기준 (real 은 묶으면 줄어든다)."""
    est = build_estimate(scenes, llm_mode=llm_mode, tts_mode=tts_mode, model=model, voice=voice, settings=settings,
                         max_scenes=max_scenes, max_chars=max_chars, max_lectures=None)  # fmt: skip
    sc_est = scenes_estimate(ctx, model, settings.llm_scenes_max_tokens, settings.llm_scenes_max_input_chars)
    real_llm = llm_mode == "real"
    est["llm"]["scene_calls"] = 1 if real_llm else 0
    est["llm"]["min_calls"] += 1 if real_llm else 0
    est["llm"]["max_calls"] += MAX_FORMAT_ATTEMPTS if real_llm else 0
    if real_llm and ctx.outline.get("minutes"):  # 고른 분량을 넘으면 길이 맞춤(length_fit)이 긴 장면을 한 번씩 다시 부른다: 장면당 최대 1회 (호출 횟수 계획에 포함)
        est["llm"]["fit_calls"] = est["scenes"]
        est["llm"]["max_calls"] += est["scenes"]
    est["scenes_prompt"] = {k: sc_est[k] for k in ("input_chars", "max_input_chars", "exceeded", "input_tokens", "output_tokens", "max_tokens")}
    if real_llm and sc_est["exceeded"]:
        est["exceeded"].append("scenes_prompt_exceeded")
    return est


def format_video_estimate(est: dict, *, for_confirm: bool) -> list[str]:
    llm, tts, lim, sp = est["llm"], est["tts"], est["limits"], est["scenes_prompt"]
    lines = ["예상 호출 (실행 전 근사, 씬 수·글자 수는 mock 장면 기준)"]
    if llm["mode"] == "real":
        lines.append(f"  Claude: 장면 구성 1회(최대 {MAX_FORMAT_ATTEMPTS}회) + 대본 {est['scenes']}씬 {est['scenes']}회(최대 {2 * est['scenes']}회)"
                     f" = 호출 {llm['min_calls']}회 (재요청 포함 최대 {llm['max_calls']}회"
                     + (f", 분량 맞춤 다시 쓰기 최대 {llm['fit_calls']}회 포함" if llm.get("fit_calls") else "") + f"), 모델 {llm['model']}")  # fmt: skip
        lines.append(f"    장면 구성 프롬프트 {sp['input_chars']:,}자 / 상한 {sp['max_input_chars']:,}자, 출력 약 "
                     f"{sp['output_tokens'][0]:,}~{sp['output_tokens'][1]:,}토큰 (max_tokens {sp['max_tokens']:,})")  # fmt: skip
    else:
        lines.append("  Claude: mock (호출 0회)")
    if tts["mode"] == "real":
        ratio = f", 남은 한도의 약 {tts['ratio'] * 100:.0f}%" if tts["ratio"] is not None else ""
        lines.append(f"  ElevenLabs: 약 {tts['estimated_chars']:,}자(씬 목표 글자 수 합계의 근사, 실제 대본은 ±10%){ratio}, 보이스 {tts['voice']}")
    else:
        lines.append("  ElevenLabs: mock (호출 0회)")
    lines.append(f"  강의 약 {est['lectures_predicted']}개 예상 (글자 수 기준 근사)")
    lines.append(f"  상한: {limit_text(lim)}")
    if est["exceeded"] and not for_confirm:
        lines.append("  ⚠ 상한 초과: " + ", ".join(est["exceeded"]) + " (실제 실행이면 호출 전에 종료)")
    return lines


def run_outline_to_video(
    outline_path: Path,
    out_dir: Path,
    *,
    sources_path: Path | None = None,
    llm_mode: str = "mock",
    tts_mode: str = "mock",
    voice: str | None = None,
    max_scenes: int = DEFAULT_MAX_SCENES,
    max_chars: int | None = None,
    allow_length_warning: bool = False,
    yes: bool = False,
    dry_run: bool = False,
    pptx: bool = False,
    confirm: ConfirmFn | None = None,
    on_progress: ProgressFn | None = None,
    say: Callable[[str], None] = print,
    llm: LLMProvider | None = None,
    scenes_llm: LLMProvider | None = None,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Callable = ffmpeg_concat,
    settings: DeckSettings | None = None,
    subtitles: str = "off",  # off | file(강의 SRT·VTT) | burn(파일 + 화면). off 면 결과와 단계 재사용 키가 예전과 같다
    glossary: Path | None = None,  # 이 영상 용어집 JSON. 결과 폴더의 glossary.json 으로 복사 (deck_to_video 와 같음)
) -> dict:
    """승인된 목차 하나를 강의 영상으로. 성공하면 video_result.json 과 같은 dict (dry_run 이면 예상만 담은 dict).

    실패: DeckAborted(확인 안 함, 종료 코드 2), DeckError·OutlineNotApproved·기존 단계 예외(종료 코드 1).
    llm(대본)·scenes_llm(장면 구성)·tts 를 주면 만들지 않고 그대로 쓴다 (테스트의 가짜 provider).
    pptx=True 면 대본 단계 뒤 <out>/deck.pptx 를 만들고 결과에 "pptx" 를 더한다 (음성·렌더가 실패해도 PPTX 는 남는다).
    """
    started = time.monotonic()
    emit = on_progress or (lambda stage, state, info: None)
    outline_path, out_dir = Path(outline_path), Path(out_dir)
    settings = settings or DeckSettings()
    max_chars = DEFAULT_MAX_CHARS if max_chars is None else max_chars
    model = settings.llm_model

    # --- 1) 인자 확인: 아무것도 만들거나 부르기 전에
    if llm_mode not in ("mock", "real") or tts_mode not in ("mock", "real"):
        raise DeckParamError("bad_mode", "--llm, --tts 는 mock 또는 real 이어야 합니다")
    if tts_mode == "real" and (voice is None or voice.strip() in ("", "mock")):
        raise DeckParamError("voice_required", "--tts real 에는 실제 보이스 ID(--voice)가 필요합니다. 아무 단계도 시작하지 않았습니다")
    if max_scenes < 0 or max_chars < 0:  # 0 = 제한 없음
        raise DeckParamError("bad_limit", "--max-scenes, --max-chars 는 0(제한 없음) 이상이어야 합니다")
    if subtitles not in SUBTITLE_MODES:
        raise DeckParamError("bad_subtitles", f"--subtitles 는 {'|'.join(SUBTITLE_MODES)} 중 하나여야 합니다")
    try:
        new_glossary = load_glossary(glossary) if glossary is not None else None
    except PronunciationError as e:
        raise DeckParamError("bad_glossary", f"{e}. 아무 단계도 시작하지 않았습니다") from None
    if not outline_path.is_file():
        raise DeckParamError("input_missing", "outline.json 을 찾을 수 없습니다")
    ctx = load_context(outline_path, sources_path)  # 승인 안 됨·해시 다름·다른 sources.json 이면 OutlineNotApproved
    input_key = _key(ctx.outline["review"]["content_sha256"], ctx.sources.sha256 if ctx.sources else "")

    # --- 2) 예상 (mock 장면 기준). dry-run 은 여기서 끝: 외부 호출 0회, 파일 안 씀
    mock_scenes, mock_plan = make_scenes(ctx, None)
    est = build_video_estimate(ctx, mock_scenes, llm_mode=llm_mode, tts_mode=tts_mode, model=model, voice=voice,
                               settings=settings, max_scenes=max_scenes, max_chars=max_chars)  # fmt: skip
    if dry_run:
        say(f"[dry-run] 외부 호출 0회, 파일 안 씀. 목차 '{ctx.outline.get('title')}' 핵심 내용 {len(ctx.points)}개 → mock 장면 {len(mock_scenes)}개")
        for line in scene_rows_text(mock_scenes, mock_plan["scenes"]):
            say(line)
        if llm_mode == "real":
            say("  (real 이면 Claude 가 장면을 다시 구성한다. 핵심 내용을 묶으면 씬과 글자 수가 줄어든다)")
        for line in format_video_estimate(est, for_confirm=False):
            say(line)
        return {"dry_run": True, "scenes": [{"template": sc["template"], "section": sc["section"], "target_chars": sc["target_chars"]}
                                            for sc in mock_scenes], "estimate": est}  # fmt: skip

    # --- 3) 출력 폴더: 다른 목차·자료로 만든 폴더는 거절
    status_path = out_dir / "status.json"
    if status_path.exists():
        try:
            old = _read_json(status_path)
        except (OSError, ValueError):
            raise DeckParamError("status_unreadable", "status.json 을 읽을 수 없습니다. 새 --out 폴더를 쓰세요") from None
        if old.get("input_key") != input_key:
            raise DeckParamError("input_mismatch", "이 --out 폴더는 다른 목차나 자료로 만든 결과입니다. 새 --out 폴더를 쓰세요")
    elif out_dir.exists() and any(out_dir.iterdir()):
        raise DeckParamError("out_not_empty", "--out 폴더가 비어 있지 않고 이전 실행(status.json)도 아닙니다. 새 폴더를 쓰세요")

    # --- 4) 상한 (real 일 때). 넘으면 호출 전에 종료
    messages = {
        "max_scenes_exceeded": f"씬 {est['scenes']}개가 상한 {max_scenes}개를 넘어 호출하지 않았습니다 (--max-scenes)",
        "max_chars_exceeded": f"ElevenLabs 예상 {est['tts']['estimated_chars']:,}자가 상한 {max_chars:,}자를 넘어 호출하지 않았습니다 (--max-chars)",
        "scenes_prompt_exceeded": f"장면 구성 프롬프트 {est['scenes_prompt']['input_chars']:,}자가 상한을 넘어 호출하지 않았습니다 (LLM_SCENES_MAX_INPUT_CHARS)",
    }
    for code in est["exceeded"]:
        raise DeckError(code, messages[code])

    # --- 5) real 확인 (--yes 가 없으면 묻는다. 거절·비대화형이면 호출 0회로 종료)
    if llm_mode == "real" or tts_mode == "real":
        for line in format_video_estimate(est, for_confirm=True):
            say(line)
        say(f"⚠ {COPYRIGHT_NOTICE}")
        if not yes:
            try:
                ok = (confirm or cli_confirm)(est)
            except ConfirmUnavailable:
                raise DeckAborted("confirm_required", "비대화형이라 확인할 수 없습니다. 실행하려면 --yes 를 붙이세요 (호출 0회)") from None
            if not ok:
                raise DeckAborted("user_aborted", "사용자가 중단했습니다 (호출 0회)")

    # --- 6) provider (확인 뒤에 만든다. 키가 없으면 여기서 종료, 호출 0회)
    if llm_mode == "real":
        real_settings = settings.model_copy(update={"provider_mode": "real"})
        llm = llm or get_llm(real_settings)
        scenes_llm = scenes_llm or make_scenes_llm(real_settings, model)
    if tts_mode == "real" and tts is None:
        tts = get_tts(settings.model_copy(update={"provider_mode": "real"}))
    llm_proxy = _CountingLLM(llm) if llm_mode == "real" and llm is not None else None
    scenes_proxy = _CountingLLM(scenes_llm) if llm_mode == "real" and scenes_llm is not None else None
    if tts is None:
        from providers.tts.mock import MockTTS

        tts = MockTTS()
    tts_proxy = _CountingTTS(tts)

    out_dir.mkdir(parents=True, exist_ok=True)
    if status_path.exists():
        status = _Status(status_path, _read_json(status_path))
        for s in STAGES:
            if status.stage(s)["state"] == "running":
                status.stage(s)["state"] = "pending"
        status.save()
    else:
        status = _Status.new(status_path, input_key, outline_path.name)
    dirs = {s: out_dir / d for s, d in STAGE_DIRS.items()}
    if new_glossary is not None:  # 이 영상 용어집을 결과 폴더에 둔다
        (out_dir / GLOSSARY_FILE).write_text(
            json.dumps(glossary_json(new_glossary), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")  # fmt: skip
    try:
        lexicon = job_lexicon(out_dir)  # 용어집이 없으면 None (공통 사전만, 예전과 같다)
        display = job_display(out_dir)  # 나만의 용어 사전의 표시 글자 (없으면 {}: 대본을 건드리지 않는다)
    except PronunciationError as e:
        raise DeckParamError("bad_glossary", f"결과 폴더의 {GLOSSARY_FILE}: {e}") from None
    keys = {"scenes": _key(input_key, llm_mode, model if llm_mode == "real" else "")}
    keys["script"] = _key(keys["scenes"], llm_mode, model if llm_mode == "real" else "", allow_length_warning,
                         *([json.dumps(display, sort_keys=True, ensure_ascii=False)] if display else []))  # 표시 글자가 있을 때만 키에 더한다 (없으면 예전과 같다)
    keys["lecture"] = _key(keys["script"], tts_mode, voice if tts_mode == "real" else "",
                           *([fp] if (fp := tts_fingerprint(get_settings(), tts_mode)) else []))  # 목소리 설정이 기본이면 키가 예전과 같다
    if subtitles != "off":  # 자막을 켜면 강의 단계만 다시 (음성·클립은 캐시). 끄면 키가 예전과 같다
        keys["lecture"] = _key(keys["lecture"], "subtitles", subtitles)
    if lexicon is not None:  # 용어집이 바뀌면 강의 단계를 다시. 없으면 키가 예전과 같다
        keys["lecture"] = _key(keys["lecture"], "lexicon", lexicon.digest())
    outputs = {
        "scenes": lambda: (dirs["scenes"] / "scenes_input.json").is_file() and (dirs["scenes"] / "plan.json").is_file(),
        "script": lambda: (dirs["script"] / "scenes.json").is_file() and (dirs["script"] / "result.json").is_file(),
        "lecture": lambda: (dirs["lecture"] / "lectures.json").is_file(),
    }
    reused: list[str] = []

    def run_stage(stage: str, work: Callable[[], dict], read_back: Callable[[], dict]) -> dict:
        rec = status.stage(stage)
        if rec["state"] == "done" and rec["inputs_key"] == keys[stage] and outputs[stage]():
            info = read_back()
            status.update(stage, reused=True)
            reused.append(stage)
            emit(stage, "done", {"scene_count": info.get("scene_count"), "reused": True})
            return info
        if stage != "lecture" and dirs[stage].is_dir() and not dirs[stage].is_symlink():
            reset_stage_dir(dirs[stage])  # 이 도구가 만든 단계 폴더 (실패 기록 errors_<n>.json 만 남긴다). lecture 는 TTS/렌더 캐시가 있어 지우지 않는다
        status.update(stage, state="running", started_at=_now(), finished_at=None, scene_count=None,
                      warning_count=None, error=None, inputs_key=keys[stage], reused=False)  # fmt: skip
        emit(stage, "running", {})
        try:
            info = work()
        except BaseException as e:
            status.update(stage, state="failed", finished_at=_now(), error=_err_id(e))
            emit(stage, "failed", {"error": _err_id(e)})
            raise
        status.update(stage, state="done", finished_at=_now(), scene_count=info.get("scene_count"), warning_count=info.get("warning_count"))
        emit(stage, "done", {"scene_count": info.get("scene_count"), "reused": False})
        return info

    def summarize_plan(plan: dict) -> dict:
        s = plan["summary"]
        return {"scene_count": s["scenes"], "points": s["points"], "templates": s["templates"], "origins": s["origins"],
                "warning_count": len(plan["warnings"]), "warnings": s["warnings"], "llm_calls": plan["llm"]["calls"]}  # fmt: skip

    # --- 7) 1단계: 장면 (real 이면 장면 구성 호출. 씬이 상한을 넘으면 대본 전에 종료)
    def do_scenes() -> dict:
        try:
            scenes, plan = make_scenes(ctx, scenes_proxy, model) if scenes_proxy is not None else make_scenes(ctx, None)
        except ScenesResponseError as e:
            write_format_failure(dirs["scenes"], e)  # 형식 실패 응답 원문 앞부분을 작업 폴더 errors.json 에 (화면·api.log 에는 원문 없음)
            raise
        write_outputs(dirs["scenes"], scenes, plan)
        return summarize_plan(plan)

    summaries = {"scenes": run_stage("scenes", do_scenes, lambda: summarize_plan(_read_json(dirs["scenes"] / "plan.json")))}
    if (llm_mode == "real" or tts_mode == "real") and max_scenes > 0 and summaries["scenes"]["scene_count"] > max_scenes:
        raise DeckError("max_scenes_exceeded", f"만든 씬 {summaries['scenes']['scene_count']}개가 상한 {max_scenes}개를 넘어 대본을 만들지 않았습니다 (--max-scenes)")

    # --- 8) 2단계: 대본
    def save_scenes(scenes: list[dict], plan: dict) -> None:
        _write_json_atomic(dirs["scenes"] / "scenes_input.json", {"scenes": scenes})
        _write_json_atomic(dirs["scenes"] / "plan.json", plan)

    def do_script() -> dict:
        """도입·정리 장면이 마커 위반으로 실패하면 그 장면만 explain_lines 로 단순하게 바꿔 한 번 더 (simplify_scene 의 단계마다 한 번:
        도입은 섹션 제목 -> 주제 항목 1개, 정리는 항목 1개).

        다시 돌릴 때 앞서 통과한 씬은 LLM 캐시를 쓴다 (같은 프롬프트). 1단계 파일을 고친다 (deck_to_video 의 아이콘 고르기와 같은 방식).
        """
        scenes = _read_json(dirs["scenes"] / "scenes_input.json")["scenes"]
        plan = _read_json(dirs["scenes"] / "plan.json")
        if any([add_guide(sc, ctx.section_titles) for sc in scenes]):  # 지시가 없던 이전 1단계 결과에도 넣는다
            save_scenes(scenes, plan)
        simplified: list[int] = []
        while True:
            try:
                res = run_script_gen(
                    dirs["scenes"] / "scenes_input.json", dirs["script"],
                    llm=llm_proxy if llm_mode == "real" else None, model_label=model if llm_mode == "real" else "mock",
                    max_scenes=(max_scenes or None) if llm_mode == "real" else None, say=say, allow_length_warning=allow_length_warning,
                )  # fmt: skip
                break
            except ScriptGenError as e:
                try:
                    entry = _read_json(dirs["script"] / "errors.json")["errors"][0]
                except (OSError, ValueError, KeyError, IndexError):
                    raise e from e.__cause__
                i = entry["scene_index"]
                kinds = {v["kind"] for v in entry.get("violations", [])}
                new = simplify_scene(ctx, scenes[i], simplified.count(i)) if entry.get("error") is None and kinds & MARKER_KINDS else None
                if new is None:
                    raise
                say(f"⚠ 씬 {i} ({scenes[i]['role']}) 마커 위반: 항목 {len(new['bullets'])}개 explain_lines 로 바꿔 한 번 더 시도합니다")
                scenes[i] = new
                row = plan["scenes"][i]
                row.update(template="explain_lines", origin="simplified", icons=new["icons"], warnings=[*row["warnings"], "script_simplified"])
                plan["warnings"].append({"scene": i + 1, "code": "script_simplified", "kinds": sorted(kinds)})
                plan["summary"]["templates"] = dict(sorted(Counter(sc["template"] for sc in scenes).items()))
                plan["summary"]["origins"] = dict(sorted(Counter(r["origin"] for r in plan["scenes"]).items()))
                plan["summary"]["warnings"] = dict(sorted(Counter(w["code"] for w in plan["warnings"]).items()))
                save_scenes(scenes, plan)
                simplified.append(i)
        summaries["scenes"] = summarize_plan(plan)
        if minutes := ctx.outline.get("minutes"):  # 고른 분량의 110% 를 넘으면 긴 장면만 줄여 다시 쓰고, 그래도 넘치면 음성 전에 종료
            fit_to_minutes(dirs["script"], scenes, int(minutes), llm_proxy if llm_mode == "real" else None, say)
            res = _read_json(dirs["script"] / "result.json")
        if apply_display_terms(dirs["script"], dirs["scenes"] / "scenes_input.json", display):  # 용어 사전의 표시 글자 (분량 맞춘 뒤, 비었으면 아무것도 안 한다)
            res = _read_json(dirs["script"] / "result.json")
        return {**summarize_script(res), "warning_count": script_warning_count(res), "simplified_scenes": list(dict.fromkeys(simplified))}

    def read_script() -> dict:
        res = _read_json(dirs["script"] / "result.json")
        return {**summarize_script(res), "warning_count": script_warning_count(res)}

    summaries["script"] = run_stage("script", do_script, read_script)
    safe_quality_report(out_dir, ctx, dirs["scenes"], dirs["script"])  # 새 파일 quality_report.json 만 쓴다. 예외는 안에서 로그로만 (결과·재시도·비용 영향 없음)
    script_scenes = _read_json(dirs["script"] / "scenes.json")["scenes"]
    if tts_mode == "real":  # 대본이 나온 뒤 실제 글자 수로 한 번 더 (예상보다 길면 음성 전에 종료)
        chars = sum(len(sc.get("script", "")) for sc in script_scenes)
        if max_chars > 0 and chars > max_chars:
            raise DeckError("max_chars_exceeded", f"대본 {chars:,}자가 상한 {max_chars:,}자를 넘어 음성을 만들지 않았습니다 (--max-chars)")
    pptx_info = None
    if pptx:  # 대본 단계 결과로 매번 다시 만든다 (외부 호출 없음, 몇 초)
        res_pptx = build_pptx(script_scenes, out_dir / PPTX_NAME)
        pptx_info = {"file": PPTX_NAME, **{k: res_pptx[k] for k in ("slides", "templates", "font", "shrunk", "unfit")}}
        say(f"PPTX: {out_dir / PPTX_NAME} (슬라이드 {pptx_info['slides']}장)")

    # --- 9) 3단계: 음성 + 렌더 + 강의 조립
    rendered = {"n": 0}

    def progress_render(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
        render(props_path, public_dir, out_mp4)
        rendered["n"] += 1
        emit("lecture", "running", lecture_progress(script_scenes, rendered["n"]))

    progress_render.supports = getattr(render, "supports", None)

    def lecture_info(res: dict) -> dict:
        summary, lectures = summarize_lecture(res, script_scenes)
        for lec in lectures:  # deck_to_video 와 폴더 이름만 다르다
            lec["file"] = f"{STAGE_DIRS['lecture']}/{Path(lec['file']).name}"
            if "subtitles" in lec:  # 자막 경로도 (summarize_lecture 는 흐름 A 폴더 이름을 붙인다)
                lec["subtitles"] = {k: f"{STAGE_DIRS['lecture']}/{Path(v).name}" for k, v in lec["subtitles"].items()}
        return {**summary, "scene_count": len(script_scenes), "lectures": lectures}

    def do_lecture() -> dict:
        return lecture_info(run_lecture(
            dirs["script"] / "scenes.json", dirs["lecture"], tts_mode=tts_mode, voice_id=voice if tts_mode == "real" else None,
            tts=tts_proxy, render=progress_render, probe=probe, concat=concat,
            **({"subtitles": subtitles} if subtitles != "off" else {}),
            **({"lexicon": lexicon} if lexicon is not None else {}),
        ))  # fmt: skip

    summaries["lecture"] = run_stage("lecture", do_lecture, lambda: lecture_info(_read_json(dirs["lecture"] / "lectures.json")))

    # --- 10) video_result.json
    sc, lec = summaries["scenes"], summaries["lecture"]
    result = {
        "version": RESULT_VERSION,
        "input": {"outline": outline_path.name, "outline_sha256": ctx.outline["review"]["content_sha256"],
                  "sources_sha256": ctx.sources.sha256 if ctx.sources else None},
        "stages": {
            "scenes": {k: sc[k] for k in ("scene_count", "points", "templates", "origins", "warning_count", "warnings")},
            "script": summaries["script"],
            "lecture": {"lecture_count": lec["lecture_count"], "warning_count": lec["warning_count"]},
        },
        "lectures": lec["lectures"],
        "total_duration_sec": lec["total_duration_sec"],
        "models": {"llm": model if llm_mode == "real" else "mock", "tts": tts_mode, "voice_id": voice if tts_mode == "real" else "mock"},
        "calls": {"llm": _call_info(llm_mode, llm_proxy, scenes_proxy), "tts": _call_info(tts_mode, tts_proxy)},
        "reused_stages": reused,
        "elapsed_sec": round(time.monotonic() - started, 1),
    }  # fmt: skip
    if pptx_info is not None:
        result["pptx"] = pptx_info
    _write_json_atomic(out_dir / "video_result.json", result)
    return result


def format_result(result: dict, out_dir: Path) -> list[str]:
    st, calls = result["stages"], result["calls"]
    lines = [
        "",
        f"=== outline_to_video 결과: {result['input']['outline']} ===",
        f"핵심 내용 {st['scenes']['points']}개 → 씬 {st['scenes']['scene_count']}개 ("
        + ", ".join(f"{k} {v}" for k, v in st["scenes"]["templates"].items()) + ")",
        "만든 방식: " + ", ".join(f"{k} {v}" for k, v in st["scenes"]["origins"].items()),
        f"장면 경고 {st['scenes']['warning_count']}개" + (": " + ", ".join(f"{k} {v}" for k, v in st["scenes"]["warnings"].items()) if st["scenes"]["warnings"] else ""),
        f"대본 길이 경고로 통과한 씬: {st['script']['length_warning_scenes']}개",
        f"강의 {len(result['lectures'])}개, 총 {result['total_duration_sec']}초, 강의 경고 {st['lecture']['warning_count']}개",
    ]  # fmt: skip
    for lec in result["lectures"]:
        lines.append(f"  - {Path(out_dir) / lec['file']}  {lec['duration_sec']}초, 씬 {len(lec['scenes'])}개, 섹션 {lec['sections']}")
    lines += [
        f"호출: Claude {calls['llm']['requests']}회(캐시 {calls['llm']['cache_hits']}), 음성 {calls['tts']['requests']}회(캐시 {calls['tts']['cache_hits']}), "
        f"실제 외부 호출 {calls['llm']['external_calls'] + calls['tts']['external_calls']}회",
        (f"재사용한 단계: {', '.join(result['reused_stages'])}" if result["reused_stages"] else "재사용한 단계 없음") + f", 소요 {result['elapsed_sec']}초",
        f"결과 파일: {Path(out_dir) / 'video_result.json'}",
    ]  # fmt: skip
    if "pptx" in result:
        lines.append(f"PPTX: {Path(out_dir) / result['pptx']['file']} (슬라이드 {result['pptx']['slides']}장, 글꼴 {result['pptx']['font']})")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.outline_to_video", description="승인된 목차 -> 강의 영상 (기본 전부 mock, 무료)")
    ap.add_argument("--outline", type=Path, required=True, help="승인된 outline.json")
    ap.add_argument("--sources", type=Path, help="목차를 승인할 때 쓴 sources.json (자료로 만든 목차면 필수)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 Claude API 호출(비용)")
    ap.add_argument("--tts", choices=["mock", "real"], default="mock", help="real 은 ElevenLabs 호출(크레딧). --voice 필수")
    ap.add_argument("--voice", help="보이스 ID (--tts real 에 필수, 없으면 ELEVENLABS_DEFAULT_VOICE_ID)")
    ap.add_argument("--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help=f"real 일 때 씬 수 상한 (기본 {DEFAULT_MAX_SCENES})")
    ap.add_argument("--max-chars", type=int, help=f"real TTS 일 때 ElevenLabs 글자 수 상한 (기본 {DEFAULT_MAX_CHARS})")
    ap.add_argument("--allow-length-warning", action="store_true", help="분량·문장 길이 위반만 남은 씬을 경고로 통과 (script_gen 에 그대로 전달)")
    ap.add_argument("--yes", action="store_true", help="real 확인 프롬프트를 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--dry-run", action="store_true", help="mock 장면 목록과 예상 호출만 (외부 호출 0회, 파일 안 씀)")
    ap.add_argument("--pptx", action="store_true", help=f"대본 단계 뒤 고칠 수 있는 PPTX(<out>/{PPTX_NAME})도 만든다 (외부 호출 없음)")
    ap.add_argument("--subtitles", choices=SUBTITLE_MODES, default="off",
                    help="file: 강의마다 SRT·VTT 자막 파일, burn: 파일 + 화면 자막 (기본 off)")  # fmt: skip
    ap.add_argument("--glossary", type=Path,
                    help='이 영상 용어집 JSON ({"words": {"ElevenLabs": "일레븐랩스"}}). 공통 발음 사전보다 우선, 결과 폴더에 보관')  # fmt: skip
    args = ap.parse_args(argv)
    args.voice = resolve_voice(args.voice)
    settings = DeckSettings()
    try:
        result = run_outline_to_video(
            args.outline, args.out, sources_path=args.sources, llm_mode=args.llm, tts_mode=args.tts, voice=args.voice,
            max_scenes=args.max_scenes, max_chars=args.max_chars, allow_length_warning=args.allow_length_warning,
            yes=args.yes, dry_run=args.dry_run, pptx=args.pptx, settings=settings,
            subtitles=args.subtitles, glossary=args.glossary,
        )  # fmt: skip
    except DeckAborted as e:
        print(f"중단: {_scrub(str(e), settings)}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        if isinstance(e.__cause__, LLMError):
            print(f"error: {_scrub(str(e.__cause__), settings)}", file=sys.stderr)
        if isinstance(e, (*SAFE_MESSAGE_TYPES, DeckError, *ERROR_IDS)):
            print(f"error: {_scrub(str(e), settings)}", file=sys.stderr)
        else:
            print(f"error: 예상하지 못한 오류 ({type(e).__name__})", file=sys.stderr)
        return 1
    if not args.dry_run:
        for line in format_result(result, args.out):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
