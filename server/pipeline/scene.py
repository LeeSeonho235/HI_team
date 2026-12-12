"""씬 1개 -> 클립: python -m pipeline.scene <input.json> --out <dir>

입력(title, bullets 0~4개(템플릿별 범위), template?, label?(문자열, section_title 에서 표시), theme?(팔레트 ID, PALETTE_IDS 중 하나), image?({"path": JSON 기준 상대경로}), script, voice_id,
설명형이면 hub·columns·cells·badge·tone·icons·marks·tones·slideIn·slideOut 중 그 템플릿의 것) -> TTS(--tts mock|real, 기본 mock) -> 큐 계산 -> Remotion 렌더.
출력: <out>/clip.mp4, props.json, result.json, timing.json(원래 글자별 음성 시각, 자막용) (+ 렌더용 public/ 디렉터리: audio/, fonts/, images/img_<sha8>.<ext>)
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from core.config import get_settings, resolve_voice
from core.proc import run_limited
from media.cues import CueMarkerError, ParsedScript, compute_cues, parse_markers
from media.explainer import check_explainer, describe_warning, foreign_keys, is_explainer
from media.images import ImageRefError, check_ref, resolve_in, sha8, sniff
from media.placement import PlacementError, check_placement, scene_placement
from media import v4_shape
from media.speech import Lexicon, Speech, timing_record, to_speech
from media.speech import clean_char_times
from media.subtitles import scene_subtitles
from media.subtitles import SubtitleStyleError, scene_subtitle, subtitle_max_line, subtitle_render_style
from media.templates import (
    DEFAULT_TEMPLATE,
    EXPLAINER_DEFAULT_THEME,
    LAYOUT_VERSIONS,
    MAX_LABEL_CHARS,
    PALETTE_IDS,
    RENDERABLE,
    TEMPLATES,
    check_regions,
    check_shape,
)
from providers.base import CharTimestamp, TTSProvider
from providers.factory import get_tts
from providers.tts.elevenlabs import DEFAULT_MODEL, TTSError
from providers.tts.mock import MockTTS
from providers.tts.voice_config import tts_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDERER_DIR = REPO_ROOT / "renderer"
COMPOSITION_ID = "Scene"  # template 으로 레이아웃을 고르는 컴포지션 (기존 TitleBullets 컴포지션도 renderer 에 남아 있다)
# 오디오는 public/audio/scene.<wav|mp3> (renderer 의 staticFile 규칙, 확장자는 audio_ext 로 결정)
CONTEXT_CHARS = 5  # 큐 어긋남 진단에 남기는 앞뒤 글자 수
# 한계: 글자 수가 같으면서 내용이 다른 경우(타임스탬프의 글자 != clean_text)는 감지하지 못한다.
PADDING_SEC = 0.8
DEFAULT_RENDER_CONCURRENCY = 2  # RENDER_CONCURRENCY 가 없을 때 (코어가 더 적으면 코어 수)


class SceneInputError(ValueError):
    """입력 JSON이 규칙에 맞지 않음."""


class RenderError(RuntimeError):
    """렌더러 실행 실패 (원문 출력 포함)."""


Renderer = Callable[[Path, Path, Path], None]  # (props_path, public_dir, out_mp4)


def validate_input(data: dict) -> None:
    if not isinstance(data, dict):
        raise SceneInputError("입력은 JSON 객체여야 합니다")
    for key in ("title", "script"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise SceneInputError(f"'{key}' 는 비어 있지 않은 문자열이어야 합니다")
    template = data.get("template", DEFAULT_TEMPLATE)
    if template not in TEMPLATES:
        raise SceneInputError(f"template 은 {'|'.join(TEMPLATES)} 중 하나여야 합니다 (현재: {template!r})")
    # 렌더러가 그 템플릿을 구현했는지는 여기서 보지 않는다 (검증은 통과, 렌더 직전에 check_renderable 이 거른다)
    image = data.get("image")
    if image is not None:
        try:
            check_ref(image)
        except ImageRefError as e:
            raise SceneInputError(str(e)) from None
    label = data.get("label")
    if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > MAX_LABEL_CHARS):
        raise SceneInputError(f"'label' 은 비어 있지 않은 {MAX_LABEL_CHARS}자 이내 문자열이어야 합니다")
    lv = data.get("layout_version")
    if lv is not None and (type(lv) is not int or lv not in LAYOUT_VERSIONS):
        raise SceneInputError(f"'layout_version' 은 {'|'.join(map(str, LAYOUT_VERSIONS))} 중 하나여야 합니다 (현재: {lv!r})")
    theme = data.get("theme")
    if theme is not None and (not isinstance(theme, str) or theme not in PALETTE_IDS):
        raise SceneInputError(f"'theme' 은 {'|'.join(PALETTE_IDS)} 중 하나여야 합니다 (색 문자열은 받지 않습니다)")
    bullets = data.get("bullets")
    if not isinstance(bullets, list):
        raise SceneInputError(f"bullets 는 목록이어야 합니다 (현재: {type(bullets).__name__})")
    shape_error = check_shape(template, len(bullets), image is not None)
    if shape_error:
        raise SceneInputError(shape_error)
    if not all(isinstance(b, str) and b.strip() for b in bullets):
        raise SceneInputError("bullets 의 각 항목은 비어 있지 않은 문자열이어야 합니다")
    if template == "slide_image" and data.get("regions") is not None and (err := check_regions(data["regions"], len(bullets))):
        raise SceneInputError(err)
    if is_explainer(template):  # 설명형: 추가 필드와 줄 수 한도 (media/explainer.py)
        err = check_explainer(template, data).error
        if err:
            raise SceneInputError(err)
    elif foreign_keys(template, data):
        raise SceneInputError(f"{template} 템플릿이 받지 않는 필드: {', '.join(foreign_keys(template, data))}")
    if "placement" in data:  # 화면 배치 (media/placement.py): 틀린 값은 TTS 전에 거른다
        try:
            check_placement(data["placement"], data)
        except PlacementError as e:
            raise SceneInputError(str(e)) from None


def check_renderable(render: object, template: str) -> None:
    """렌더러가 `supports`(지원 템플릿 집합)를 선언했고 그 템플릿이 없으면 RenderError. 선언이 없으면(가짜 렌더러) 통과."""
    supports = getattr(render, "supports", None)
    if supports is not None and template not in supports:
        raise RenderError(f"{template} 템플릿은 아직 렌더러에 구현되지 않았습니다 (구현됨: {', '.join(sorted(supports))})")


def audio_ext(audio: bytes) -> str:
    """바이트 시그니처로 오디오 확장자 결정: wav | mp3."""
    if audio[:4] == b"RIFF":
        return "wav"
    if audio[:3] == b"ID3" or (len(audio) > 1 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0):
        return "mp3"
    raise RenderError("알 수 없는 오디오 형식 (wav, mp3만 지원)")


def prepare_public_dir(public_dir: Path, audio_bytes: bytes, images: tuple[tuple[str, bytes], ...] = ()) -> Path:
    """렌더용 public/ 구성: audio/scene.<wav|mp3> + fonts 링크 + images/(파일명, 바이트). renderer/ 는 건드리지 않는다.

    images/ 는 매번 비우고 다시 쓴다 (이전 실행의 그림이 렌더 캐시 지문에 섞이지 않게).
    """
    (public_dir / "audio").mkdir(parents=True, exist_ok=True)
    if (public_dir / "images").exists():
        shutil.rmtree(public_dir / "images")
    if images:
        (public_dir / "images").mkdir()
        for name, blob in images:
            (public_dir / "images" / name).write_bytes(blob)

    fonts_src = RENDERER_DIR / "public" / "fonts"
    if not fonts_src.is_dir():
        raise RenderError(f"폰트 디렉터리가 없음: {fonts_src}")
    link = public_dir / "fonts"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(fonts_src)
    # 링크 대상이 실제로 열리는지 확인 (깨지면 한글이 다른 글꼴로 렌더됨)
    for name in ("Pretendard-Regular.woff2", "Pretendard-Bold.woff2"):
        f = link / name
        if not f.is_file():
            raise RenderError(f"폰트 파일을 찾을 수 없음: {f} (링크 대상: {fonts_src})")
    (public_dir / f"audio/scene.{audio_ext(audio_bytes)}").write_bytes(audio_bytes)
    return public_dir


def cpu_limit() -> int:
    """Remotion 이 보는 코어 수의 근사: CPU 친화도와 cgroup v2 cpu.max(위로 올라가며 가장 작은 값) 중 작은 쪽.

    Remotion 은 nproc 과 Node os.availableParallelism()(cgroup 할당량 반영) 중 작은 값을 쓰고, 그보다 큰 --concurrency 는 거절한다.
    """
    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    try:
        rel = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1]
    except (OSError, IndexError):
        return max(1, cores)
    d = Path("/sys/fs/cgroup") / rel.lstrip("/")
    root = Path("/sys/fs/cgroup")
    while True:
        try:
            quota, period = (d / "cpu.max").read_text().split()
            if quota != "max":
                cores = min(cores, int(quota) // int(period))
        except (OSError, ValueError):
            pass
        if d == root or root not in d.parents:
            break
        d = d.parent
    return max(1, cores)


def render_concurrency() -> int:
    """Remotion 동시 렌더 작업 수. 환경변수 RENDER_CONCURRENCY(설정 render_concurrency)가 1~cpu_limit() 밖이면 RenderError."""
    cores = cpu_limit()
    n = get_settings().render_concurrency
    if n is None:
        return min(DEFAULT_RENDER_CONCURRENCY, cores)
    if not 1 <= n <= cores:
        raise RenderError(f"RENDER_CONCURRENCY 는 1~{cores} 사이여야 합니다 (현재: {n})")
    return n


def remotion_render(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
    cmd = [
        "npx", "remotion", "render", "src/index.ts", COMPOSITION_ID,
        f"--props={props_path.resolve()}",
        f"--output={out_mp4.resolve()}",
        f"--public-dir={public_dir.resolve()}",
        f"--concurrency={render_concurrency()}",
    ]  # fmt: skip
    s = get_settings()
    # 서버에 이미 있는 브라우저를 쓸 때만 (폐쇄망 설치형). 비우면 예전과 같은 명령이다 (Remotion 이 받아 둔 Chrome Headless Shell)
    if s.render_browser_executable:
        cmd.append(f"--browser-executable={s.render_browser_executable}")
    if s.render_chrome_mode:
        cmd.append(f"--chrome-mode={s.render_chrome_mode}")
    limit = s.render_timeout_sec
    try:
        proc = run_limited(cmd, cwd=RENDERER_DIR, timeout=limit)
    except subprocess.TimeoutExpired:
        raise RenderError(f"렌더가 제한 시간({limit}초)을 넘겨 멈췄어요 (RENDER_TIMEOUT_SEC): {' '.join(cmd)}") from None
    if proc.returncode != 0:
        raise RenderError(
            f"렌더 실패 (exit {proc.returncode}): {' '.join(cmd)}\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        )


remotion_render.supports = RENDERABLE  # 실제 렌더러가 지원하는 템플릿 (templates.RENDERABLE)


def diagnose_mismatch(clean_text: str, stamps: list[CharTimestamp]) -> str | None:
    """타임스탬프 글자 수가 clean_text 와 다를 때만 어긋난 위치와 앞뒤 글자를 돌려준다."""
    if len(stamps) == len(clean_text):
        return None
    ts_text = "".join(s.char for s in stamps)
    i = 0
    n = min(len(clean_text), len(ts_text))
    while i < n and clean_text[i] == ts_text[i]:
        i += 1
    lo, hi = max(0, i - CONTEXT_CHARS), i + CONTEXT_CHARS
    return (
        f"글자 수 불일치(텍스트 {len(clean_text)}, 타임스탬프 {len(ts_text)}), 처음 어긋난 위치 {i}: "
        f"텍스트 {clean_text[lo:hi]!r} / 타임스탬프 {ts_text[lo:hi]!r}"
    )


def render_script(data: dict) -> str:
    """렌더에 쓸 대본: script_gen.normalize_markers 로 보정한 것. 보정할 수 없으면 원래 대본."""
    from pipeline.script_gen import normalize_markers  # script_gen 은 무거워서 씬을 렌더할 때만 가져온다

    try:
        return normalize_markers(data["script"], data)[0]
    except (CueMarkerError, KeyError, TypeError):
        return data["script"]


def speech_request(
    script: str, tts_mode: str, lexicon: Lexicon | None = None, context: tuple[str | None, str | None] = (None, None)
) -> tuple[ParsedScript, Speech, dict]:
    """음성으로 보낼 것: (마커를 뺀 대본, 발음 사전·용어집을 거친 음성 글자, TTS 옵션).
    영상 씬 음성(run_scene)과 대본 수정 미리듣기(api.scene_speak)가 함께 쓴다: 두 음성의 목소리 설정과 읽는 법이 같아야 비교할 수 있다.
    옵션은 real 에서만 (목소리 설정, ELEVENLABS_CONTEXT_CHARS>0 이면 앞뒤 글). mock 은 {}."""
    parsed = parse_markers(script)
    speech = to_speech(parsed, lexicon=lexicon)  # 발음 사전(+용어집)으로 바꾼 음성 글자 (걸리는 단어가 없으면 clean_text 그대로)
    return parsed, speech, tts_settings(get_settings(), *context) if tts_mode == "real" else {}


def run_scene(
    input_path: Path,
    out_dir: Path,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    tts_mode: str = "mock",
    voice_id: str | None = None,
    context: tuple[str | None, str | None] = (None, None),
    subtitles: bool = False,  # 자막을 화면에 그림. pipeline.lecture 는 in.json 의 burnSubtitles 로 켠다
    lexicon: Lexicon | None = None,  # 공통 사전 + 용어집. None 이면 공통 사전만 (예전과 같다)
) -> dict:
    """context: (앞 씬 음성 글자, 뒤 씬 음성 글자). 설정 ELEVENLABS_CONTEXT_CHARS>0 이고 real 일 때만 요청에 들어간다."""
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    validate_input(data)
    template = data.get("template", DEFAULT_TEMPLATE)
    check_renderable(render, template)  # TTS 호출(비용) 전에 렌더러가 못 그리는 템플릿을 거른다
    render_concurrency()  # 렌더 설정 오류도 TTS 전에
    try:
        sub_scale, sub_lift = scene_subtitle(data)  # 자막 크기 퍼센트·위치 px ("subtitle" 키가 없으면 100, 0). 틀린 값은 TTS 전에 거른다
    except SubtitleStyleError as e:
        raise SceneInputError(str(e)) from None
    images: tuple[tuple[str, bytes], ...] = ()
    image_props = None
    if data.get("image") is not None:  # 그림: JSON 기준 상대경로 검증 -> 바이트로 형식·크기 확인 -> public/images/img_<sha8>.<ext>
        try:
            src = resolve_in(Path(input_path).parent, data["image"])
            width, height = sniff(src)
        except ImageRefError as e:
            raise SceneInputError(str(e)) from None
        blob = src.read_bytes()
        name = f"img_{sha8(blob)}{src.suffix}"
        images = ((name, blob),)
        image_props = {"src": f"images/{name}", "width": width, "height": height}
    voice = voice_id or data.get("voice_id", "mock")  # --voice 가 입력 JSON 보다 우선
    if tts_mode == "real" and (not isinstance(voice, str) or voice.strip() in ("", "mock")):
        raise SceneInputError("real 모드에서는 --voice로 실제 보이스 ID를 지정하세요")
    if tts is None:
        if tts_mode == "real":
            tts = get_tts(get_settings().model_copy(update={"provider_mode": "real"}))
        else:
            tts = MockTTS()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 렌더 직전 마커 보정 (저장할 때와 같은 함수): 중복은 첫 것만, no_cue(일부러 뺀 강조)는 강조 없음, 그 밖에 빠진 마커는 넣는다.
    # 마커만 바뀌어 음성 글자·음성 캐시는 그대로다. 모양이 틀린 대본은 그대로 (아래 parse 가 예전처럼 오류를 낸다)
    script = render_script(data)
    # 목소리 설정·앞뒤 글: real 에서 설정을 바꿨을 때만 값이 있다 (기본은 {} 라 요청이 예전과 같다)
    parsed, speech, tts_opts = speech_request(script, tts_mode, lexicon, context)
    tts_result = tts.synthesize(speech.text, voice, tts_opts)  # 마커 제거본만
    cue_result = compute_cues(speech.parsed, tts_result.char_timestamps)  # 마커는 음성 글자 위치로 옮긴 것

    ext = audio_ext(tts_result.audio_bytes)
    audio_rel = f"audio/scene.{ext}"
    if tts_mode == "mock":
        source = "mock"
    elif tts_result.char_timestamps is None or getattr(tts, "last_duration_estimated", False):
        source = "estimated"
    else:
        source = "measured"

    duration = round(tts_result.duration_sec + PADDING_SEC, 3)
    warnings = list(cue_result.warnings)
    if source == "estimated":
        warnings.append("음성 길이가 타임스탬프 없는 추정값이라 영상 끝이 실제 음성과 어긋날 수 있음")
    if tts_result.char_timestamps:
        mismatch = diagnose_mismatch(speech.text, tts_result.char_timestamps)
        if mismatch:
            warnings.append(mismatch)
    cues = []
    for c in cue_result.cues:
        if c["t"] < duration:
            cues.append(c)
        else:
            warnings.append(f"큐 {c['target']} 의 t={c['t']} 가 영상 길이({duration}) 밖이라 제외")

    explainer = check_explainer(template, data) if is_explainer(template) else None
    theme = data.get("theme")
    if explainer is not None:
        warnings += [describe_warning(w) for w in explainer.warnings]
        theme = theme or EXPLAINER_DEFAULT_THEME  # 설명형은 theme 이 없으면 navy
    burn = subtitles or data.get("burnSubtitles") is True  # 자막 (기본 꺼짐: 꺼져 있으면 props·result 가 예전과 바이트까지 같다)
    if burn:
        sub = scene_subtitles(parsed.clean_text, [m.char_index for m in parsed.markers],
                              clean_char_times(speech, parsed.clean_text, tts_result.char_timestamps)[0],
                              tts_result.duration_sec, duration, max_line=subtitle_max_line(sub_scale))  # fmt: skip
        warnings += [f"자막: {w}" for w in sub.warnings]
    props = {
        "template": template,
        "title": data["title"],
        **({"label": data["label"]} if data.get("label") is not None else {}),
        **({"theme": theme} if theme is not None else {}),
        "bullets": data["bullets"],
        **(explainer.fields if explainer is not None else {}),  # hub, columns, cells, badge, tone, icons, marks, tones
        **({"image": image_props} if image_props else {}),
        **({"regions": data["regions"]} if template == "slide_image" and data.get("regions") is not None else {}),
        "audioSrc": audio_rel,
        "durationInSeconds": duration,
        # 장면 전환 (설명형만): 이웃 씬은 pipeline.lecture 가 덱 순서로 정해 넣는다. 씬 하나만 렌더하면 이웃이 없어 false
        **({k: bool(data.get(k, False)) for k in ("slideIn", "slideOut")} if explainer is not None else {}),
        # 배치 버전 (설명형만, 1 이 아닐 때만 키를 넣는다: 키가 없거나 1 이면 props 가 예전과 바이트까지 같다)
        **({"layoutVersion": data["layout_version"]} if (explainer is not None and data.get("layout_version", 1) != 1) or (template == "section_title" and data.get("layout_version") == 4) else {}),
        # v4 모양 (서버가 이웃을 보고 정한 것, media/v4_shape.py): 배치 버전 4 설명형·표지이고 값이 맞을 때만 (틀린 값은 무시: 렌더러가 규칙대로)
        **({"v4Shape": data[v4_shape.FIELD]} if v4_shape.applies(data) and v4_shape.valid(data.get(v4_shape.FIELD)) else {}),
        "cues": cues,
        **({"subtitles": sub.cues} if burn else {}),  # 자막 [{start, end, lines}] (renderer subtitle/Subtitle.tsx)
        **({"subtitleStyle": style} if burn and (style := subtitle_render_style(sub_scale, sub_lift)) else {}),  # 자막 크기·위치 (기본이면 키 없음)
        **({"placement": placed} if (placed := scene_placement(data)) else {}),  # 화면 배치 (기본이면 키 없음: props 가 예전과 바이트까지 같다)
    }
    props_path = out_dir / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result = {
        "clean_text": parsed.clean_text,
        "audio_duration_sec": round(tts_result.duration_sec, 3),
        "duration_sec": duration,
        "cues": cues,
        "warnings": warnings,
        "reason": cue_result.reason,
        "tts_mode": tts_mode,
        "cache_hit": bool(getattr(tts, "last_cached", False)),
        "char_count": len(speech.text),  # ElevenLabs 가 세는 글자 (음성 글자)
        "audio_file": audio_rel,
        **({"image": {"file": image_props["src"], "width": image_props["width"], "height": image_props["height"]}}
           if image_props else {}),
        "audio_duration_source": source,  # measured | estimated | mock
        "note": "글자 수가 같아도 내용이 다른 경우는 감지하지 못한다",
        # 목소리 설정을 바꿨을 때만 기록 (기본이면 키가 없어 예전 result.json 과 같다)
        **({"tts_options": {"voice_id": voice, "model_id": getattr(tts, "model_id", DEFAULT_MODEL), **tts_opts}}
           if tts_opts or (tts_mode == "real" and getattr(tts, "model_id", DEFAULT_MODEL) != DEFAULT_MODEL) else {}),
    }
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    timing = timing_record(speech, parsed.clean_text, tts_result.char_timestamps, source)
    (out_dir / "timing.json").write_text(json.dumps(timing, ensure_ascii=False) + "\n", encoding="utf-8")

    public_dir = prepare_public_dir(out_dir / "public", tts_result.audio_bytes, images)
    render(props_path, public_dir, out_dir / "clip.mp4")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.scene", description="씬 JSON -> clip.mp4")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tts", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--voice", help="보이스 ID (입력 JSON의 voice_id보다 우선). real 모드에서는 필수 (없으면 ELEVENLABS_DEFAULT_VOICE_ID)")
    args = ap.parse_args(argv)
    try:
        result = run_scene(args.input, args.out, tts_mode=args.tts, voice_id=resolve_voice(args.voice))
    except (SceneInputError, RenderError, TTSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'clip.mp4'} ({result['duration_sec']}s, cues={len(result['cues'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
