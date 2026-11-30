"""씬 여러 개 -> 강의 mp4: python -m pipeline.lecture <input.json> --out <dir>

입력 {"scenes": [{section, title, bullets, script, voice_id}, ...]} -> 씬별 run_scene 렌더
(설명형 씬은 렌더 전에 덱 순서로 slideIn·slideOut 을 정해 in.json 에 넣는다: slide_flags)
-> 상한 길이 안에서 section 단위로 묶기 -> lecture_N.mp4 (concat, 가능하면 -c copy) + lectures.json

묶는 규칙 (늘리지 않는다):
- 기본은 강의 길이 상한이 없다 (max=None): 전체를 강의 1개로 만든다. 아래 규칙은 --max-seconds 를 줬을 때만 쓴다.
- max 는 강의 길이의 '상한'이다. 전체가 상한 이하면 짧은 채로 강의 1개. 하한은 없다.
- section(입력 순서상 연속된 같은 값)은 쪼개지 않는 덩어리다. 한 section이 max 보다 길 때만 씬 경계에서 나눈다.
- 한 강의에는 section 여러 개를 합친 길이가 max 이하일 때만 같이 담는다. 씬 중간에서는 자르지 않고 순서를 유지한다.
- 마지막 강의가 min 보다 짧으면: (1) 앞 강의의 section 을 통째로 옮겨 균형 (앞 강의도 min 이상, 합쳐진 쪽은 max 이하)
  -> (2) 앞 강의에 합치기 (합친 길이 <= max 의 125%) -> (3) 그대로 둔다.

CLI 안전장치: --dry-run 은 씬별 음성 글자 수(발음 사전 적용 후)와 캐시 적중만 보여 주고 끝 (외부 호출 0회, 파일 안 씀).
--tts real 은 같은 표를 보여 준 뒤 확인을 받는다 (--yes 없이 비대화형이면 종료 코드 2, 호출 0회).
새로 부를 글자 수(캐시 미스 합계)가 --max-chars 를 넘으면 호출 전에 종료 코드 2.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from core.config import get_settings, resolve_voice
from core.proc import run_limited
from media.cues import CueMarkerError, parse_markers
from media.explainer import is_explainer
from media.images import ImageRefError, copy_into, resolve_in
from media.speech import Lexicon, PronunciationError, build_lexicon, load_glossary, to_speech
from media.subtitles import SUBTITLE_MODES, lecture_cues, scene_subtitles, to_srt, to_vtt
from media.templates import DEFAULT_TEMPLATE
from providers.base import TTSProvider
from providers.tts.elevenlabs import TTSError, is_cached
from providers.tts.voice_config import tts_settings

from pipeline.scene import (
    RENDERER_DIR,
    Renderer,
    RenderError,
    SceneInputError,
    check_renderable,
    remotion_render,
    run_scene,
    validate_input,
)

DEFAULT_MAX_SECONDS: float | None = None  # 강의 길이 상한 없음 = 전체를 강의 1개로 (예전 기본 240초)
DEFAULT_MIN_SECONDS = 45.0  # max 를 줬을 때만 쓴다
MERGE_LIMIT_RATIO = 1.25
EPS = 1e-6
SYNC_TOLERANCE_SEC = 0.1  # 이어 붙인 결과의 영상/오디오 길이 허용 차이
DEFAULT_MAX_CHARS = 2500  # real TTS 일 때 새로 부를 ElevenLabs 글자 수 상한 (deck_to_video 와 같은 값, 테스트가 확인)


class LectureParamError(ValueError):
    """--max-seconds / --min-seconds 가 규칙에 맞지 않음."""


class ConcatError(RuntimeError):
    """ffmpeg / ffprobe 실행 실패 (원문 출력 포함)."""


class LectureAborted(RuntimeError):
    """real 실행 전 안전장치로 멈춤 (호출 0회). CLI 종료 코드 2."""


# ---------------------------------------------------------------- 묶기 (순수 함수)


def check_params(max_s: float | None, min_s: float) -> None:
    if max_s is None:  # 상한 없음: min 은 쓰지 않는다
        return
    if max_s <= 0:
        raise LectureParamError(f"max-seconds 는 0보다 커야 합니다 (현재: {max_s})")
    if min_s < 0:
        raise LectureParamError(f"min-seconds 는 0 이상이어야 합니다 (현재: {min_s})")
    if min_s >= max_s:
        raise LectureParamError(f"min-seconds({min_s}) 는 max-seconds({max_s}) 보다 작아야 합니다")


def _dur(chunks: list[dict]) -> float:
    return sum(c["dur"] for c in chunks)


def _ids(chunks: list[dict]) -> list[int]:
    return [i for c in chunks for i in c["idxs"]]


def plan_lectures(scenes: list[dict], max_s: float | None, min_s: float) -> dict:
    """scenes: [{"section": str, "duration": float}] (입력 순서). max_s=None 이면 상한 없이 강의 1개.

    반환: {"lectures": [{"scenes": [0-based 인덱스], "sections": [...], "duration": float, "warnings": [...]}],
           "rules": [{"rule": ..., ...}], "warnings": [...]}
    """
    check_params(max_s, min_s)
    rules: list[dict] = []
    warnings: list[str] = []
    if not scenes:
        return {"lectures": [], "rules": rules, "warnings": warnings}
    if max_s is None:
        sections: list[str] = []
        for s in scenes:
            if s["section"] not in sections:
                sections.append(s["section"])
        rules.append({"rule": "single_lecture", "reason": "강의 길이 상한이 없어 전체를 강의 1개로"})
        return {"lectures": [{"scenes": list(range(len(scenes))), "sections": sections,
                              "duration": round(sum(s["duration"] for s in scenes), 3), "warnings": []}],
                "rules": rules, "warnings": warnings}  # fmt: skip

    # 1) section 덩어리 (입력 순서상 연속된 같은 section)
    runs: list[dict] = []
    for i, s in enumerate(scenes):
        if runs and runs[-1]["section"] == s["section"]:
            runs[-1]["idxs"].append(i)
        else:
            runs.append({"section": s["section"], "idxs": [i]})

    chunks: list[dict] = []  # {section, idxs, dur, piece}
    split_sections: list[dict] = []
    for run in runs:
        total = sum(scenes[i]["duration"] for i in run["idxs"])
        if total <= max_s + EPS:
            chunks.append({"section": run["section"], "idxs": run["idxs"], "dur": total, "piece": False})
            continue
        # section 이 max 보다 길 때만 씬 경계로 나눈다 (앞에서부터 가능한 만큼)
        pieces: list[list[int]] = []
        cur: list[int] = []
        cur_d = 0.0
        for i in run["idxs"]:
            d = scenes[i]["duration"]
            if cur and cur_d + d > max_s + EPS:
                pieces.append(cur)
                cur, cur_d = [], 0.0
            cur.append(i)
            cur_d += d
        pieces.append(cur)
        for p in pieces:
            chunks.append(
                {"section": run["section"], "idxs": p, "piece": True,
                 "dur": sum(scenes[i]["duration"] for i in p)}
            )  # fmt: skip
        rules.append(
            {"rule": "section_split", "section": run["section"], "pieces": len(pieces),
             "reason": f"section 이 max 보다 김 ({round(total, 3)}s > {max_s}s)"}
        )  # fmt: skip
        split_sections.append({"section": run["section"], "total": total})
    for c in chunks:
        if c["dur"] > max_s + EPS and len(c["idxs"]) == 1:
            i = c["idxs"][0]
            rules.append({"rule": "oversize_scene", "scene": i + 1, "duration": round(c["dur"], 3)})
            warnings.append(
                f"씬 {i + 1} 하나({round(c['dur'], 3)}s)가 max({max_s}s)보다 길어 단독 강의로 둠 (씬 중간에서 자르지 않음)"
            )

    # 2) 덩어리를 앞에서부터 상한 안에서 채움
    groups: list[list[dict]] = []
    cur_g: list[dict] = []
    for c in chunks:
        if cur_g and _dur(cur_g) + c["dur"] > max_s + EPS:
            groups.append(cur_g)
            cur_g = []
        cur_g.append(c)
    groups.append(cur_g)
    if len(groups) == 1:
        rules.append({"rule": "single_lecture", "reason": "전체가 max 이하라 강의 1개 (길이를 늘리지 않음)"})
    else:
        rules.append({"rule": "section_packing", "lectures": len(groups)})

    # 3) 마지막 강의가 min 보다 짧을 때
    lecture_warnings: dict[int, list[str]] = {}  # groups 인덱스 -> 경고
    if len(groups) >= 2 and _dur(groups[-1]) < min_s - EPS:
        prev, last = groups[-2], groups[-1]
        done = False
        for k in range(1, len(prev)):  # 앞 강의에 최소 1개 section 은 남긴다
            moved = prev[-k:]
            if any(c["piece"] for c in moved):  # 이미 쪼개진 section 은 더 건드리지 않는다
                break
            rest, new_last = prev[:-k], moved + last
            if _dur(rest) >= min_s - EPS and min_s - EPS <= _dur(new_last) <= max_s + EPS:
                groups[-2], groups[-1] = rest, new_last
                rules.append(
                    {"rule": "balance", "moved_sections": [c["section"] for c in moved],
                     "reason": f"마지막 강의가 min({min_s}s)보다 짧아 section 통째로 옮김"}
                )  # fmt: skip
                done = True
                break
        if not done:
            merged = _dur(prev) + _dur(last)
            if merged <= max_s * MERGE_LIMIT_RATIO + EPS:
                groups[-2] = prev + last
                groups.pop()
                rules.append(
                    {"rule": "merge", "merged_duration": round(merged, 3),
                     "reason": f"마지막 강의가 min({min_s}s)보다 짧아 앞 강의에 합침 (<= max의 125%)"}
                )  # fmt: skip
                if merged > max_s + EPS:
                    msg = f"합쳐진 강의 {len(groups)}가 {round(merged, 3)}s로 max({max_s}s)를 넘음 (허용 한도 {round(max_s * MERGE_LIMIT_RATIO, 3)}s)"
                    lecture_warnings.setdefault(len(groups) - 1, []).append(msg)
                    warnings.append(msg)
            else:
                rules.append(
                    {"rule": "left_short", "duration": round(_dur(last), 3),
                     "reason": "균형(section 통째로)도 합치기(max의 125% 이하)도 불가능해 그대로 둠"}
                )  # fmt: skip
                msg = f"마지막 강의 {len(groups)}가 {round(_dur(last), 3)}s로 min({min_s}s)보다 짧음"
                lecture_warnings.setdefault(len(groups) - 1, []).append(msg)
                warnings.append(msg)

    lectures = []
    for gi, g in enumerate(groups):
        sections: list[str] = []
        for c in g:
            if c["section"] not in sections:
                sections.append(c["section"])
        lectures.append(
            {"scenes": _ids(g), "sections": sections, "duration": round(_dur(g), 3),
             "warnings": lecture_warnings.get(gi, [])}
        )  # fmt: skip

    # section 이 쪼개진 강의가 있으면 이유와 함께 경고
    for s in split_sections:
        where = [n + 1 for n, lec in enumerate(lectures) if s["section"] in lec["sections"]]
        warnings.append(
            f"section '{s['section']}' 이 강의 {where} 로 쪼개짐: section 이 max 보다 김 "
            f"({round(s['total'], 3)}s > {max_s}s)"
        )
    return {"lectures": lectures, "rules": rules, "warnings": warnings}


def slide_flags(templates: list[str]) -> list[dict]:
    """설명형 씬의 장면 전환: 덱(입력) 순서에서 앞 씬이 설명형이면 slideIn, 뒤 씬이 설명형이면 slideOut.

    강의 경계는 보지 않는다 (강의 나누기는 렌더 뒤라서, 경계로 정하면 다시 렌더해야 한다. 규칙 9).
    설명형이 아닌 씬은 빈 dict (props 에 키를 넣지 않는다).
    """
    out = []
    for i, t in enumerate(templates):
        if not is_explainer(t):
            out.append({})
            continue
        prev_ex = i > 0 and is_explainer(templates[i - 1])
        next_ex = i + 1 < len(templates) and is_explainer(templates[i + 1])
        out.append({"slideIn": prev_ex, "slideOut": next_ex})
    return out


def scene_boundaries(durations: list[float], titles: list[str], idxs: list[int]) -> list[dict]:
    """강의 안 씬별 시작/끝 시각 (누적 길이). scene 은 1-based (scenes/NN 폴더와 같은 번호)."""
    out, t = [], 0.0
    for i in idxs:
        out.append({"scene": i + 1, "title": titles[i], "start": round(t, 3), "end": round(t + durations[i], 3)})
        t += durations[i]
    return out


def write_subtitle_files(out_dir: Path, li: int, idxs: list[int], durations: list[float]) -> dict:
    """강의 하나의 lecture_N.srt, lecture_N.vtt. 씬마다 in.json(마커 위치), timing.json(글자별 시각), result.json(길이)을 읽어
    씬 자막을 만들고 씬 시작 시각(scene_boundaries)을 더한다. 다시 렌더하지 않는다(규칙 9). lectures.json 강의 항목에 넣을 dict."""
    parts, warnings = [], []
    for b in scene_boundaries(durations, [""] * len(durations), idxs):
        sdir = out_dir / "scenes" / f"{b['scene']:02d}"
        timing = json.loads((sdir / "timing.json").read_text(encoding="utf-8"))
        res = json.loads((sdir / "result.json").read_text(encoding="utf-8"))
        markers = parse_markers(json.loads((sdir / "in.json").read_text(encoding="utf-8"))["script"]).markers
        sub = scene_subtitles(timing["clean_text"], [m.char_index for m in markers], timing["chars"],
                              res["audio_duration_sec"], res["duration_sec"])  # fmt: skip
        parts.append((b["start"], b["end"], sub.cues))
        warnings += [f"씬 {b['scene']}: 자막: {w}" for w in sub.warnings]
    cues = lecture_cues(parts)
    srt, vtt = f"lecture_{li}.srt", f"lecture_{li}.vtt"
    (out_dir / srt).write_text(to_srt(cues), encoding="utf-8")
    (out_dir / vtt).write_text(to_vtt(cues), encoding="utf-8")
    return {"subtitles": {"srt": srt, "vtt": vtt, "cue_count": len(cues), "warnings": warnings}}


# ---------------------------------------------------------------- ffprobe / ffmpeg


def _remotion(tool: str, args: list[str]) -> subprocess.CompletedProcess:
    cmd = ["npx", "remotion", tool, *args]
    limit = get_settings().concat_timeout_sec
    try:
        proc = run_limited(cmd, cwd=RENDERER_DIR, timeout=limit)
    except subprocess.TimeoutExpired:
        raise ConcatError(f"{tool} 가 제한 시간({limit}초)을 넘겨 멈췄어요 (CONCAT_TIMEOUT_SEC): {' '.join(cmd)}") from None
    if proc.returncode != 0:
        raise ConcatError(
            f"{tool} 실패 (exit {proc.returncode}): {' '.join(cmd)}\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        )
    return proc


def probe_media(path: Path) -> dict:
    """{"video": {codec,width,height,fps,duration}|None, "audio": {codec,sample_rate,channels,duration}|None, "duration"}"""
    proc = _remotion("ffprobe", ["-v", "error", "-of", "json", "-show_streams", "-show_format", str(Path(path).resolve())])
    info = json.loads(proc.stdout)
    fmt_dur = float(info.get("format", {}).get("duration", 0) or 0)
    out: dict = {"video": None, "audio": None, "duration": fmt_dur}
    for s in info.get("streams", []):
        d = float(s.get("duration") or fmt_dur)
        if s.get("codec_type") == "video" and out["video"] is None:
            out["video"] = {"codec": s.get("codec_name"), "width": s.get("width"), "height": s.get("height"),
                            "fps": s.get("r_frame_rate"), "duration": d}  # fmt: skip
        elif s.get("codec_type") == "audio" and out["audio"] is None:
            out["audio"] = {"codec": s.get("codec_name"), "sample_rate": s.get("sample_rate"),
                            "channels": s.get("channels"), "duration": d}  # fmt: skip
    return out


def stream_signature(info: dict) -> tuple:
    v, a = info.get("video") or {}, info.get("audio") or {}
    return (v.get("codec"), v.get("width"), v.get("height"), v.get("fps"),
            a.get("codec"), a.get("sample_rate"), a.get("channels"))  # fmt: skip


Concat = Callable[[list[tuple[Path, float]], Path, Path, bool], None]  # (clips+영상길이, list파일, 출력, 재인코딩)


FASTSTART = ["-movflags", "+faststart"]


def ffmpeg_concat(clips: list[tuple[Path, float]], list_path: Path, out_path: Path, reencode: bool) -> None:
    """concat demuxer. 각 파일의 `duration` 을 영상 길이로 고정해, AAC 패딩(오디오가 영상보다 약 15ms 긴 것)이 쌓이지 않게 한다."""
    lines = []
    for p, d in clips:
        lines.append("file '" + str(Path(p).resolve()).replace("'", "'\\''") + "'")
        lines.append(f"duration {d:.6f}")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    codec = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"] if reencode else ["-c", "copy"]
    # +faststart: moov(재생 위치 색인)를 파일 앞으로 옮겨, 브라우저가 파일 끝을 먼저 받지 않고 바로 탐색할 수 있게 한다 (재인코딩 없이 파일만 다시 쓴다)
    _remotion("ffmpeg", ["-y", "-f", "concat", "-safe", "0", "-i", str(list_path.resolve()), *codec, *FASTSTART,
                         str(Path(out_path).resolve())])  # fmt: skip


# ---------------------------------------------------------------- 렌더 캐시


RENDER_EPOCH_FILE = RENDERER_DIR / "RENDER_EPOCH"  # renderer/src 밖의 한 줄짜리 정수 파일
LEGACY_EPOCH = 1  # 옛 방식(renderer/src 전체 해시) 지문을 맞는 것으로 받아 주는 epoch. 올리면(>1) 옛 지문은 더 받지 않는다


def render_epoch() -> int:
    """렌더러 버전 값. 기존 템플릿의 모습이 바뀌는 PR 에서만 +1 한다 (docs/Architecture.md 7장 체크리스트). 읽을 수 없으면 RenderError."""
    try:
        return int(RENDER_EPOCH_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        raise RenderError(f"렌더러 버전 파일을 읽을 수 없음: {RENDER_EPOCH_FILE}") from None


def _renderer_source_hash() -> str:
    """지문의 렌더러 부분: RENDER_EPOCH 값만 반영한다 (renderer/src 가 바뀌어도 epoch 가 같으면 기존 클립 캐시는 유지)."""
    return hashlib.sha256(f"render-epoch:{render_epoch()}".encode()).hexdigest()


def _legacy_renderer_source_hash() -> str:
    """옛 방식: renderer/src 전체 파일의 해시. 전환(옛 지문 -> 새 지문)에서만 쓴다."""
    h = hashlib.sha256()
    src = RENDERER_DIR / "src"
    if src.is_dir():
        for f in sorted(p for p in src.rglob("*") if p.is_file()):
            h.update(str(f.relative_to(src)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def clip_fingerprint(renderer_hash: str, props_path: Path, public_dir: Path) -> str:
    h = hashlib.sha256(renderer_hash.encode())
    h.update(Path(props_path).read_bytes())
    for f in sorted((Path(public_dir) / "audio").glob("scene.*")):
        h.update(f.read_bytes())
    for f in sorted((Path(public_dir) / "images").glob("*")):  # 그림 바이트 (그림이 없으면 지문이 예전과 같다)
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def fingerprint_matches(out_mp4: Path, props_path: Path, public_dir: Path, renderer_hash: str | None = None,
                        legacy_hash: Callable[[], str] | None = None) -> tuple[bool, str]:
    """(캐시 적중 여부, 새 지문). 저장된 지문이 새 지문이면 적중. epoch 가 LEGACY_EPOCH 이고 저장된 지문이 '지금 renderer/src 기준 옛 방식 지문'이면
    그 클립은 지금 렌더러로 만든 것이라 맞는 것으로 보고 파일을 새 지문으로 고쳐 쓴 뒤 적중으로 본다 (전환)."""
    fp = clip_fingerprint(renderer_hash or _renderer_source_hash(), props_path, public_dir)
    out_mp4 = Path(out_mp4)
    fp_path = out_mp4.with_suffix(".fingerprint")
    if not (out_mp4.is_file() and fp_path.is_file()):
        return False, fp
    stored = fp_path.read_text()
    if stored == fp:
        return True, fp
    if render_epoch() == LEGACY_EPOCH and stored == clip_fingerprint((legacy_hash or _legacy_renderer_source_hash)(), props_path, public_dir):
        fp_path.write_text(fp)
        return True, fp
    return False, fp


def cached_renderer(render: Renderer) -> tuple[Renderer, dict]:
    """props.json + 오디오 + 그림 + 렌더러 버전(RENDER_EPOCH)이 같고 clip.mp4 가 있으면 렌더를 건너뛴다. (래퍼, {out_mp4: 캐시 여부})"""
    hits: dict[Path, bool] = {}
    src_hash = _renderer_source_hash()
    legacy_cache: list[str] = []

    def legacy() -> str:  # 옛 방식 해시는 필요할 때 한 번만 계산한다
        if not legacy_cache:
            legacy_cache.append(_legacy_renderer_source_hash())
        return legacy_cache[0]

    def wrapper(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
        hit, fp = fingerprint_matches(out_mp4, props_path, public_dir, src_hash, legacy)
        fp_path = Path(out_mp4).with_suffix(".fingerprint")
        if hit:
            hits[Path(out_mp4)] = True
            return
        if fp_path.exists():
            fp_path.unlink()  # 렌더 도중 실패하면 낡은 지문이 남지 않게
        render(props_path, public_dir, out_mp4)
        fp_path.write_text(fp)
        hits[Path(out_mp4)] = False

    wrapper.supports = getattr(render, "supports", None)  # 지원 템플릿 선언을 그대로 전달
    return wrapper, hits


# ---------------------------------------------------------------- 실행


def validate_lecture_input(data: dict) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise SceneInputError("입력은 {\"scenes\": [...]} 형식이어야 합니다")
    scenes = data["scenes"]
    if not scenes:
        raise SceneInputError("scenes 가 비어 있습니다 (씬이 1개 이상 필요)")
    for n, s in enumerate(scenes, 1):
        try:
            validate_input(s)
            if not isinstance(s.get("section"), str) or not s["section"].strip():
                raise SceneInputError("'section' 은 비어 있지 않은 문자열이어야 합니다")
        except SceneInputError as e:
            raise SceneInputError(f"씬 {n}: {e}") from e
    return scenes


def neighbor_speech(scenes: list[dict], lexicon: Lexicon | None = None,
                    lexicon_for: Callable[[int], Lexicon | None] | None = None) -> list[tuple[str | None, str | None]]:  # fmt: skip
    """씬마다 (앞 씬 음성 글자, 뒤 씬 음성 글자). 앞뒤 글 전달(ELEVENLABS_CONTEXT_CHARS>0)에만 쓴다. lexicon_for: 씬 번호(1부터)마다 다른 표 (없으면 lexicon 하나)."""
    texts = [to_speech(parse_markers(s["script"]), lexicon=lexicon_for(n) if lexicon_for else lexicon).text for n, s in enumerate(scenes, 1)]
    return [(texts[i - 1] if i > 0 else None, texts[i + 1] if i + 1 < len(texts) else None) for i in range(len(texts))]


def run_lecture(
    input_path: Path,
    out_dir: Path,
    max_seconds: float | None = DEFAULT_MAX_SECONDS,
    min_seconds: float = DEFAULT_MIN_SECONDS,
    tts_mode: str = "mock",
    voice_id: str | None = None,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Concat = ffmpeg_concat,
    subtitles: str = "off",  # off | file(강의 SRT·VTT) | burn(파일 + 화면). off 면 결과가 예전과 같다
    lexicon: Lexicon | None = None,  # 공통 사전 + 용어집 (media.speech.build_lexicon). None 이면 공통 사전만
    lexicon_for: Callable[[int], Lexicon | None] | None = None,  # 읽는 법을 일부 씬에만 새로 적용할 때 (읽는 법 수정). 없으면 lexicon 하나 (예전과 같다)
) -> dict:
    check_params(max_seconds, min_seconds)  # 렌더 전에
    if subtitles not in SUBTITLE_MODES:
        raise LectureParamError(f"subtitles 는 {'|'.join(SUBTITLE_MODES)} 중 하나여야 합니다 (현재: {subtitles!r})")
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    scenes = validate_lecture_input(data)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cached_render, hits = cached_renderer(render)

    # 렌더·TTS 전에 한 번에 확인한다: 렌더러가 못 그리는 템플릿, 없는 그림 파일 (중간에 실패해 비용을 쓰지 않게)
    base_dir = Path(input_path).parent
    for n, s in enumerate(scenes, 1):
        try:
            check_renderable(cached_render, s.get("template", DEFAULT_TEMPLATE))
        except RenderError as e:
            raise RenderError(f"씬 {n}: {e}") from None
        if s.get("image") is not None:
            try:
                resolve_in(base_dir, s["image"])
            except ImageRefError as e:
                raise SceneInputError(f"씬 {n}: {e}") from None

    # 1) 씬별 렌더 (캐시: TTS 는 provider 캐시, 클립은 지문)
    flags = slide_flags([s.get("template", DEFAULT_TEMPLATE) for s in scenes])
    neighbors = neighbor_speech(scenes, lexicon, lexicon_for) if tts_mode == "real" and get_settings().elevenlabs_context_chars > 0 else None
    scene_infos: list[dict] = []
    for n, s in enumerate(scenes, 1):
        if flags[n - 1]:  # 설명형: 입력에 있던 값은 덱 순서로 정한 값으로 덮어쓴다
            s = {**s, **flags[n - 1]}
        sdir = out_dir / "scenes" / f"{n:02d}"
        sdir.mkdir(parents=True, exist_ok=True)
        in_path = sdir / "in.json"
        if s.get("image") is not None:  # 그림은 씬 폴더의 media/ 로 복사해 in.json 기준 상대경로로 둔다
            s = {**s, "image": copy_into(base_dir, s["image"], sdir)}
        if subtitles == "burn":  # 화면 자막: 씬 렌더에 전달 (slideIn·slideOut 처럼 in.json 에 넣는다)
            s = {**s, "burnSubtitles": True}
        in_path.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        scene_lex = lexicon_for(n) if lexicon_for else lexicon
        res = run_scene(in_path, sdir, tts=tts, render=cached_render, tts_mode=tts_mode, voice_id=voice_id,
                        **({"context": neighbors[n - 1]} if neighbors else {}),
                        **({"lexicon": scene_lex} if scene_lex is not None else {}))
        clip = sdir / "clip.mp4"
        info = probe(clip)
        vdur = round((info.get("video") or {}).get("duration") or res["duration_sec"], 3)
        scene_infos.append({"n": n, "clip": clip, "probe": info, "duration": vdur, "result": res})
        print(f"scene {n:02d}: {vdur}s tts_cache={res['cache_hit']} render_cache={hits.get(clip)}", flush=True)

    # 2) 묶기
    durations = [si["duration"] for si in scene_infos]
    titles = [s["title"] for s in scenes]
    plan = plan_lectures(
        [{"section": s["section"], "duration": d} for s, d in zip(scenes, durations)], max_seconds, min_seconds
    )
    warnings = list(plan["warnings"])
    for si in scene_infos:
        warnings += [f"씬 {si['n']}: {w}" for w in si["result"]["warnings"]]

    # 3) 이어 붙이기
    lectures_out = []
    for li, lec in enumerate(plan["lectures"], 1):
        idxs = lec["scenes"]
        out_mp4 = out_dir / f"lecture_{li}.mp4"
        clips = [(scene_infos[i]["clip"], durations[i]) for i in idxs]
        sigs = {stream_signature(scene_infos[i]["probe"]) for i in idxs}
        lec_warnings = list(lec["warnings"])
        method = "copy"
        if len(idxs) == 1:
            # 씬 하나도 파일 복사 대신 concat(-c copy + FASTSTART)으로 다시 쓴다: 재인코딩 없이 moov 를 앞에 두어
            # 렌더러 출력이 언제 바뀌어도 바로 탐색되게 (여러 씬과 같은 방식)
            concat(clips, out_dir / f"lecture_{li}.concat.txt", out_mp4, False)
            method = "single_copy"
        else:
            reencode = len(sigs) > 1
            if reencode:
                method = "reencode"
                msg = f"강의 {li}: 씬 mp4 인코딩 설정이 서로 달라 재인코딩함 ({sorted(map(str, sigs))})"
                lec_warnings.append(msg)
                warnings.append(msg)
            concat(clips, out_dir / f"lecture_{li}.concat.txt", out_mp4, reencode)
        planned = round(sum(durations[i] for i in idxs), 3)
        info = probe(out_mp4)
        v = (info.get("video") or {}).get("duration")
        a = (info.get("audio") or {}).get("duration")
        measured = {"video_sec": v, "audio_sec": a, "planned_sec": planned,
                    "video_minus_planned": None if v is None else round(v - planned, 3),
                    "audio_minus_video": None if v is None or a is None else round(a - v, 3),
                    "has_audio": info.get("audio") is not None}  # fmt: skip
        if info.get("audio") is None:
            lec_warnings.append(f"강의 {li}: 오디오 스트림이 없음")
        if v is not None and abs(v - planned) > SYNC_TOLERANCE_SEC:
            lec_warnings.append(f"강의 {li}: 영상 길이 {v}s 가 씬 합 {planned}s 와 {SYNC_TOLERANCE_SEC}s 넘게 다름")
        if v is not None and a is not None and abs(a - v) > SYNC_TOLERANCE_SEC:
            lec_warnings.append(f"강의 {li}: 오디오 {a}s 와 영상 {v}s 길이가 {SYNC_TOLERANCE_SEC}s 넘게 다름")
        warnings += [w for w in lec_warnings if w not in lec["warnings"]]
        lectures_out.append({
            "file": out_mp4.name,
            "duration_sec": planned,
            "scenes": [{"scene": i + 1, "title": titles[i], "section": scenes[i]["section"],
                        "dir": f"scenes/{i + 1:02d}", "duration_sec": durations[i]} for i in idxs],
            "scene_boundaries": scene_boundaries(durations, titles, idxs),
            "sections": lec["sections"],
            "concat_method": method,
            "measured": measured,
            "warnings": lec_warnings,
            **(write_subtitle_files(out_dir, li, idxs, durations) if subtitles != "off" else {}),
        })  # fmt: skip

    result = {
        "input": str(input_path),
        "tts_mode": tts_mode,
        "params": {"max_seconds": max_seconds, "min_seconds": min_seconds,
                   "merge_limit_seconds": None if max_seconds is None else round(max_seconds * MERGE_LIMIT_RATIO, 3)},  # fmt: skip
        "total_scene_seconds": round(sum(durations), 3),
        "lectures": lectures_out,
        "rules": plan["rules"],
        "warnings": warnings,
    }
    (out_dir / "lectures.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


# ---------------------------------------------------------------- 실행 전 음성 글자 수 (dry-run, real 확인)


def speech_plan(scenes: list[dict], tts_mode: str, voice_id: str | None, lexicon: Lexicon | None = None,
                lexicon_for: Callable[[int], Lexicon | None] | None = None) -> dict:  # fmt: skip
    """씬별 음성 글자 수(ElevenLabs 가 세는 글자)와 캐시 적중. 호출하지 않는다 (키도 필요 없다)."""
    settings = get_settings()
    rows = []
    neighbors = neighbor_speech(scenes, lexicon, lexicon_for) if tts_mode == "real" and settings.elevenlabs_context_chars > 0 else None
    for n, s in enumerate(scenes, 1):
        try:
            parsed = parse_markers(s["script"])
        except CueMarkerError as e:
            raise SceneInputError(f"씬 {n}: {e}") from None
        speech = to_speech(parsed, lexicon=lexicon_for(n) if lexicon_for else lexicon)
        voice = voice_id or s.get("voice_id", "mock")  # run_scene 과 같은 우선순위
        cached = None
        if tts_mode == "real":
            if not isinstance(voice, str) or voice.strip() in ("", "mock"):
                raise SceneInputError("real 모드에서는 --voice로 실제 보이스 ID를 지정하세요")
            cached = is_cached(speech.text, voice, model_id=settings.elevenlabs_model_id,
                               output_format=settings.elevenlabs_output_format,
                               settings=tts_settings(settings, *(neighbors[n - 1] if neighbors else (None, None))))  # fmt: skip
        rows.append({"scene": n, "template": s.get("template", DEFAULT_TEMPLATE), "clean_chars": len(parsed.clean_text),
                     "speech_chars": len(speech.text), "words": [r.word for r in speech.replacements],
                     "cached": cached})  # fmt: skip
    new_chars = sum(r["speech_chars"] for r in rows if not r["cached"])
    return {"tts_mode": tts_mode, "scenes": rows, "speech_chars": sum(r["speech_chars"] for r in rows),
            "new_chars": new_chars}  # fmt: skip


def format_speech_plan(plan: dict, max_chars: int) -> list[str]:
    real = plan["tts_mode"] == "real"
    lines = ["  씬  템플릿           대본글자  음성글자  캐시  바꾼 단어"]
    for r in plan["scenes"]:
        cache = ("적중" if r["cached"] else "새로") if real else "-"
        lines.append(f"  {r['scene']:>2}  {r['template']:<16} {r['clean_chars']:>7}  {r['speech_chars']:>7}  {cache:<4}  "
                     + (", ".join(r["words"]) or "-"))  # fmt: skip
    if real:
        lines.append(f"  ElevenLabs 새로 부를 글자 {plan['new_chars']:,}자 (음성 글자 합계 {plan['speech_chars']:,}자, 상한 {max_chars:,}자)")
    else:
        lines.append(f"  음성 글자 합계 {plan['speech_chars']:,}자 (mock: 호출 없음)")
    return lines


def _cli_confirm() -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        raise LectureAborted("비대화형이라 확인할 수 없습니다. 실행하려면 --yes 를 붙이세요 (호출 0회)")
    try:
        return input("계속할까요? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def preflight(input_path: Path, tts_mode: str, voice_id: str | None, max_chars: int, dry_run: bool, yes: bool,
              confirm: Callable[[], bool] = _cli_confirm, say: Callable[[str], None] = print,
              lexicon: Lexicon | None = None) -> dict:  # fmt: skip
    """dry-run 과 real 실행 전 확인. 멈춰야 하면 LectureAborted. 파일을 쓰지 않는다."""
    if max_chars <= 0:
        raise LectureParamError("--max-chars 는 0보다 커야 합니다")
    scenes = validate_lecture_input(json.loads(Path(input_path).read_text(encoding="utf-8")))
    plan = speech_plan(scenes, tts_mode, voice_id, lexicon)
    if dry_run or tts_mode == "real":
        say(("[dry-run] " if dry_run else "") + f"씬 {len(scenes)}개, 음성 {tts_mode}" + (", 외부 호출 0회" if dry_run else ""))
        for line in format_speech_plan(plan, max_chars):
            say(line)
    over = tts_mode == "real" and plan["new_chars"] > max_chars
    if dry_run:
        if over:
            say("  ⚠ 상한 초과: 실제 실행이면 호출 전에 종료 (--max-chars)")
        return plan
    if over:
        raise LectureAborted(f"새로 부를 글자 {plan['new_chars']:,}자가 상한 {max_chars:,}자를 넘어 호출하지 않았습니다 (--max-chars)")
    if tts_mode == "real" and not yes and not confirm():
        raise LectureAborted("사용자가 중단했습니다 (호출 0회)")
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.lecture", description="씬 여러 개 JSON -> lecture_N.mp4 + lectures.json")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tts", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--voice", help="보이스 ID (씬 JSON의 voice_id보다 우선). real 모드에서는 필수 (없으면 ELEVENLABS_DEFAULT_VOICE_ID)")
    ap.add_argument("--max-seconds", type=float, default=DEFAULT_MAX_SECONDS, help="한 강의의 상한(목표 아님). 안 주면 상한 없이 강의 1개")
    ap.add_argument("--min-seconds", type=float, default=DEFAULT_MIN_SECONDS, help="--max-seconds 를 줬을 때, 마지막 강의가 이보다 짧으면 조정")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                    help=f"real 일 때 새로 부를 ElevenLabs 글자 수 상한 (캐시 적중 제외, 기본 {DEFAULT_MAX_CHARS})")  # fmt: skip
    ap.add_argument("--yes", action="store_true", help="real 확인 프롬프트를 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--dry-run", action="store_true", help="씬별 음성 글자 수와 캐시 적중만 보여 줌 (외부 호출 0회, 파일 안 씀)")
    ap.add_argument("--glossary", type=Path, help='용어집 JSON ({"words": {"ElevenLabs": "일레븐랩스"}}). 공통 발음 사전보다 우선')
    args = ap.parse_args(argv)
    try:
        check_params(args.max_seconds, args.min_seconds)
        voice = resolve_voice(args.voice)
        lexicon = build_lexicon(load_glossary(args.glossary)) if args.glossary else None
        preflight(args.input, args.tts, voice, args.max_chars, args.dry_run, args.yes, lexicon=lexicon)
        if args.dry_run:
            return 0
        result = run_lecture(args.input, args.out, args.max_seconds, args.min_seconds, args.tts, voice, lexicon=lexicon)
    except LectureAborted as e:
        print(f"중단: {e}", file=sys.stderr)
        return 2
    except (LectureParamError, SceneInputError, RenderError, ConcatError, TTSError, PronunciationError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for lec in result["lectures"]:
        print(f"{lec['file']}: {lec['duration_sec']}s sections={lec['sections']} scenes={[s['scene'] for s in lec['scenes']]}")
    print(f"wrote {args.out / 'lectures.json'} (rules={[r['rule'] for r in result['rules']]}, warnings={len(result['warnings'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
