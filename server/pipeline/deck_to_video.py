"""PPTX 하나 -> 강의 영상: python -m pipeline.deck_to_video <pptx> --out <폴더> [--llm mock|real] [--tts mock|real] [--voice ID]

단계: import -> scenes -> script -> lecture (출력 폴더 1_import, 2_scenes, 3_script, 4_lecture). 각 단계는 기존 함수를 그대로 부른다.
핵심은 라이브러리 함수 `run_deck_to_video` 이고 CLI 는 얇다 (웹 API 가 같은 함수를 부른다).

안전: 기본은 전부 mock(무료). real 은 명시해야만 켜지고, 켜지면 호출 전에 예상 호출을 보여 주고 확인을 받는다.
status.json(진행)과 deck_result.json(결과)에는 대본·슬라이드 본문·키·절대경로를 쓰지 않는다.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from core.config import Settings, get_settings, resolve_voice
from media.speech import GLOSSARY_FILE, PronunciationError, glossary_json, job_display, job_lexicon, load_glossary
from media.subtitles import SUBTITLE_MODES
from pipeline.display_terms import apply_display_terms
from pipeline.error_archive import reset_stage_dir
from pipeline.import_ import import_pptx
from pipeline.lecture import (
    DEFAULT_MAX_SECONDS,
    DEFAULT_MIN_SECONDS,
    ConcatError,
    LectureParamError,
    ffmpeg_concat,
    plan_lectures,
    probe_media,
    run_lecture,
)
from pipeline.scene import PADDING_SEC, Renderer, RenderError, SceneInputError, remotion_render
from pipeline.script_gen import ScriptGenError, ScriptInputError, ScriptLimitError, run_script_gen, script_warning_count
from pipeline.slide_timeline import write_timeline
from media.templates import LAYOUT_VERSION_PPT
from pipeline.slides_to_scenes import (
    STYLES,
    SlidesInputError,
    SlidesLimitError,
    icon_settings,
    relabel_icons_with_llm,
    run_slides_to_scenes,
)
from providers.base import LLMProvider, TTSProvider
from providers.factory import get_llm, get_tts
from providers.llm.claude import LLMError
from providers.tts.elevenlabs import TTSError
from providers.tts.voice_config import fingerprint as tts_fingerprint
from providers.tts.mock import SEC_PER_CHAR as MOCK_SEC_PER_CHAR

STAGES = ("import", "scenes", "script", "lecture")
STAGE_DIRS = {"import": "1_import", "scenes": "2_scenes", "script": "3_script", "lecture": "4_lecture"}
STATES = ("pending", "running", "done", "failed")
STATUS_VERSION = 1
RESULT_VERSION = 1

DEFAULT_MAX_SCENES = 12  # real 일 때 한 번에 쓸 수 있는 씬 수 상한 (script_gen 의 기본 10 과 따로)
DEFAULT_MAX_CHARS = 2500  # real TTS 일 때 ElevenLabs 예상 글자 수 상한
REAL_SEC_PER_CHAR = 0.135  # 진짜 음성의 글자당 시간 (Handoff 실측, 강의 개수 예측용)

STATUS_KEYS = ("version", "input_sha256", "input_name", "stage", "state", "updated_at", "stages")
STAGE_KEYS = ("state", "started_at", "finished_at", "scene_count", "warning_count", "error", "inputs_key", "reused")
RESULT_KEYS = (
    "version", "input", "stages", "lectures", "total_duration_sec", "models", "calls", "reused_stages", "elapsed_sec",
)  # fmt: skip

COPYRIGHT_NOTICE = "PPT 내용이 외부 API(Anthropic, ElevenLabs)로 전송됩니다. 저작권 자료가 아닌지 확인하세요"

ProgressFn = Callable[[str, str, dict], None]
ConfirmFn = Callable[[dict], bool]


class DeckSettings(Settings):
    """Settings 에 deck_to_video 전용 값만 더한다 (core/config.py 는 그대로). 환경변수 ELEVENLABS_REMAINING_CHARS, ELEVENLABS_PRICE_PER_1K_CHARS."""

    elevenlabs_remaining_chars: int | None = None
    elevenlabs_price_per_1k_chars: float | None = None  # 환경변수 ELEVENLABS_PRICE_PER_1K_CHARS (USD). 있을 때만 달러 추정을 표시


class DeckError(RuntimeError):
    """실행을 중단한다. code 는 status.json 의 error 로 남는 짧은 식별자."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DeckParamError(DeckError):
    """인자 오류. 아무 단계도 시작하지 않았고 출력 폴더도 건드리지 않았다."""


class DeckAborted(DeckError):
    """사용자가 확인하지 않았다 (n, 비대화형). 종료 코드 2."""


class ConfirmUnavailable(RuntimeError):
    """대화형 입력을 받을 수 없다 (stdin 이 터미널이 아님)."""


# ---------------------------------------------------------------- 작은 도구


SCENE_OVERHEAD_CHARS = 40  # 남은 시간 어림: 씬마다 글자 수와 상관없이 드는 일(렌더 시작 등)을 글자 수로 친 값 (어림)


def lecture_progress(script_scenes: list[dict], done: int) -> dict:
    """영상 만들기 진행 (화면의 남은 시간 어림용): 씬 수와 함께, 끝난 씬까지의 일의 양(대본 글자 + 씬마다 SCENE_OVERHEAD_CHARS)과 전체.
    음성·렌더 시간은 대본 길이를 따라가므로, 씬 수로만 나누면 짧은 씬·긴 씬이 섞일 때 남은 시간이 오르내린다."""
    work = [len(sc.get("script") or "") + SCENE_OVERHEAD_CHARS for sc in script_scenes]
    return {"scene": done, "scene_count": len(script_scenes), "work_done": sum(work[:done]), "work_total": sum(work)}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _key(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # 같은 폴더 안의 교체라 읽는 쪽은 옛 파일이나 새 파일만 본다


def _read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


ERROR_IDS: dict[type, str] = {
    ScriptGenError: "script_gen_failed",
    ScriptInputError: "script_input_invalid",
    ScriptLimitError: "script_limit_exceeded",
    SlidesInputError: "slides_input_invalid",
    SlidesLimitError: "slides_limit_exceeded",
    SceneInputError: "scene_input_invalid",
    RenderError: "render_failed",
    ConcatError: "concat_failed",
    LectureParamError: "lecture_param_invalid",
    TTSError: "tts_failed",
    LLMError: "llm_failed",
}
SAFE_MESSAGE_TYPES = tuple(ERROR_IDS)  # 메시지에 키·본문이 없다고 기존 코드가 보장하는 예외들


def _error_id(e: BaseException) -> str:
    if isinstance(e, DeckError):
        return e.code
    for typ, code in ERROR_IDS.items():
        if isinstance(e, typ):
            return code
    return "unexpected_error"


class _Counting:
    """provider 호출을 센다. 그 밖의 속성(last_cached 등)은 안의 provider 로 넘긴다."""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.requests = 0
        self.cache_hits = 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def _count(self) -> None:
        self.requests += 1
        if getattr(self._inner, "last_cached", None) is True:
            self.cache_hits += 1


class _CountingLLM(_Counting):
    def generate_json(self, system, prompt, schema, images=None):  # noqa: ANN001
        try:
            return self._inner.generate_json(system, prompt, schema, images)
        finally:
            self._count()


class _CountingTTS(_Counting):
    def synthesize(self, text, voice_id, settings):  # noqa: ANN001
        try:
            return self._inner.synthesize(text, voice_id, settings)
        finally:
            self._count()


# ---------------------------------------------------------------- status.json


class _Status:
    def __init__(self, path: Path, data: dict) -> None:
        self.path, self.data = path, data

    @classmethod
    def new(cls, path: Path, input_sha: str, input_name: str) -> "_Status":
        blank = {"state": "pending", "started_at": None, "finished_at": None, "scene_count": None,
                 "warning_count": None, "error": None, "inputs_key": None, "reused": False}  # fmt: skip
        data = {"version": STATUS_VERSION, "input_sha256": input_sha, "input_name": input_name, "stage": STAGES[0],
                "state": "pending", "updated_at": _now(), "stages": {s: dict(blank) for s in STAGES}}  # fmt: skip
        st = cls(path, data)
        st.save()
        return st

    def stage(self, name: str) -> dict:
        return self.data["stages"][name]

    def _overall(self) -> str:
        states = [self.stage(s)["state"] for s in STAGES]
        for s in ("failed", "running"):
            if s in states:
                return s
        return "done" if all(x == "done" for x in states) else "pending"

    def save(self) -> None:
        self.data["state"] = self._overall()
        self.data["updated_at"] = _now()
        _write_json_atomic(self.path, self.data)

    def update(self, name: str, **fields: object) -> None:
        self.data["stage"] = name
        self.stage(name).update(fields)
        self.save()


# ---------------------------------------------------------------- 요약 (모두 코드·숫자, 본문 없음)


def _warning_codes(plan: dict) -> Counter:
    codes: Counter = Counter()
    for sl in plan.get("slides", []):
        for w in sl.get("warnings", []):
            codes[w["code"] if isinstance(w, dict) else str(w)] += 1
    for w in plan.get("warnings", []):
        codes[w.get("code", "unknown") if isinstance(w, dict) else str(w)] += 1
    return codes


def summarize_scenes(plan: dict, scenes: list[dict]) -> dict:
    skipped = Counter(sl.get("reason", "unknown") for sl in plan["slides"] if sl.get("action") == "skipped")
    codes = _warning_codes(plan)
    return {
        "scene_count": len(scenes),
        "slide_count": plan["summary"]["slides"],
        "skipped_slides": sum(skipped.values()),
        "skipped_reasons": dict(sorted(skipped.items())),
        "warning_count": sum(codes.values()),
        "warnings": dict(sorted(codes.items())),
        "templates": dict(sorted(Counter(sc["template"] for sc in scenes).items())),
        "themes": dict(sorted(Counter(sc.get("theme", "default") for sc in scenes).items())),
    }


def summarize_script(result: dict) -> dict:
    warned = result.get("length_warning_scenes", [])
    return {
        "scene_count": result["scene_count"],
        "length_warning_scenes": len(warned),  # --allow-length-warning 으로 통과한 씬 수 (끈 경우 항상 0)
        "allow_length_warning": bool(result.get("allow_length_warning", False)),
        "model": result["model"],
    }


def summarize_lecture(result: dict, scenes: list[dict]) -> tuple[dict, list[dict]]:
    lectures = []
    for lec in result["lectures"]:
        lectures.append({
            "file": f"{STAGE_DIRS['lecture']}/{lec['file']}",
            "duration_sec": lec["duration_sec"],
            "scenes": [{"scene": s["scene"], "template": scenes[s["scene"] - 1]["template"],
                        "duration_sec": s["duration_sec"]} for s in lec["scenes"]],
            "sections": lec["sections"],
            "warning_count": len(lec["warnings"]),
            **({"subtitles": {k: f"{STAGE_DIRS['lecture']}/{lec['subtitles'][k]}" for k in ("srt", "vtt")}}
               if "subtitles" in lec else {}),  # fmt: skip
        })  # fmt: skip
    summary = {
        "lecture_count": len(lectures),
        "warning_count": len(result["warnings"]),
        "total_duration_sec": result["total_scene_seconds"],
    }
    return summary, lectures


# ---------------------------------------------------------------- 예상 호출

def build_estimate(
    scenes: list[dict], *, llm_mode: str, tts_mode: str, model: str, voice: str | None, settings: DeckSettings,
    max_scenes: int, max_chars: int, max_lectures: int | None, icon_calls: int | None = None,
) -> dict:  # fmt: skip
    """호출 전에 보여 줄 예상. 글자 수는 씬 target_chars 합계의 근사다 (실제 대본은 ±10%).

    icon_calls: 설명형 아이콘 고르기 호출 수 (explainer 일 때만 넘긴다. None 이면 키가 없어 classic 예상은 그대로).
    """
    n = len(scenes)
    chars = sum(int(sc["target_chars"]) for sc in scenes)
    per_char = REAL_SEC_PER_CHAR if tts_mode == "real" else MOCK_SEC_PER_CHAR
    plan = plan_lectures(
        [{"section": sc["section"], "duration": int(sc["target_chars"]) * per_char + PADDING_SEC} for sc in scenes],
        DEFAULT_MAX_SECONDS, DEFAULT_MIN_SECONDS,
    )  # fmt: skip
    remaining = settings.elevenlabs_remaining_chars
    est = {
        "scenes": n,
        "llm": {"mode": llm_mode, "model": model if llm_mode == "real" else "mock",
                "min_calls": n if llm_mode == "real" else 0, "max_calls": 2 * n if llm_mode == "real" else 0},
        "tts": {"mode": tts_mode, "voice": voice if tts_mode == "real" else "mock",
                "estimated_chars": chars if tts_mode == "real" else 0, "approximate": True,
                "estimated_usd": round(chars / 1000 * settings.elevenlabs_price_per_1k_chars, 4)
                if tts_mode == "real" and settings.elevenlabs_price_per_1k_chars is not None else None,
                "remaining_chars": remaining if tts_mode == "real" else None,
                "ratio": round(chars / remaining, 3) if tts_mode == "real" and remaining else None},
        "lectures_predicted": len(plan["lectures"]),
        "limits": {"max_scenes": max_scenes, "max_chars": max_chars, "max_lectures": max_lectures},
        "exceeded": [],
    }  # fmt: skip
    if icon_calls is not None:
        extra = icon_calls if llm_mode == "real" else 0
        est["llm"]["icon_calls"] = extra
        est["llm"]["min_calls"] += extra
        est["llm"]["max_calls"] += extra
    real = llm_mode == "real" or tts_mode == "real"
    if real and max_scenes > 0 and n > max_scenes:  # 0 = 제한 없음
        est["exceeded"].append("max_scenes_exceeded")
    if tts_mode == "real" and max_chars > 0 and chars > max_chars:
        est["exceeded"].append("max_chars_exceeded")
    if real and max_lectures is not None and len(plan["lectures"]) > max_lectures:
        est["exceeded"].append("max_lectures_exceeded")
    return est


def limit_text(lim: dict) -> str:
    """예상 출력의 상한 문구. 0 = 제한 없음. 둘 다 켜져 있으면 예전 문구와 같다."""
    scenes = f"씬 {lim['max_scenes']}개" if lim["max_scenes"] > 0 else "씬 제한 없음"
    chars = f"글자 {lim['max_chars']:,}자(real TTS)" if lim["max_chars"] > 0 else "글자 제한 없음"
    return f"{scenes}, {chars}"


def format_estimate(est: dict, *, for_confirm: bool) -> list[str]:
    llm, tts, lim = est["llm"], est["tts"], est["limits"]
    lines = ["예상 호출 (실행 전 근사)"]
    if llm["mode"] == "real":
        icons = f", 아이콘 고르기 {llm['icon_calls']}회 포함" if llm.get("icon_calls") else ""
        lines.append(f"  Claude: 대본 {est['scenes']}씬 → 호출 {llm['min_calls']}회 (재요청 포함 최대 {llm['max_calls']}회{icons}), 모델 {llm['model']}")
    else:
        lines.append("  Claude: mock (호출 0회)")
    if tts["mode"] == "real":
        ratio = f", 남은 한도의 약 {tts['ratio'] * 100:.0f}%" if tts["ratio"] is not None else ""
        usd = f", 약 ${tts['estimated_usd']} 추정(설정한 단가 기준)" if tts["estimated_usd"] is not None else ""
        lines.append(
            f"  ElevenLabs: 약 {tts['estimated_chars']:,}자(씬 목표 글자 수 합계의 근사, 실제 대본은 ±10%)"
            f"{ratio}{usd}, 보이스 {tts['voice']}"
        )
    else:
        lines.append("  ElevenLabs: mock (호출 0회)")
    lines.append(f"  강의 약 {est['lectures_predicted']}개 예상 (글자 수 기준 근사)")
    lines.append(
        f"  상한: {limit_text(lim)}"
        + (f", 강의 {lim['max_lectures']}개" if lim["max_lectures"] is not None else "")
    )
    if est["exceeded"] and not for_confirm:
        lines.append("  ⚠ 상한 초과: " + ", ".join(est["exceeded"]) + " (실제 실행이면 호출 전에 종료)")
    return lines


def cli_confirm(est: dict) -> bool:
    """기본 확인: 터미널에서 y/N. 터미널이 아니면 묻지 않고 ConfirmUnavailable."""
    if not sys.stdin or not sys.stdin.isatty():
        raise ConfirmUnavailable
    try:
        answer = input("계속할까요? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


# ---------------------------------------------------------------- 본체


def run_deck_to_video(
    pptx_path: Path,
    out_dir: Path,
    *,
    llm_mode: str = "mock",
    tts_mode: str = "mock",
    voice: str | None = None,
    max_scenes: int = DEFAULT_MAX_SCENES,
    max_lectures: int | None = None,
    max_chars: int | None = None,
    allow_length_warning: bool = False,
    yes: bool = False,
    dry_run: bool = False,
    confirm: ConfirmFn | None = None,
    on_progress: ProgressFn | None = None,
    say: Callable[[str], None] = print,
    llm: LLMProvider | None = None,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Callable = ffmpeg_concat,
    settings: DeckSettings | None = None,
    style: str = "classic",
    subtitles: str = "off",  # off | file(강의 SRT·VTT) | burn(파일 + 화면). off 면 결과와 단계 재사용 키가 예전과 같다
    glossary: Path | None = None,  # 이 영상 용어집 JSON. 결과 폴더의 glossary.json 으로 복사해 다음 실행·장면 수정도 같은 읽는 법을 쓴다
) -> dict:
    """PPTX 하나를 강의 영상으로 만든다. 성공하면 deck_result.json 과 같은 dict (dry_run 이면 예상만 담은 dict).

    실패는 예외로 알린다: DeckAborted(확인 안 함, 종료 코드 2), 그 밖의 DeckError 와 기존 단계 예외(종료 코드 1).
    llm/tts 를 주면 만들지 않고 그대로 쓴다 (테스트의 가짜 provider, 웹이 미리 만든 provider).
    confirm(est) -> bool: real 일 때 --yes 가 없으면 호출 전에 부른다 (기본은 터미널 y/N, 웹은 자기 확인을 넘긴다).
    on_progress(stage, state, info): 단계 시작·재사용·완료·실패마다 (lecture 는 씬 렌더마다 한 번 더).
    style="explainer": 2단계가 설명형으로 옮긴다. --llm real 이면 확인 뒤 3단계 시작에서 아이콘을 한 번 호출로 고른다.
    """
    started = time.monotonic()
    emit = on_progress or (lambda stage, state, info: None)
    pptx_path, out_dir = Path(pptx_path), Path(out_dir)
    settings = settings or DeckSettings()
    max_chars = DEFAULT_MAX_CHARS if max_chars is None else max_chars
    model = settings.llm_model

    # --- 1) 인자 확인: 아무것도 만들거나 부르기 전에
    if llm_mode not in ("mock", "real") or tts_mode not in ("mock", "real"):
        raise DeckParamError("bad_mode", "--llm, --tts 는 mock 또는 real 이어야 합니다")
    if style not in STYLES:
        raise DeckParamError("bad_style", f"--style 은 {'|'.join(STYLES)} 중 하나여야 합니다")
    explainer = style == "explainer"
    if tts_mode == "real" and (voice is None or voice.strip() in ("", "mock")):
        raise DeckParamError("voice_required", "--tts real 에는 실제 보이스 ID(--voice)가 필요합니다. 아무 단계도 시작하지 않았습니다")
    if max_scenes < 0 or max_chars < 0 or (max_lectures is not None and max_lectures <= 0):  # max_scenes, max_chars 는 0 = 제한 없음
        raise DeckParamError("bad_limit", "--max-scenes, --max-chars 는 0(제한 없음) 이상, --max-lectures 는 0보다 커야 합니다")
    if subtitles not in SUBTITLE_MODES:
        raise DeckParamError("bad_subtitles", f"--subtitles 는 {'|'.join(SUBTITLE_MODES)} 중 하나여야 합니다")
    if not pptx_path.is_file():
        raise DeckParamError("input_missing", "입력 PPTX 파일을 찾을 수 없습니다")
    try:
        new_glossary = load_glossary(glossary) if glossary is not None else None
    except PronunciationError as e:
        raise DeckParamError("bad_glossary", f"{e}. 아무 단계도 시작하지 않았습니다") from None

    # --- 2) 입력 해시와 출력 폴더: 다른 PPTX 가 만든 폴더는 거절
    input_sha = _sha256_file(pptx_path)
    status_path = out_dir / "status.json"
    if status_path.exists():
        try:
            old = _read_json(status_path)
        except (OSError, ValueError):
            raise DeckParamError("status_unreadable", "status.json 을 읽을 수 없습니다. 새 --out 폴더를 쓰세요") from None
        if old.get("input_sha256") != input_sha:
            raise DeckParamError(
                "input_mismatch",
                "이 --out 폴더는 다른 PPTX(해시 다름)로 만든 결과입니다. 새 --out 폴더를 쓰세요",
            )
    elif out_dir.exists() and any(out_dir.iterdir()):
        raise DeckParamError("out_not_empty", "--out 폴더가 비어 있지 않고 이전 실행(status.json)도 아닙니다. 새 폴더를 쓰세요")

    # --- 3) provider 만들기 (real 이어도 호출은 없다. 키가 없으면 여기서 종료). dry-run 은 만들지 않는다
    if not dry_run:
        if llm_mode == "real" and llm is None:
            llm = get_llm(settings.model_copy(update={"provider_mode": "real"}))
        if tts_mode == "real" and tts is None:
            tts = get_tts(settings.model_copy(update={"provider_mode": "real"}))
    llm_proxy = _CountingLLM(llm) if llm_mode == "real" and llm is not None else None
    icon_proxy = None  # 설명형 아이콘 고르기 (허용 목록이 들어가 입력 상한이 큰 별도 provider. 주입한 llm 이 있으면 그것)
    if explainer and llm_proxy is not None:
        # 입력 상한이 있는 진짜 provider(ClaudeLLM)는 상한만 넓힌 것을 새로 만들고, 상한이 없는 주입 provider(테스트)는 그대로 쓴다
        has_limit = getattr(llm, "max_input_chars", None) is not None
        icon_proxy = _CountingLLM(get_llm(icon_settings(settings.model_copy(update={"provider_mode": "real"}))) if has_limit else llm)
    if tts is None:
        from providers.tts.mock import MockTTS

        tts = MockTTS()
    tts_proxy = _CountingTTS(tts)

    out_dir.mkdir(parents=True, exist_ok=True)
    if status_path.exists():
        status = _Status(status_path, _read_json(status_path))
        for s in STAGES:  # 이전 실행이 중간에 죽어 running 으로 남은 단계는 다시 돌릴 것이므로 pending 으로
            if status.stage(s)["state"] == "running":
                status.stage(s)["state"] = "pending"
        status.save()
    else:
        status = _Status.new(status_path, input_sha, pptx_path.name)
    dirs = {s: out_dir / d for s, d in STAGE_DIRS.items()}
    if new_glossary is not None:  # 이 영상 용어집을 결과 폴더에 둔다 (--glossary 없이 다시 돌려도, 장면을 고쳐도 같은 읽는 법)
        (out_dir / GLOSSARY_FILE).write_text(
            json.dumps(glossary_json(new_glossary), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")  # fmt: skip
    try:
        lexicon = job_lexicon(out_dir)  # 용어집이 없으면 None (공통 사전만, 예전과 같다)
        display = job_display(out_dir)  # 나만의 용어 사전의 표시 글자 (없으면 {}: 대본을 건드리지 않는다)
    except PronunciationError as e:
        raise DeckParamError("bad_glossary", f"결과 폴더의 {GLOSSARY_FILE}: {e}") from None

    keys = {"import": _key(input_sha)}
    keys["scenes"] = (
        _key(keys["import"], "rules", "explainer", *([f"lv{LAYOUT_VERSION_PPT}"] if LAYOUT_VERSION_PPT >= 2 else []))
        if explainer
        else _key(keys["import"], "rules")
    )
    keys["script"] = _key(keys["scenes"], llm_mode, model if llm_mode == "real" else "", allow_length_warning,
                         *([json.dumps(display, sort_keys=True, ensure_ascii=False)] if display else []))  # 표시 글자가 있을 때만 키에 더한다 (없으면 예전과 같다)
    keys["lecture"] = _key(keys["script"], tts_mode, voice if tts_mode == "real" else "",
                           *([fp] if (fp := tts_fingerprint(get_settings(), tts_mode)) else []))  # 목소리 설정이 기본이면 키가 예전과 같다
    if subtitles != "off":  # 자막을 켜면 강의 단계만 다시 (음성·클립은 캐시). 끄면 키가 예전과 같다
        keys["lecture"] = _key(keys["lecture"], "subtitles", subtitles)
    if lexicon is not None:  # 용어집이 바뀌면 강의 단계를 다시 (그 단어가 든 씬만 음성 글자가 바뀌어 새로 만든다). 없으면 키가 예전과 같다
        keys["lecture"] = _key(keys["lecture"], "lexicon", lexicon.digest())
    outputs = {
        "import": lambda: (dirs["import"] / "slides.json").is_file(),
        "scenes": lambda: (dirs["scenes"] / "scenes_input.json").is_file() and (dirs["scenes"] / "plan.json").is_file(),
        "script": lambda: (dirs["script"] / "scenes.json").is_file() and (dirs["script"] / "result.json").is_file(),
        "lecture": lambda: (dirs["lecture"] / "lectures.json").is_file(),
    }
    reused: list[str] = []
    summaries: dict[str, dict] = {}

    def stage_fail(stage: str, e: BaseException) -> None:
        code = _error_id(e)
        status.update(stage, state="failed", finished_at=_now(), error=code)
        emit(stage, "failed", {"error": code})

    def run_stage(stage: str, work: Callable[[], dict], read_back: Callable[[], dict]) -> dict:
        """재사용할 수 있으면 읽어 오고, 아니면 work() 를 돌린다. 둘 다 요약 dict(scene_count, warning_count 포함)를 돌려준다."""
        rec = status.stage(stage)
        if rec["state"] == "done" and rec["inputs_key"] == keys[stage] and outputs[stage]():
            info = read_back()
            status.update(stage, reused=True)
            reused.append(stage)
            emit(stage, "done", {**_progress_info(info), "reused": True})
            return info
        if stage != "lecture" and dirs[stage].is_dir() and not dirs[stage].is_symlink():
            reset_stage_dir(dirs[stage])  # 이 도구가 만든 단계 폴더 (실패 기록 errors_<n>.json 만 남긴다). lecture 는 TTS/렌더 캐시가 있어 지우지 않는다
        status.update(stage, state="running", started_at=_now(), finished_at=None, scene_count=None,
                      warning_count=None, error=None, inputs_key=keys[stage], reused=False)  # fmt: skip
        emit(stage, "running", {})
        try:
            info = work()
        except BaseException as e:
            stage_fail(stage, e)
            raise
        status.update(stage, state="done", finished_at=_now(), **_progress_info(info))
        emit(stage, "done", {**_progress_info(info), "reused": False})
        return info

    def _progress_info(info: dict) -> dict:
        return {"scene_count": info.get("scene_count"), "warning_count": info.get("warning_count")}

    quiet = lambda _msg: None  # noqa: E731  (단계 함수의 안내 출력은 이 도구가 요약해서 보여 준다)

    # --- 4) 1~2단계: 무료(로컬, 규칙 기반)
    def do_import() -> dict:
        slides = _read_json(import_pptx(pptx_path, dirs["import"]))
        return {"scene_count": None, "warning_count": 0, "slides": len(slides["slides"])}

    summaries["import"] = run_stage(
        "import", do_import, lambda: {"scene_count": None, "warning_count": 0, "slides": len(_read_json(dirs["import"] / "slides.json")["slides"])}
    )  # fmt: skip

    def do_scenes() -> dict:
        plan = run_slides_to_scenes(dirs["import"] / "slides.json", dirs["scenes"], llm=None, model_label="mock", max_calls=None, say=quiet,
                                    style=style)  # fmt: skip
        return summarize_scenes(plan, _read_json(dirs["scenes"] / "scenes_input.json")["scenes"])

    def read_scenes() -> dict:
        return summarize_scenes(_read_json(dirs["scenes"] / "plan.json"), _read_json(dirs["scenes"] / "scenes_input.json")["scenes"])

    summaries["scenes"] = run_stage("scenes", do_scenes, read_scenes)
    scenes_in = _read_json(dirs["scenes"] / "scenes_input.json")["scenes"]

    # --- 5) 예상 호출. dry-run 은 여기서 끝 (외부 호출 0회, 대본·음성·렌더 안 함)
    est = build_estimate(
        scenes_in, llm_mode=llm_mode, tts_mode=tts_mode, model=model, voice=voice, settings=settings,
        max_scenes=max_scenes, max_chars=max_chars, max_lectures=max_lectures, icon_calls=1 if explainer else None,
    )  # fmt: skip
    if dry_run:
        say(f"슬라이드 {summaries['scenes']['slide_count']}장 → 씬 {len(scenes_in)}개 (건너뜀 {summaries['scenes']['skipped_slides']}장)")
        if not explainer:
            for i, sc in enumerate(scenes_in, 1):
                say(f"  {i:2d}. {sc['template']:<14} 섹션 {sc['section']}  목표 {sc['target_chars']}자")
            for line in format_estimate(est, for_confirm=False):
                say(line)
            return {"dry_run": True, "scenes": [{"template": sc["template"], "section": sc["section"],
                    "target_chars": sc["target_chars"]} for sc in scenes_in], "estimate": est}  # fmt: skip
        rows = explainer_rows(_read_json(dirs["scenes"] / "plan.json"), scenes_in)
        for i, (sc, r) in enumerate(zip(scenes_in, rows, strict=True), 1):
            note = f"  남음: {','.join(r['rejects'])}" if r["rejects"] and sc["template"] == r["from"] else ""
            icons = f"  아이콘 {r['icons']}" if r["icons"] is not None else ""
            say(f"  {i:2d}. {sc['template']:<15} <- {r['from']:<14} 섹션 {sc['section']}  목표 {sc['target_chars']}자{icons}{note}")
        ex = _read_json(dirs["scenes"] / "plan.json")["summary"]["explainer"]
        say(f"설명형 {ex['explainer_scenes']}씬, classic 으로 남은 씬 {ex['classic_scenes']}개"
            + (f" ({', '.join(f'{k} {v}' for k, v in ex['classic_reasons'].items())})" if ex["classic_reasons"] else ""))
        if llm_mode == "real":
            say("  (아이콘은 지금 규칙 결과. real 실행이면 확인 뒤 Claude 한 번 호출로 다시 고른다)")
        for line in format_estimate(est, for_confirm=False):
            say(line)
        return {"dry_run": True, "style": style, "scenes": [{"template": sc["template"], "from": r["from"], "section": sc["section"],
                "target_chars": sc["target_chars"], "icons": r["icons"], "rejects": r["rejects"]} for sc, r in zip(scenes_in, rows, strict=True)],
                "explainer": ex, "estimate": est}  # fmt: skip

    def refuse(code: str, message: str) -> DeckError:
        err = DeckAborted(code, message) if code in ("user_aborted", "confirm_required") else DeckError(code, message)
        stage_fail("script", err)
        return err

    # --- 6) 상한 (real 일 때). 넘으면 호출 전에 종료
    messages = {
        "max_scenes_exceeded": f"씬 {est['scenes']}개가 상한 {max_scenes}개를 넘어 호출하지 않았습니다 (--max-scenes)",
        "max_chars_exceeded": f"ElevenLabs 예상 {est['tts']['estimated_chars']:,}자가 상한 {max_chars:,}자를 넘어 호출하지 않았습니다 (--max-chars)",
        "max_lectures_exceeded": f"예상 강의 {est['lectures_predicted']}개가 상한 {max_lectures}개를 넘어 호출하지 않았습니다 (--max-lectures)",
    }
    for code in est["exceeded"]:
        raise refuse(code, messages[code])

    # --- 7) real 확인 (--yes 가 없으면 묻는다. 거절·비대화형이면 호출 0회로 종료)
    if llm_mode == "real" or tts_mode == "real":
        for line in format_estimate(est, for_confirm=True):
            say(line)
        say(f"⚠ {COPYRIGHT_NOTICE}")
        if not yes:
            try:
                ok = (confirm or cli_confirm)(est)
            except ConfirmUnavailable:
                raise refuse("confirm_required", "비대화형이라 확인할 수 없습니다. 실행하려면 --yes 를 붙이세요 (호출 0회)") from None
            if not ok:
                raise refuse("user_aborted", "사용자가 중단했습니다 (호출 0회)")

    # --- 8) 3단계: 대본
    def do_script() -> dict:
        if icon_proxy is not None:  # 설명형 + real: 확인을 받은 뒤 아이콘을 덱 하나에 한 번 호출로 고른다 (2단계 파일을 고침)
            relabel_icons_with_llm(dirs["scenes"], icon_proxy, say)
        res = run_script_gen(
            dirs["scenes"] / "scenes_input.json", dirs["script"],
            llm=llm_proxy if llm_mode == "real" else None, model_label=model if llm_mode == "real" else "mock",
            max_scenes=(max_scenes or None) if llm_mode == "real" else None, say=say, allow_length_warning=allow_length_warning,
        )  # fmt: skip
        if apply_display_terms(dirs["script"], dirs["scenes"] / "scenes_input.json", display):  # 용어 사전의 표시 글자 (비었으면 아무것도 안 한다)
            res = _read_json(dirs["script"] / "result.json")
        return {**summarize_script(res), "warning_count": script_warning_count(res)}

    def read_script() -> dict:
        res = _read_json(dirs["script"] / "result.json")
        return {**summarize_script(res), "warning_count": script_warning_count(res)}

    summaries["script"] = run_stage("script", do_script, read_script)
    script_scenes = _read_json(dirs["script"] / "scenes.json")["scenes"]

    # --- 9) 4단계: 음성 + 렌더 + 강의 조립
    rendered = {"n": 0}

    def progress_render(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
        render(props_path, public_dir, out_mp4)
        rendered["n"] += 1
        emit("lecture", "running", lecture_progress(script_scenes, rendered["n"]))

    progress_render.supports = getattr(render, "supports", None)  # 렌더러가 지원 템플릿을 선언했으면 그대로 전달

    def do_lecture() -> dict:
        res = run_lecture(
            dirs["script"] / "scenes.json", dirs["lecture"], tts_mode=tts_mode, voice_id=voice if tts_mode == "real" else None,
            tts=tts_proxy, render=progress_render, probe=probe, concat=concat,
            **({"subtitles": subtitles} if subtitles != "off" else {}),
            **({"lexicon": lexicon} if lexicon is not None else {}),
        )  # fmt: skip
        summary, lectures = summarize_lecture(res, script_scenes)
        return {**summary, "scene_count": len(script_scenes), "lectures": lectures}

    def read_lecture() -> dict:
        summary, lectures = summarize_lecture(_read_json(dirs["lecture"] / "lectures.json"), script_scenes)
        return {**summary, "scene_count": len(script_scenes), "lectures": lectures}

    summaries["lecture"] = run_stage("lecture", do_lecture, read_lecture)

    # --- 10) deck_result.json
    sc, lec = summaries["scenes"], summaries["lecture"]
    result = {
        "version": RESULT_VERSION,
        "input": {"name": pptx_path.name, "sha256": input_sha},
        "stages": {
            "import": {"slide_count": summaries["import"]["slides"]},
            "scenes": {k: sc[k] for k in ("scene_count", "skipped_slides", "skipped_reasons", "warning_count", "warnings", "templates", "themes")},
            "script": summaries["script"],
            "lecture": {"lecture_count": lec["lecture_count"], "warning_count": lec["warning_count"]},
        },
        "lectures": lec["lectures"],
        "total_duration_sec": lec["total_duration_sec"],
        "models": {"llm": model if llm_mode == "real" else "mock", "tts": tts_mode,
                   "voice_id": voice if tts_mode == "real" else "mock"},  # fmt: skip
        "calls": {
            "llm": _call_info(llm_mode, llm_proxy, icon_proxy),
            "tts": _call_info(tts_mode, tts_proxy),
        },
        "reused_stages": reused,
        "elapsed_sec": round(time.monotonic() - started, 1),
    }
    _write_json_atomic(out_dir / "deck_result.json", result)
    try:  # 원본 슬라이드 ↔ 강의 시각. 영상 결과와 별개라 실패해도 중단하지 않는다
        write_timeline(out_dir, pptx_path.name)
    except (OSError, ValueError, KeyError) as e:
        say(f"경고: 슬라이드 시간표(slide_timeline.json)를 만들지 못했습니다 ({type(e).__name__})")
    return result


def explainer_rows(plan: dict, scenes: list[dict]) -> list[dict]:
    """설명형 plan.json 에서 씬마다 {from, rejects, icons} (코드와 아이콘 이름만)."""
    rows: list[dict] = [{"from": sc["template"], "rejects": [], "icons": None} for sc in scenes]
    for entry in plan["slides"]:
        for j, i in enumerate(entry.get("scene_indexes", [])):
            rows[i] = {"from": entry["explainer_from"][j], "rejects": entry["explainer_rejects"][j], "icons": entry["icons"][j]}
    return rows


def _call_info(mode: str, proxy: _Counting | None, *more: _Counting | None) -> dict:
    proxies = [p for p in (proxy, *more) if p]
    requests = sum(p.requests for p in proxies)
    hits = sum(p.cache_hits for p in proxies)
    return {"mode": mode, "requests": requests, "cache_hits": hits, "external_calls": requests - hits if mode == "real" else 0}


# ---------------------------------------------------------------- 터미널 요약


def format_result(result: dict, out_dir: Path) -> list[str]:
    st, models, calls = result["stages"], result["models"], result["calls"]
    lines = [
        "",
        f"=== deck_to_video 결과: {result['input']['name']} ===",
        f"슬라이드 {st['import']['slide_count']}장 → 씬 {st['scenes']['scene_count']}개 (건너뜀 {st['scenes']['skipped_slides']}장"
        + (f": {', '.join(f'{k} {v}' for k, v in st['scenes']['skipped_reasons'].items())}" if st["scenes"]["skipped_reasons"] else "")
        + ")",
        "템플릿: " + ", ".join(f"{k} {v}" for k, v in st["scenes"]["templates"].items()),
        "테마: " + ", ".join(f"{k} {v}" for k, v in st["scenes"]["themes"].items()),
        f"변환 경고 {st['scenes']['warning_count']}개" + (": " + ", ".join(f"{k} {v}" for k, v in st["scenes"]["warnings"].items()) if st["scenes"]["warnings"] else ""),
        f"대본 길이 경고로 통과한 씬: {st['script']['length_warning_scenes']}개",
        f"강의 {len(result['lectures'])}개, 총 {result['total_duration_sec']}초, 강의 경고 {st['lecture']['warning_count']}개",
    ]  # fmt: skip
    for lec in result["lectures"]:
        lines.append(f"  - {Path(out_dir) / lec['file']}  {lec['duration_sec']}초, 씬 {len(lec['scenes'])}개, 섹션 {lec['sections']}")
    lines += [
        f"모델 {models['llm']}, 음성 {models['tts']} (보이스 {models['voice_id']})",
        f"호출: Claude {calls['llm']['requests']}회(캐시 {calls['llm']['cache_hits']}), 음성 {calls['tts']['requests']}회(캐시 {calls['tts']['cache_hits']}), 실제 외부 호출 {calls['llm']['external_calls'] + calls['tts']['external_calls']}회",
        (f"재사용한 단계: {', '.join(result['reused_stages'])}" if result["reused_stages"] else "재사용한 단계 없음") + f", 소요 {result['elapsed_sec']}초",
        f"결과 파일: {Path(out_dir) / 'deck_result.json'}",
    ]  # fmt: skip
    if (Path(out_dir) / "slide_timeline.json").is_file():
        lines.append(f"슬라이드 시간표: {Path(out_dir) / 'slide_timeline.json'}")
    return lines


def _scrub(text: str, settings: DeckSettings | None) -> str:
    """오류 문장에 키 값이 섞여 있으면 가린다 (기존 예외는 키를 넣지 않지만 한 번 더)."""
    for secret in (settings.anthropic_api_key, settings.elevenlabs_api_key) if settings else ():
        if secret and secret.get_secret_value():
            text = text.replace(secret.get_secret_value(), "***")
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.deck_to_video", description="PPTX 하나 -> 강의 영상 (기본 전부 mock, 무료)")
    ap.add_argument("pptx", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 Claude API 호출(비용)")
    ap.add_argument("--tts", choices=["mock", "real"], default="mock", help="real 은 ElevenLabs 호출(크레딧). --voice 필수")
    ap.add_argument("--voice", help="보이스 ID (--tts real 에 필수, 없으면 ELEVENLABS_DEFAULT_VOICE_ID)")
    ap.add_argument("--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help=f"real 일 때 씬 수 상한 (기본 {DEFAULT_MAX_SCENES})")
    ap.add_argument("--max-lectures", type=int, help="예상 강의 수 상한 (real 일 때, 글자 수 기준 근사)")
    ap.add_argument("--max-chars", type=int, help=f"real TTS 일 때 ElevenLabs 예상 글자 수 상한 (기본 {DEFAULT_MAX_CHARS})")
    ap.add_argument("--allow-length-warning", action="store_true", help="분량·문장 길이 위반만 남은 씬을 경고로 통과 (script_gen 에 그대로 전달)")
    ap.add_argument("--yes", action="store_true", help="real 확인 프롬프트를 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--dry-run", action="store_true", help="1~2단계만 돌려 씬 목록과 예상 호출을 보여 줌 (외부 호출 0회)")
    ap.add_argument("--style", choices=STYLES, default="classic", help="explainer 는 설명형 템플릿으로 (기본 classic)")
    ap.add_argument("--subtitles", choices=SUBTITLE_MODES, default="off",
                    help="file: 강의마다 SRT·VTT 자막 파일, burn: 파일 + 화면 자막 (기본 off)")  # fmt: skip
    ap.add_argument("--glossary", type=Path,
                    help='이 영상 용어집 JSON ({"words": {"ElevenLabs": "일레븐랩스"}}). 공통 발음 사전보다 우선, 결과 폴더에 보관')  # fmt: skip
    args = ap.parse_args(argv)
    args.voice = resolve_voice(args.voice)
    settings = DeckSettings()
    try:
        result = run_deck_to_video(
            args.pptx, args.out, llm_mode=args.llm, tts_mode=args.tts, voice=args.voice, max_scenes=args.max_scenes,
            max_lectures=args.max_lectures, max_chars=args.max_chars, allow_length_warning=args.allow_length_warning,
            yes=args.yes, dry_run=args.dry_run, settings=settings, style=args.style,
            subtitles=args.subtitles, glossary=args.glossary,
        )  # fmt: skip
    except DeckAborted as e:
        print(f"중단: {_scrub(str(e), settings)}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001  (모든 실패는 종료 코드 1, 메시지는 알려진 예외만)
        if isinstance(e.__cause__, LLMError):  # 기존 script_gen 과 같이 원인을 먼저 보여 준다
            print(f"error: {_scrub(str(e.__cause__), settings)}", file=sys.stderr)
        if isinstance(e, (*SAFE_MESSAGE_TYPES, DeckError)):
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
