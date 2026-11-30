"""웹의 읽는 법(발음) 수정: 이 영상 용어집 보기, 검사, 저장하고 읽는 법이 바뀐 씬만 다시 만들기.

- GET  /api/jobs/{id}/pronunciation        : 용어집, 씬별 음성 글자(미리보기)와 바꾼 낱말 위치, 확인이 필요한 영어 낱말
- POST /api/jobs/{id}/pronunciation/check  : {"entries": {"낱말": "읽는 법" | null}} 저장하지 않고 바뀌는 씬과 오류 코드
- POST /api/jobs/{id}/pronunciation        : 같은 본문. 바뀌는 씬이 있으면 202 와 함께 뒤에서 그 씬만 다시 만들고(진행은 GET /api/jobs/{id} 의 edit),
                                             없으면 용어집만 저장하고 200 (changed false)
값이 null 이면 그 낱말의 읽는 법을 지운다. 영어로 시작하는 낱말은 words, 아니면 phrases (공통 사전과 같은 규칙).
대본 글자가 나가는 곳은 GET 뿐이고(대본 수정의 GET scenes 와 같은 권한: 로그인이 켜져 있으면 편집 권한), 검사·저장 응답에는 숫자와 코드만 있다.
진짜 음성 결과는 대본 수정과 같이 WEB_REAL_AUTO 서버에서만, 새로 부를 음성 글자를 하루 카운터에 예약하고 고친다.
"""

import json
import logging
from pathlib import Path

from api import real_run
from api import scene_edit as se
from api.jobs import EDIT_PENDING_NAME, JobManager, JobStore, read_json, write_json_atomic
from api.settings import ApiSettings
from api.uploads import ApiError
from media.cues import parse_markers
from media.pron_check import find_unsure_words
from media.speech import GLOSSARY_FILE, PronunciationError, job_lexicon, load_glossary, to_speech
from pipeline import edit_scene as es
from core.config import get_settings
from pipeline.lecture import speech_plan

log = logging.getLogger("api.pronunciation")

MAX_BODY_BYTES = 16 * 1024
MAX_ENTRIES = 50  # 한 번에 등록·삭제할 낱말 수
# 작업 폴더: 이 영상의 읽는 법 고치기에서 사람이 추가한 낱말 {"words": [...], "before": {낱말: 처음 고치기 전 읽는 법}} (용어 사전에서 복사해 온 낱말은 words 에 없다).
# before 는 이 영상에 이미 있던 낱말(업로드 때 복사해 온 용어 사전 등)을 고쳤을 때만 있다: ✕(고친 것 취소)는 그 값으로 되돌린다 (2026-11-26)
ADDED_FILE = "pron_added.json"
MAX_WORD_CHARS, MAX_SAY_CHARS = 40, 60


def _display_entry(v: dict) -> dict:
    """{"say", "display"} 값 하나: 모르는 키·문자열이 아닌 값·너무 긴 글은 glossary_invalid. 빈 칸은 None 으로 (둘 다 비면 glossary_invalid)."""
    if not set(v) <= {"say", "display"}:
        raise ApiError("glossary_invalid")
    out: dict[str, str | None] = {}
    for key, limit in (("say", MAX_SAY_CHARS), ("display", MAX_SAY_CHARS)):  # 표시 글자도 60자
        x = v.get(key)
        if x is not None and not isinstance(x, str):
            raise ApiError("glossary_invalid")
        x = x.strip() if x is not None else ""
        if len(x) > limit:
            raise ApiError("glossary_invalid")
        out[key] = x or None
    if not out["say"] and not out["display"]:
        raise ApiError("glossary_invalid")
    return out


def parse_entries(raw: bytes, *, allow_account: bool = False, allow_display: bool = False, max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_BODY_BYTES,
                  extras: dict | None = None):  # fmt: skip
    """요청 본문 {"entries": {"낱말": "읽는 법" | null}} (allow_account 면 선택 키 "account": true|false 도).
    크기·개수 초과는 glossary_too_large, 모양 오류는 bad_request, 낱말·읽는 법 오류는 glossary_invalid.
    allow_display: 계정 용어집만 켠다. 값에 {"say": 읽는 법 | null, "display": 표시 글자 | null} 도 받는다 (둘 중 하나는 있어야 한다. 표시 글자는 60자까지).
    extras: 주면 그 안의 선택 키(bool)만 더 받는다 (예: {"rebuild": True}). 본문에 있으면 값을 채워 준다 (없으면 그대로). 돌려주는 것: entries, allow_account 면 (entries, account)."""
    if len(raw) > max_bytes:
        raise ApiError("glossary_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    allowed = ({"entries", "account"} if allow_account else {"entries"}) | set(extras or {})
    if not isinstance(body, dict) or "entries" not in body or not set(body) <= allowed or not isinstance(body["entries"], dict):
        raise ApiError("bad_request")  # 다른 필드는 무시하지 않고 거절
    if "account" in body and not isinstance(body["account"], bool):
        raise ApiError("bad_request")
    for k in extras or {}:
        if k in body:
            if not isinstance(body[k], bool):
                raise ApiError("bad_request")
            extras[k] = body[k]
    entries = body["entries"]
    if not entries or len(entries) > max_entries:
        raise ApiError("glossary_too_large" if entries else "bad_request")
    out: dict[str, str | None] = {}
    for k, v in entries.items():
        if not isinstance(k, str) or not k.strip() or len(k) > MAX_WORD_CHARS:
            raise ApiError("glossary_invalid")
        if allow_display and isinstance(v, dict):
            out[k.strip()] = _display_entry(v)
            continue
        if v is not None and (not isinstance(v, str) or not v.strip() or len(v) > MAX_SAY_CHARS):
            raise ApiError("glossary_invalid")
        out[k.strip()] = v.strip() if isinstance(v, str) else None
    return (out, bool(body.get("account"))) if allow_account else out


def _flat(folder: Path) -> dict[str, str]:
    """결과 폴더의 이 영상 용어집을 낱말 -> 읽는 법 하나로 (words + phrases). 없으면 {}."""
    path = folder / GLOSSARY_FILE
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        g = load_glossary(path)
    except PronunciationError:
        raise ApiError("not_done") from None  # 깨진 결과 (서버가 쓴 파일이라 보통 생기지 않는다)
    return {**g.words, **g.phrases}


def _added(job_dir: Path) -> tuple[list[str], dict[str, str]]:
    data = read_json(Path(job_dir) / ADDED_FILE)
    data = data if isinstance(data, dict) else {}
    words = data.get("words")
    words = [w for w in words if isinstance(w, str)] if isinstance(words, list) else []
    before = data.get("before")
    before = {w: s for w, s in before.items() if w in words and isinstance(s, str)} if isinstance(before, dict) else {}
    return words, before


def added_words(job_dir: Path) -> list[str]:
    """이 영상에서 추가한 낱말 (추가한 순서). 기록이 없으면(예전 작업 포함) []."""
    return _added(job_dir)[0]


def added_before(job_dir: Path) -> dict[str, str]:
    """추가한 낱말 중 이 영상에 원래 있던 낱말의 처음 읽는 법 {낱말: 읽는 법}. 원래 없던 낱말은 빠진다."""
    return _added(job_dir)[1]


def record_added(job_dir: Path, entries: dict, before: dict[str, str] | None = None) -> None:
    """저장한 entries 를 기록에 반영: 읽는 법이 있으면 더하고(이미 있으면 자리 그대로), None(지우기)이면 뺀다.
    before: 저장하기 전 이 영상 용어집 (낱말 -> 읽는 법). 처음 추가하는 낱말이 거기 있었으면 그 값을 남기고,
    나중에 그 값으로 되돌리면(✕) 추가한 낱말에서 뺀다."""
    words, kept = _added(job_dir)
    before = before or {}
    for w, say in entries.items():
        if say is None or (w in kept and say == kept[w]):
            words = [x for x in words if x != w]
            kept.pop(w, None)
        elif w not in words and before.get(w) != say:  # 원래 읽는 법 그대로 다시 저장한 것은 추가가 아니다
            words.append(w)
            if w in before:
                kept[w] = before[w]
    write_json_atomic(Path(job_dir) / ADDED_FILE, {"words": words, **({"before": kept} if kept else {})})


def view(job_id: str, store: JobStore, settings: ApiSettings | None = None) -> dict:
    """읽는 법 화면을 여는 응답. 씬마다 음성 글자(목소리가 실제로 읽는 글)와 바꾼 낱말의 위치(대본 글자·음성 글자 기준)."""
    job_dir = store.job_dir(job_id)
    code = se.reason(store, job_dir, bool(settings and settings.real_auto_enabled()))
    if code:
        return {"job_id": job_id, "editable": False, "reason": code, "glossary": {}, "added": [], "scenes": [], "unsure": []}
    rd, cur, _ = se._scene_files(store, job_dir)
    try:
        lexicon = job_lexicon(rd.out)
    except PronunciationError:
        raise ApiError("not_done") from None
    scenes = []
    for n, s in enumerate(cur, 1):
        parsed = parse_markers(s.get("script", ""))
        sp = to_speech(parsed, lexicon=lexicon)
        scenes.append({
            "n": n, "text": parsed.clean_text, "speech_text": sp.text,
            # 고유어 숫자(12장면 -> 열두 장면)는 사람이 등록한 낱말이 아니라 빼고, 음성 글자에 보통 글로만 보인다
            "replacements": [{"word": r.word, "say": r.say, "text": list(r.clean), "speech": list(r.speech)} for r in sp.replacements if not r.native],
        })  # fmt: skip
    unsure = [u.as_dict() for u in find_unsure_words([s.get("script", "") for s in cur], lexicon)]
    glossary = _flat(rd.out)
    added = [w for w in added_words(job_dir) if w in glossary]  # 화면의 "바뀐 낱말": 이 영상에서 추가한 것만 (용어 사전에서 온 낱말은 대본 속 파란 글로만)
    before = {w: s for w, s in added_before(job_dir).items() if w in added}  # ✕를 누르면 되돌아갈 처음 읽는 법 (원래 없던 낱말은 빠진다)
    return {"job_id": job_id, "editable": True, "reason": None, "glossary": glossary, "added": added, "before": before,
            "scenes": scenes, "unsure": unsure}  # fmt: skip


def _plan(store: JobStore, job_dir: Path, entries: dict) -> tuple[es.ResultDir, list[dict], list[int], object]:
    rd, cur, _ = se._scene_files(store, job_dir)
    try:
        _, changed, new_lex = es.glossary_plan(rd, entries)
    except es.EditError as e:
        raise ApiError("glossary_invalid" if e.code in ("glossary_invalid", "glossary_empty") else "not_done") from None
    return rd, cur, changed, new_lex


def check(job_id: str, entries: dict, store: JobStore, settings: ApiSettings | None = None,
          usage: real_run.Usage | None = None, detail: bool = False) -> dict:  # fmt: skip
    """[검사]: 저장하지 않는다. 읽는 법이 바뀌는 씬 번호와 (진짜 음성이면) 새로 부를 글자 수·넘은 상한 코드.
    detail: 낱말별 이유(reasons: 문제가 있는 낱말만 {낱말: not_found | same_reading | not_registered})를 더한다. 안 켜면 응답이 예전과 같다."""
    job_dir = store.job_dir(job_id)
    se.require_editable(store, job_dir, bool(settings and settings.real_auto_enabled()))
    try:
        rd, cur, changed, new_lex = _plan(store, job_dir, entries)
    except ApiError as e:
        if e.code != "glossary_invalid":
            raise
        return {"ok": False, "scenes": [], "errors": [{"kind": "glossary_invalid"}]}
    body = {"ok": True, "scenes": changed, "errors": []}
    if detail:
        body["reasons"] = es.glossary_reasons(rd, entries, changed)
    voice = se.real_voice(store, job_dir)
    if voice and settings and changed:
        p = se.plan_preview(rd, speech_plan(cur, "real", voice, new_lex), settings, usage)
        body["tts"] = {"mode": "real", "new_chars": p["new_chars"], "exceeded": p["exceeded"]}
    return body


def start(job_id: str, entries: dict, manager: JobManager, usage: real_run.Usage | None = None, rebuild: bool = True) -> dict:
    """저장. 바뀌는 씬이 없으면 용어집만 저장하고 {"state": "done", "changed": False}. 있으면 뒤에서 다시 만들고 {"state": "running"}.
    rebuild=False: 바뀌는 씬이 있어도 저장만 한다 (고친 대본이 있을 때: 만들 때 함께 적용). 그 씬들은 stale_view 의 낡은 씬이 된다. 음성은 부르지 않는다.
    호출하는 쪽이 같은 작업의 다른 수정·목차 저장과 겹치지 않게 잠금을 잡는다 (대본 수정과 같은 approve_lock)."""
    store, settings = manager.store, manager.settings
    job_dir = store.job_dir(job_id)
    se.require_editable(store, job_dir, settings.real_auto_enabled())
    if se.editing(store.status(job_dir)) or manager.is_active(job_id):
        raise ApiError("edit_busy")
    rd, cur, changed, new_lex = _plan(store, job_dir, entries)
    before = _flat(rd.out)  # 저장하기 전 이 영상 용어집 (처음 고치는 낱말의 원래 읽는 법을 기록에 남긴다)
    out, layout = se.target(store, job_dir)
    extra = {"layout": layout} if layout is not es.LAYOUT_DECK else {}
    voice = se.real_voice(store, job_dir)
    if not changed or not rebuild:  # 지금 대본에 그 낱말이 없다 / 저장만 하기로 했다: 저장만 (렌더 없음, 바로 끝난다)
        manager.glossary_fn(out, entries, say=lambda _m: None, on_fail=es.ON_FAIL_API, **extra, **({} if rebuild else {"rebuild": False}),
                            **({"allow_real": True, "tts": _NoTTS()} if voice else {}))  # fmt: skip
        record_added(job_dir, entries, before)
        return {"job_id": job_id, "state": "done", "changed": False, "scenes": []}
    hold, tts_extra = None, {}
    if voice:
        if usage is None:
            raise ApiError("real_edit_not_supported")
        p = se.plan_preview(rd, speech_plan(cur, "real", voice, new_lex), settings, None)  # 하루 한도는 reserve 가 잠금 안에서
        hold, tts_extra = se.reserve_preview(manager, usage, job_id, p)
    try:
        saved = store.start_edit_record(job_dir, None)  # 씬 하나가 아니라 여러 씬 (edit.scene 은 null)
    except BaseException:
        if hold:
            usage.release(hold[0], hold[1])
        raise

    def work(d: Path, _on_progress) -> None:  # noqa: ANN001
        try:
            manager.glossary_fn(out, entries, say=lambda _m: None, on_fail=es.ON_FAIL_API, **extra, **tts_extra)
        except BaseException as e:  # noqa: BLE001  (실패하면 용어집과 영상은 고치기 전 그대로다)
            se.settle_real(usage, hold, tts_extra)
            if not isinstance(e, Exception):
                raise
            code = getattr(e, "code", None)
            store.finish_edit_failed(d, saved, code if isinstance(code, str) else "unexpected_error")
            log.warning("job %s pronunciation edit failed: %s", job_id, type(e).__name__)
        else:
            record_added(d, entries, before)
            store.finish_edit_ok(d)  # 대본(슬라이드 노트)은 그대로라 흐름 B 의 PPT 받기 파일도 그대로다

    try:
        manager.start(job_id, work, cancellable=False)
    except ApiError:  # 슬롯이 없으면 아무 일도 없었던 것으로
        write_json_atomic(job_dir / "status.json", saved)
        (job_dir / EDIT_PENDING_NAME).unlink(missing_ok=True)
        if hold:
            usage.release(hold[0], hold[1])
        raise
    log.info("job %s pronunciation edit started (%d scenes)", job_id, len(changed))
    return {"job_id": job_id, "state": "running", "changed": True, "scenes": changed}


def parse_scenes(raw: bytes) -> list[int]:
    """요청 본문 {"scenes": [씬 번호, ...]} (1부터, 중복 없이 1~200개). 모양 오류는 bad_request."""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError("glossary_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    nums = body.get("scenes") if isinstance(body, dict) and set(body) == {"scenes"} else None
    if not isinstance(nums, list) or not 1 <= len(nums) <= 200 or len(set(map(repr, nums))) != len(nums):
        raise ApiError("bad_request")
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in nums):
        raise ApiError("bad_request")
    return sorted(nums)


def _batches(stale: list[int], chars: dict[int, int], limit: float, splittable: bool) -> list[dict]:
    """낡은 씬을 한 번에 limit 글자 이하로 묶는다 (씬 번호 순서). 못 나누는 작업(표시 파일 없음)은 한 묶음. 글자가 0 인 씬(음성 캐시 적중)은 앞 묶음에 붙인다."""
    if not splittable:
        return [{"scenes": stale, "new_chars": sum(chars.values())}] if stale else []
    out: list[dict] = []
    for n in stale:
        c = chars.get(n, 0)
        if out and out[-1]["new_chars"] + c <= limit:
            out[-1]["scenes"].append(n)
            out[-1]["new_chars"] += c
        else:
            out.append({"scenes": [n], "new_chars": c})
    return out


def stale_view(job_id: str, store: JobStore, settings: ApiSettings | None = None, usage: real_run.Usage | None = None,
               extra_chars: int = 0, extra_edits: int = 0) -> dict:  # fmt: skip
    """저장만 해 둔 읽는 법이 아직 안 만들어진 씬. 진짜 음성이면 tts: 새로 부를 글자, 한 번에 600자 이하로 나눈 묶음, 수정 횟수, 넘은 상한 코드.
    extra_chars·extra_edits: 같은 [이대로 만들기]에서 고친 씬들이 쓸 글자·횟수 (한도를 합쳐서 본다). 하루 사용량 숫자는 담지 않는다."""
    job_dir = store.job_dir(job_id)
    se.require_editable(store, job_dir, bool(settings and settings.real_auto_enabled()))
    rd, cur, _ = se._scene_files(store, job_dir)
    voice = se.real_voice(store, job_dir)
    try:
        stale = es.stale_scenes(rd, cur, voice)
    except PronunciationError:
        raise ApiError("not_done") from None
    body: dict = {"job_id": job_id, "stale": stale}
    if not (voice and settings):
        return body
    lex = job_lexicon(rd.out)
    plan = speech_plan(cur, "real", voice, lex)
    rows = {r["scene"]: r for r in plan["scenes"]}
    chars = {n: (0 if rows[n]["cached"] else rows[n]["speech_chars"]) for n in stale}
    splittable = es.scene_lexicon_for(rd, cur, set()) is not None
    batches = _batches(stale, chars, settings.real_edit_max_chars or float("inf"), splittable)  # 0 = 제한 없음: 한 묶음
    total, used = sum(chars.values()), se.real_edit_count(rd)
    exceeded = []
    scene_limit = get_settings().tts_max_chars
    if settings.real_edit_max_count > 0 and used + extra_edits + len(batches) > settings.real_edit_max_count:
        exceeded.append("edit_count_exceeded")
    if (settings.real_edit_max_chars > 0 and any(b["new_chars"] > settings.real_edit_max_chars for b in batches)) or any(chars[n] > scene_limit for n in stale):
        exceeded.append("edit_chars_exceeded")
    if usage is not None and settings.real_daily_chars > 0 and usage.used() + extra_chars + total > settings.real_daily_chars:
        exceeded.append("daily_chars_exceeded")
    body["tts"] = {"mode": "real", "new_chars": total, "batches": batches, "edits_used": used, "edits_max": settings.real_edit_max_count or None,  # 0 = 제한 없음(None)
                   "exceeded": exceeded}  # fmt: skip
    return body


def start_rebuild(job_id: str, targets: list[int], manager: JobManager, usage: real_run.Usage | None = None) -> dict:
    """낡은 씬 중 targets 만 지금 읽는 법으로 다시 만든다 (뒤에서). 수정 1회로 센다. 호출하는 쪽이 approve_lock 을 잡는다.
    표시 파일이 없어 씬을 못 고르는 작업은 낡은 씬 전부여야 한다. 아니면 bad_request."""
    store, settings = manager.store, manager.settings
    job_dir = store.job_dir(job_id)
    se.require_editable(store, job_dir, settings.real_auto_enabled())
    if se.editing(store.status(job_dir)) or manager.is_active(job_id):
        raise ApiError("edit_busy")
    rd, cur, _ = se._scene_files(store, job_dir)
    voice = se.real_voice(store, job_dir)
    stale = es.stale_scenes(rd, cur, voice)
    keep_for = es.scene_lexicon_for(rd, cur, set(targets))
    if not set(targets) <= set(stale) or (keep_for is None and targets != stale):
        raise ApiError("bad_request")
    out, layout = se.target(store, job_dir)
    extra = {"layout": layout} if layout is not es.LAYOUT_DECK else {}
    hold, tts_extra = None, {}
    if voice:
        if usage is None:
            raise ApiError("real_edit_not_supported")
        p = se.plan_preview(rd, speech_plan(cur, "real", voice, job_lexicon(rd.out), keep_for), settings, None)
        hold, tts_extra = se.reserve_preview(manager, usage, job_id, p)
    try:
        saved = store.start_edit_record(job_dir, None)
    except BaseException:
        if hold:
            usage.release(hold[0], hold[1])
        raise

    def work(d: Path, _on_progress) -> None:  # noqa: ANN001
        try:
            manager.glossary_fn(out, {}, say=lambda _m: None, stale_targets=targets, on_fail=es.ON_FAIL_API, **extra, **tts_extra)
        except BaseException as e:  # noqa: BLE001  (실패하면 영상은 고치기 전 그대로다)
            se.settle_real(usage, hold, tts_extra)
            if not isinstance(e, Exception):
                raise
            code = getattr(e, "code", None)
            store.finish_edit_failed(d, saved, code if isinstance(code, str) else "unexpected_error")
            log.warning("job %s stale rebuild failed: %s", job_id, type(e).__name__)
        else:
            store.finish_edit_ok(d)

    try:
        manager.start(job_id, work, cancellable=False)
    except ApiError:
        write_json_atomic(job_dir / "status.json", saved)
        (job_dir / EDIT_PENDING_NAME).unlink(missing_ok=True)
        if hold:
            usage.release(hold[0], hold[1])
        raise
    log.info("job %s stale rebuild started (%d scenes)", job_id, len(targets))
    return {"job_id": job_id, "state": "running", "changed": True, "scenes": targets}


class _NoTTS:
    """바뀌는 씬이 없을 때 (저장만): 진짜 음성 결과도 음성을 부르지 않는다. 불리면 버그다."""

    started = False

    def synthesize(self, *a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("읽는 법 저장만 하는 경로에서 음성을 부르면 안 됩니다")

