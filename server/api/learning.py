"""수강 기능 (LG CNS 요청): 영상 중간 확인 문제(퀴즈), 필수 강의(앞으로 건너뛰기 막기), 수강 기록과 관리자용 수강 현황.

- 설정: job.json 의 learning {"required": bool, "quiz": bool}. 만든 사람·관리자만 바꾼다 (POST /api/jobs/{id}/learning, 편집 권한).
- 퀴즈: 강의마다 <작업>/learning/quiz_N.json. 장면이 끝나는 순간(장면 경계)에 한 문제. 영상이 바뀌면(장면 수정) 다시 만든다.
  기본은 규칙 문제(호출 0회): "이 장면에서 설명한 것"을 그 장면의 화면 키워드에서 고르고, 오답은 다른 장면의 키워드에서 고른다.
  원문에 없는 내용은 만들지 않는다 (CLAUDE.md 8번). WEB_QUIZ_AI=1 이고 진짜 실행이 켜진 서버만 Claude(prompts/quiz.md)로 만들고,
  형식이 틀리면 한 번 다시 부른 뒤에도 틀리면 규칙 문제로 돌아간다.
  보는 사람에게는 정답을 보내지 않는다. 고른 답은 POST .../quiz/answer 로 서버가 채점하고 첫 답만 점수에 남긴다.
- 수강 기록: <작업>/learning/watch_N.json 에 사용자(로그인한 이메일, 로그인이 꺼진 서버는 "local")마다
  본 곳까지(max_sec), 답, 마지막 시각, 끝낸 시각. 본 곳은 마지막 보고 뒤 흐른 시간 x 2.5배(2배속 재생 여유) + 5초까지만 늘어난다
  (진행바를 끝으로 옮긴 보고를 그대로 믿지 않는다).
- 수강 현황: GET /api/jobs/{id}/learning/report 는 편집 권한이 있는 사람만 (전체 공개한 작업이라도 다른 사람은 못 본다).
- 시청자 명단 (로그인이 켜진 서버만, docs/visibility/README.md "시청자 명단"): <작업>/learning/viewers.json 의 이메일 목록 (최대 200).
  확인용일 뿐 볼 수 있는지와 상관없다. 수강 현황 응답의 viewers 로만 나가고 (명단만 주는 GET 은 없다: 전체 공개 작업은 GET 이 모두 통과한다),
  바꾸기는 POST /api/jobs/{id}/learning/viewers {"add": [...]} | {"remove": "..."} (편집 권한). 이메일은 로그에 남기지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api import auth, subtitles
from api.jobs import FLOW_DOC, JobStore, read_json, write_json_atomic
from api.uploads import ApiError

log = logging.getLogger("api.learning")

FIELD = "learning"
DIR = "learning"
LOCAL_USER = "local"  # 로그인이 꺼진 서버의 기록 이름
BODY_MAX_BYTES = 1024
MAX_QUESTIONS = 6  # 강의 하나의 문제 수 상한 (장면이 많으면 고르게 고른다)
CHOICES = 4
KEYWORD_MAX = 30  # 규칙 문제의 보기로 쓸 키워드 길이 상한 (긴 요약 문장은 보기로 쓰지 않는다)
RATE_SLACK = 2.5  # 본 곳이 늘어날 수 있는 속도 (2배속 + 여유)
JUMP_SLACK_SEC = 5.0
DONE_SLACK_SEC = 3.0  # 끝에서 이만큼 남으면 끝까지 본 것으로
SKIP_TEMPLATES = frozenset({"section_title"})  # 표지·섹션 화면은 문제를 내지 않는다
SUMMARY_RE = re.compile(r"요약|정리|마무리")
MARKER_RE = re.compile(r"\{\{[^}]*\}\}")
PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "quiz.md"
SCRIPT_DIRS = {"deck": "3_script", "doc": "video/2_script"}
VIEWERS_FILE = "viewers.json"
VIEWERS_MAX = 200
VIEWERS_BODY_MAX_BYTES = 64 * 1024
EMAIL_MAX = 254
EMAIL_LOCAL_MAX = 64
INVALID_SHOWN = 20  # 틀린 이메일을 오류 응답에 돌려주는 개수
# 화면(src/lib/learning.js normalizeEmail)과 같은 규칙. 예시는 shared/viewer_email_cases.json (두 쪽 테스트가 같이 읽는다)
EMAIL_LOCAL_RE = re.compile(r"[a-z0-9_%+-]+(?:\.[a-z0-9_%+-]+)*")
EMAIL_DOMAIN_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(job_dir: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(job_dir), threading.Lock())


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 설정


def settings_of(meta: dict) -> dict:
    raw = meta.get(FIELD) if isinstance(meta.get(FIELD), dict) else {}
    return {"required": raw.get("required") is True, "quiz": raw.get("quiz") is True}


def parse_settings(raw: bytes) -> dict:
    """POST 본문 {"required"?: bool, "quiz"?: bool}. 다른 키·다른 값은 bad_learning."""
    if len(raw) > BODY_MAX_BYTES:
        raise ApiError("approve_body_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_learning") from None
    if not isinstance(body, dict) or not body or not set(body) <= {"required", "quiz"} or not all(isinstance(v, bool) for v in body.values()):
        raise ApiError("bad_learning")
    return body


# ---------------------------------------------------------------- 강의의 장면 (제목·키워드·대본)


def _is_doc(store: JobStore, job_dir: Path) -> bool:
    return store.flow(job_dir) == FLOW_DOC


def lecture_scenes(store: JobStore, job_dir: Path, n: int) -> tuple[list[dict], float]:
    """n 번째 강의의 장면들 [{"i": 강의 안 순서(1부터), "title", "template", "bullets", "script", "start", "end"}] 와 강의 길이.
    lectures.json 의 scene_boundaries 와 대본 scenes.json 을 장면 번호로 잇는다. 없으면 lecture_not_found."""
    doc = _is_doc(store, job_dir)
    if store.status(job_dir).get("state") != "done":
        raise ApiError("lecture_not_found")
    ldir = subtitles.lectures_dir(job_dir, doc)
    lectures = read_json(ldir / "lectures.json") or {}
    items = lectures.get("lectures")
    if not isinstance(items, list) or not 1 <= n <= len(items) or not isinstance(items[n - 1], dict):
        raise ApiError("lecture_not_found")
    lec = items[n - 1]
    script = read_json(job_dir / SCRIPT_DIRS["doc" if doc else "deck"] / "scenes.json") or {}
    all_scenes = script.get("scenes") if isinstance(script.get("scenes"), list) else []
    out = []
    for i, b in enumerate(lec.get("scene_boundaries") or [], 1):
        if not isinstance(b, dict) or not isinstance(b.get("start"), int | float) or not isinstance(b.get("end"), int | float):
            continue
        k = b.get("scene")
        src = all_scenes[k - 1] if isinstance(k, int) and 1 <= k <= len(all_scenes) and isinstance(all_scenes[k - 1], dict) else {}
        bullets = [x.strip() for x in src.get("bullets") or [] if isinstance(x, str) and x.strip()]
        out.append({"i": i, "title": str(src.get("title") or b.get("title") or "").strip()[:200], "template": src.get("template") or "",
                    "bullets": bullets, "script": MARKER_RE.sub("", str(src.get("script") or "")).strip(),
                    "start": float(b["start"]), "end": float(b["end"])})  # fmt: skip
    duration = lec.get("duration_sec")
    return out, float(duration) if isinstance(duration, int | float) and duration > 0 else (out[-1]["end"] if out else 0.0)


# ---------------------------------------------------------------- 퀴즈


class QuizItem(BaseModel):
    scene: int = Field(ge=1)
    question: str = Field(min_length=4, max_length=90)
    choices: list[str] = Field(min_length=CHOICES, max_length=CHOICES)
    answer: int = Field(ge=0, lt=CHOICES)
    explain: str = Field(default="", max_length=140)


class QuizOut(BaseModel):
    questions: list[QuizItem] = Field(max_length=MAX_QUESTIONS)


def _rank(seed: str, items: list[str]) -> list[str]:
    """같은 입력이면 늘 같은 순서 (렌더처럼 실행마다 달라지지 않게, CLAUDE.md 3번)."""
    return sorted(items, key=lambda x: hashlib.sha256(f"{seed}|{x}".encode()).hexdigest())


def _spread(items: list, k: int) -> list:
    if len(items) <= k:
        return items
    return [items[round(j * (len(items) - 1) / (k - 1))] for j in range(k)] if k > 1 else items[:1]


def _askable(scenes: list[dict]) -> list[dict]:
    last = scenes[-1]["i"] if scenes else 0
    return [s for s in scenes if s["template"] not in SKIP_TEMPLATES and not (s["i"] == last and SUMMARY_RE.search(s["title"]))]


def rule_quiz(scenes: list[dict]) -> list[dict]:
    """규칙 문제 (호출 0회). 정답은 그 장면의 키워드, 오답은 제목이 다른 장면의 키워드 (같은 제목으로 나뉜 장면은 오답으로 쓰지 않는다)."""
    pool = _askable(scenes)
    words = {s["i"]: [b for b in s["bullets"] if len(b) <= KEYWORD_MAX] for s in pool}
    made = []
    for s in pool:
        own = words[s["i"]]
        if not own:
            continue
        others = sorted({b for t in pool if t["title"] != s["title"] for b in words[t["i"]]} - set(s["bullets"]))
        if len(others) < CHOICES - 1:
            continue
        right = _rank(s["title"], own)[0]
        wrong = _rank(right, others)[: CHOICES - 1]
        choices = _rank(f"{s['i']}:{s['title']}", [right, *wrong])
        made.append({"scene": s["i"], "question": f"‘{s['title'][:40]}’ 장면에서 설명한 것은 무엇일까요?", "choices": choices,
                     "answer": choices.index(right), "explain": "이 장면 화면의 키워드: " + " · ".join(own[:4])})  # fmt: skip
    return _spread(made, MAX_QUESTIONS)


def _ai_prompt(scenes: list[dict]) -> str:
    rows = [{"scene": s["i"], "title": s["title"], "keywords": s["bullets"], "script": s["script"][:600]} for s in _askable(scenes)]
    return json.dumps({"max_questions": MAX_QUESTIONS, "scenes": rows}, ensure_ascii=False)


def ai_quiz(llm: object, scenes: list[dict]) -> list[dict]:
    """Claude 문제. 형식 검사(Pydantic) 뒤 장면 번호·보기 중복을 한 번 더 본다. 두 번 틀리면 LLM 오류를 그대로 던진다 (부르는 쪽이 규칙 문제로)."""
    system = PROMPT.read_text(encoding="utf-8")
    valid = {s["i"] for s in _askable(scenes)}
    last_error: Exception | None = None
    for _ in range(2):  # CLAUDE.md 5번: 실패하면 한 번 다시
        try:
            out = llm.generate_json(system, _ai_prompt(scenes), QuizOut)
        except Exception as e:  # noqa: BLE001  (LLM 오류 종류와 상관없이 한 번 더)
            last_error = e
            continue
        items = [q for q in out.questions if q.scene in valid and len({c.strip() for c in q.choices}) == CHOICES]
        if items:
            seen, made = set(), []
            for q in sorted(items, key=lambda q: q.scene):
                if q.scene in seen:
                    continue
                seen.add(q.scene)
                made.append({"scene": q.scene, "question": q.question.strip(), "choices": [c.strip() for c in q.choices], "answer": q.answer,
                             "explain": q.explain.strip()})  # fmt: skip
            return made
        last_error = ValueError("no usable questions")
    raise last_error or ValueError("quiz failed")


def _with_times(made: list[dict], scenes: list[dict], duration: float) -> list[dict]:
    by_i = {s["i"]: s for s in scenes}
    out = []
    for q in made:
        s = by_i.get(q["scene"])
        if s is None:
            continue
        at = round(max(0.0, min(s["end"], duration) - 0.3), 2)  # 장면이 끝나기 직전 (다음 장면 첫 소리 전에 멈춘다)
        out.append({**q, "id": f"s{q['scene']}", "at": at, "title": s["title"]})
    return out


def quiz_path(job_dir: Path, n: int) -> Path:
    return job_dir / DIR / f"quiz_{n}.json"


def load_quiz(store: JobStore, job_dir: Path, n: int, version: str | None, llm_factory: Callable[[], object] | None) -> dict:
    """저장된 퀴즈 (영상 버전이 같을 때). 없거나 영상이 바뀌었으면 새로 만들어 저장한다."""
    path = quiz_path(job_dir, n)
    with _lock(job_dir):
        cur = read_json(path)
        if cur and cur.get("version") == version and isinstance(cur.get("questions"), list):
            return cur
        scenes, duration = lecture_scenes(store, job_dir, n)
        source, made = "rule", None
        if llm_factory is not None:
            try:
                made, source = ai_quiz(llm_factory(), scenes), "ai"
            except Exception as e:  # noqa: BLE001  (키가 없거나 응답이 틀려도 수강은 막지 않는다: 규칙 문제로)
                log.warning("quiz ai failed, rule fallback: %s", type(e).__name__)
                made = None
        if made is None:
            made, source = rule_quiz(scenes), "rule"
        data = {"version": version, "source": source, "made_at": now_iso(), "questions": _with_times(made, scenes, duration)}
        path.parent.mkdir(exist_ok=True)
        write_json_atomic(path, data)
        return data


def public_questions(quiz: dict) -> list[dict]:
    """보는 사람에게 보내는 문제 (정답·해설 없이)."""
    return [{k: q[k] for k in ("id", "scene", "at", "title", "question", "choices")} for q in quiz.get("questions", [])]


# ---------------------------------------------------------------- 수강 기록


def watch_path(job_dir: Path, n: int) -> Path:
    return job_dir / DIR / f"watch_{n}.json"


def user_key(p: auth.Principal | None) -> str:
    return p.email if p is not None else LOCAL_USER


def _record(job_dir: Path, n: int, key: str) -> dict:
    users = (read_json(watch_path(job_dir, n)) or {}).get("users") or {}
    rec = users.get(key)
    return rec if isinstance(rec, dict) else {}


def _save(job_dir: Path, n: int, key: str, rec: dict) -> None:
    path = watch_path(job_dir, n)
    data = read_json(path) or {}
    users = data.get("users") if isinstance(data.get("users"), dict) else {}
    users[key] = rec
    path.parent.mkdir(exist_ok=True)
    write_json_atomic(path, {"users": users})


def _completed(rec: dict, duration: float, question_ids: list[str] | None) -> bool:
    watched = float(rec.get("max_sec") or 0) >= max(0.0, duration - DONE_SLACK_SEC)
    answered = set((rec.get("answers") or {}).keys())
    return watched and (question_ids is None or set(question_ids) <= answered)


def public_record(rec: dict, duration: float) -> dict:
    answers = rec.get("answers") if isinstance(rec.get("answers"), dict) else {}
    return {"max_sec": round(float(rec.get("max_sec") or 0), 2), "duration": round(duration, 2),
            "answers": {k: {"choice": v.get("choice"), "correct": v.get("correct") is True} for k, v in answers.items() if isinstance(v, dict)},
            "completed_at": rec.get("completed_at")}  # fmt: skip


def update_watch(job_dir: Path, n: int, key: str, position: float, duration: float, question_ids: list[str] | None,
                 clock: Callable[[], float] = time.time) -> dict:  # fmt: skip
    """본 곳을 늘린다. 늘어나는 양은 마지막 보고 뒤 흐른 시간 x RATE_SLACK + JUMP_SLACK_SEC 까지 (건너뛴 보고는 그만큼만 인정)."""
    with _lock(job_dir):
        rec = dict(_record(job_dir, n, key))
        now = clock()
        prev, last = float(rec.get("max_sec") or 0), rec.get("last_ts")
        elapsed = max(0.0, now - last) if isinstance(last, int | float) else 0.0
        allowed = prev + elapsed * RATE_SLACK + JUMP_SLACK_SEC
        rec["max_sec"] = round(min(duration, max(prev, min(position, allowed))), 2)
        rec["last_ts"] = now
        rec["updated_at"] = now_iso()
        rec.setdefault("started_at", rec["updated_at"])
        if not rec.get("completed_at") and _completed(rec, duration, question_ids):
            rec["completed_at"] = rec["updated_at"]
        _save(job_dir, n, key, rec)
        return rec


def answer(job_dir: Path, n: int, key: str, quiz: dict, qid: str, choice: int, duration: float) -> dict:
    """채점. 첫 답만 기록한다 (다시 골라도 점수는 그대로). 돌려주는 값: {"correct", "answer", "explain"}."""
    q = next((q for q in quiz.get("questions", []) if q.get("id") == qid), None)
    if q is None:
        raise ApiError("question_not_found")
    correct = choice == q["answer"]
    with _lock(job_dir):
        rec = dict(_record(job_dir, n, key))
        answers = dict(rec.get("answers") or {})
        if qid not in answers:
            answers[qid] = {"choice": choice, "correct": correct, "at": now_iso()}
            rec["answers"] = answers
            rec["updated_at"] = now_iso()
            rec.setdefault("started_at", rec["updated_at"])
            ids = [x["id"] for x in quiz.get("questions", [])]
            if not rec.get("completed_at") and _completed(rec, duration, ids):
                rec["completed_at"] = rec["updated_at"]
            _save(job_dir, n, key, rec)
    return {"correct": correct, "answer": q["answer"], "explain": q.get("explain", "")}


def parse_number_body(raw: bytes, keys: dict[str, type]) -> dict:
    if len(raw) > BODY_MAX_BYTES:
        raise ApiError("approve_body_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_learning") from None
    if not isinstance(body, dict) or set(body) != set(keys):
        raise ApiError("bad_learning")
    for k, t in keys.items():
        v = body[k]
        if t is float and (isinstance(v, bool) or not isinstance(v, int | float) or not 0 <= v < 1e6):
            raise ApiError("bad_learning")
        if t is int and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < CHOICES):
            raise ApiError("bad_learning")
        if t is str and (not isinstance(v, str) or not re.fullmatch(r"s[0-9]{1,3}", v)):
            raise ApiError("bad_learning")
    return body


# ---------------------------------------------------------------- 수강 현황 (편집 권한)


def report(store: JobStore, job_dir: Path, lecture_count: int) -> dict:
    out = []
    for n in range(1, lecture_count + 1):
        try:
            _, duration = lecture_scenes(store, job_dir, n)
        except ApiError:
            continue
        quiz = read_json(quiz_path(job_dir, n)) or {}
        total = len(quiz.get("questions") or [])
        users = (read_json(watch_path(job_dir, n)) or {}).get("users") or {}
        rows = []
        for who, rec in sorted(users.items()):
            if not isinstance(rec, dict):
                continue
            answers = rec.get("answers") if isinstance(rec.get("answers"), dict) else {}
            max_sec = float(rec.get("max_sec") or 0)
            rows.append({"user": who, "progress": round(min(1.0, max_sec / duration), 3) if duration else 0.0, "max_sec": round(max_sec, 2),
                         "answered": len(answers), "correct": sum(1 for v in answers.values() if isinstance(v, dict) and v.get("correct") is True),
                         "completed_at": rec.get("completed_at"), "updated_at": rec.get("updated_at")})  # fmt: skip
        out.append({"n": n, "duration": round(duration, 2), "questions": total, "users": rows})
    return {"lectures": out}


# ---------------------------------------------------------------- 시청자 명단 (로그인이 켜진 서버, 편집 권한)


def viewers_path(job_dir: Path) -> Path:
    return job_dir / DIR / VIEWERS_FILE


def normalize_email(raw: object) -> str | None:
    """앞뒤 공백(ASCII 공백만: 화면의 trim 과 다르게 지우는 글자가 없게)을 지우고 소문자로.
    형식이 틀리면 None (ASCII 만, 254자 이하, 앞부분 64자 이하, 도메인에 점 하나 이상)."""
    if not isinstance(raw, str):
        return None
    e = raw.strip(" \t\r\n\f\v")
    if not e.isascii():
        return None
    e = e.lower()
    local, at, domain = e.partition("@")
    if not at or len(e) > EMAIL_MAX or not 1 <= len(local) <= EMAIL_LOCAL_MAX:
        return None
    return e if EMAIL_LOCAL_RE.fullmatch(local) and EMAIL_DOMAIN_RE.fullmatch(domain) else None


def load_viewers(job_dir: Path) -> list[str]:
    """저장된 명단 (정렬, 중복 없음). 파일이 없거나 망가졌으면 빈 명단, 틀린 값은 버린다."""
    raw = (read_json(viewers_path(job_dir)) or {}).get("emails")
    if not isinstance(raw, list):
        return []
    return sorted({e for e in map(normalize_email, raw) if e})[:VIEWERS_MAX]


def parse_viewers_body(raw: bytes) -> dict:
    """POST 본문 {"add": [이메일...]} 또는 {"remove": 이메일}. 틀리면 bad_viewers (형식이 틀린 이메일은 invalid 에 보낸 글 그대로)."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_viewers") from None
    if not isinstance(body, dict) or len(body) != 1:
        raise ApiError("bad_viewers")
    key, value = next(iter(body.items()))
    if key == "add":
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise ApiError("bad_viewers")
        emails = [normalize_email(v) for v in value]
        bad = [v[:EMAIL_MAX] for v, e in zip(value, emails, strict=True) if e is None]
        if bad:
            raise ApiError("bad_viewers", {"invalid": bad[:INVALID_SHOWN]})
        return {"add": list(dict.fromkeys(emails))}
    email = normalize_email(value) if key == "remove" else None
    if email is None:
        raise ApiError("bad_viewers")
    return {"remove": email}


def _write_viewers(job_dir: Path, emails: list[str]) -> None:
    path = viewers_path(job_dir)
    path.parent.mkdir(exist_ok=True)
    write_json_atomic(path, {"emails": emails, "updated_at": now_iso()})


def change_viewers(job_dir: Path, op: dict) -> dict:
    """명단에 넣기·빼기. 합쳐서 VIEWERS_MAX 를 넘으면 아무것도 넣지 않고 viewers_too_many. 빼도 수강 기록(watch_N.json)은 그대로."""
    with _lock(job_dir):
        cur = load_viewers(job_dir)
        if "add" in op:
            have = set(cur)
            new = [e for e in op["add"] if e not in have]
            if len(cur) + len(new) > VIEWERS_MAX:
                raise ApiError("viewers_too_many", {"max": VIEWERS_MAX, "current": len(cur)})
            merged = sorted(have | set(new))
            if new:
                _write_viewers(job_dir, merged)
            return {"viewers": merged, "added": len(new), "existing": len(op["add"]) - len(new)}
        removed = op["remove"] in cur
        rest = [e for e in cur if e != op["remove"]]
        if removed:
            _write_viewers(job_dir, rest)
        return {"viewers": rest, "removed": removed}


# ---------------------------------------------------------------- 경로


def add_routes(app: FastAPI, *, store: JobStore, who: Callable[[Request], auth.Principal | None],
               precheck: Callable[..., None], lock: threading.Lock, quiz_llm: Callable[[], object] | None,
               version_of: Callable[[Path, int], str | None], gate_on: bool = False) -> None:  # fmt: skip
    """main.create_app 이 부른다. quiz_llm 이 None 이면 퀴즈는 늘 규칙 문제 (호출 0회).
    gate_on: 로그인이 켜진 서버. 꺼져 있으면 시청자 명단 주소를 만들지 않고 수강 현황 응답도 예전과 같다."""

    async def read_body(request: Request, limit: int = BODY_MAX_BYTES) -> bytes:
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > limit:
                raise ApiError("approve_body_too_large")
        return bytes(raw)

    def lecture_n(n: str) -> int:
        if not re.fullmatch(r"[0-9]{1,3}", n) or int(n) < 1:
            raise ApiError("lecture_not_found")
        return int(n)

    def editable(request: Request, meta: dict) -> bool:
        p = who(request)
        return p is None or auth.can_edit(meta, p)  # 로그인이 꺼진 서버는 누구나 (예전처럼)

    @app.post("/api/jobs/{job_id}/learning")
    async def set_learning(request: Request, job_id: str):
        """설정 바꾸기 (편집 권한: 문지기가 POST 를 소유자·관리자만 통과시킨다). 퀴즈를 켜면 바로 문제를 만들어 둔다."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d = store.job_dir(job_id)
        body = parse_settings(await read_body(request))

        def work() -> dict:
            with lock:  # 다른 job.json 쓰기와 겹치지 않게
                meta = store.meta(d)
                if meta.get("kind") == "example":
                    raise ApiError("bad_learning")
                new = {**settings_of(meta), **body}
                write_json_atomic(d / "job.json", {**meta, FIELD: new})
            if new["quiz"] and store.status(d).get("state") == "done":
                for i in range(1, 100):
                    try:
                        load_quiz(store, d, i, version_of(d, i), quiz_llm)
                    except ApiError:
                        break
            return {"job_id": job_id, FIELD: new}

        return await run_in_threadpool(work)

    @app.get("/api/jobs/{job_id}/lectures/{n}/learn")
    def get_learn(request: Request, job_id: str, n: str):
        """재생 화면이 쓰는 것: 설정, 문제(정답 없이), 내 기록. 퀴즈가 꺼져 있으면 questions 는 빈 목록."""
        d, k = store.job_dir(job_id), lecture_n(n)
        meta = store.meta(d)
        conf = settings_of(meta)
        _, duration = lecture_scenes(store, d, k)
        questions = public_questions(load_quiz(store, d, k, version_of(d, k), quiz_llm)) if conf["quiz"] else []
        rec = _record(d, k, user_key(who(request)))
        return {FIELD: conf, "questions": questions, "record": public_record(rec, duration), "can_edit": editable(request, meta)}

    @app.post("/api/jobs/{job_id}/lectures/{n}/watch")
    async def post_watch(request: Request, job_id: str, n: str):
        """본 곳 보고 {"position": 초}. 볼 수 있는 사람 누구나 (문지기가 이 경로만 보기 권한으로 통과시킨다)."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d, k = store.job_dir(job_id), lecture_n(n)
        body = parse_number_body(await read_body(request), {"position": float})

        def work() -> dict:
            conf = settings_of(store.meta(d))
            _, duration = lecture_scenes(store, d, k)
            ids = [q["id"] for q in (read_json(quiz_path(d, k)) or {}).get("questions", [])] if conf["quiz"] else None
            rec = update_watch(d, k, user_key(who(request)), float(body["position"]), duration, ids)
            return {"record": public_record(rec, duration)}

        return await run_in_threadpool(work)

    @app.post("/api/jobs/{job_id}/lectures/{n}/quiz/answer")
    async def post_answer(request: Request, job_id: str, n: str):
        """답 {"id": "s3", "choice": 0~3} → {"correct", "answer", "explain", "record"}."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d, k = store.job_dir(job_id), lecture_n(n)
        body = parse_number_body(await read_body(request), {"id": str, "choice": int})

        def work() -> dict:
            if not settings_of(store.meta(d))["quiz"]:
                raise ApiError("question_not_found")
            _, duration = lecture_scenes(store, d, k)
            quiz = load_quiz(store, d, k, version_of(d, k), quiz_llm)
            key = user_key(who(request))
            res = answer(d, k, key, quiz, body["id"], body["choice"], duration)
            return {**res, "record": public_record(_record(d, k, key), duration)}

        return await run_in_threadpool(work)

    @app.get("/api/jobs/{job_id}/learning/report")
    def get_report(request: Request, job_id: str):
        """수강 현황: 강의마다 사용자별 진행률·문제 점수·끝낸 시각. 편집 권한(소유자·관리자)만. 로그인이 켜진 서버는 시청자 명단(viewers)도."""
        d = store.job_dir(job_id)
        meta = store.meta(d)
        if not editable(request, meta):
            raise ApiError("job_not_found")
        lectures = read_json(subtitles.lectures_dir(d, _is_doc(store, d)) / "lectures.json") or {}
        count = len(lectures.get("lectures") or []) if isinstance(lectures.get("lectures"), list) else 0
        out = {FIELD: settings_of(meta), **report(store, d, count)}
        if gate_on:
            out["viewers"] = load_viewers(d)
        return out

    if not gate_on:
        return  # 로그인이 꺼진 서버: 이메일로 사람을 가릴 수 없다 (기록은 모두 "local"). 명단 주소는 없는 주소와 같다

    @app.post("/api/jobs/{job_id}/learning/viewers")
    async def post_viewers(request: Request, job_id: str):
        """시청자 명단 바꾸기 {"add": [이메일...]} | {"remove": 이메일} → {"viewers", ...}. 편집 권한(문지기가 GET 이 아닌 요청을 소유자·관리자만 통과시킨다).
        이메일은 본문에만 받는다 (주소에 넣으면 접속 기록에 남는다)."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d = store.job_dir(job_id)
        op = parse_viewers_body(await read_body(request, VIEWERS_BODY_MAX_BYTES))

        def work() -> dict:
            meta = store.meta(d)
            if not editable(request, meta):
                raise ApiError("job_not_found")
            if meta.get("kind") == "example":
                raise ApiError("bad_viewers")
            res = change_viewers(d, op)
            log.info("job %s viewers %s (%d)", job_id, "added" if "add" in op else "removed", len(res["viewers"]))  # 숫자만 (이메일은 남기지 않는다)
            return res

        return await run_in_threadpool(work)
