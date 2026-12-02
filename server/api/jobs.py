"""작업 저장과 실행. DB 없이 파일 기반: <JOBS_DIR>/<job_id>/{input.pptx, job.json, status.json, 1_import ...}.

원천은 status.json(파이프라인이 단계마다 원자적으로 갱신)이고 job.json 은 표시 이름과 생성 시각만 담는다.
실행은 스레드 하나(렌더는 이미 Remotion 자식 프로세스라 파이썬 쪽은 기다리기만 한다). 서버는 프로세스 하나만 가정한다.
기본 실행은 mock 이다: 이 파일이 run_deck_to_video 에 넘기는 인자는 mock 으로 고정돼 있다 (자동 진짜 실행과 관리자 진짜 실행은 켰을 때만 api/real_run.py 가 따로 실행한다).
흐름 B(자료 → 목차 → 영상, job.json 의 flow: "doc")의 폴더와 실행은 api/doc_flow.py.
"""

import hashlib
import json
import logging
import os
import re
import threading
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from api import player_preview
from api import subtitles
from api.settings import ApiSettings
from api.thumbnail import thumb_file
from api.uploads import JOB_ID_RE, ApiError
from core import proc
from pipeline import deck_to_video as d2v
from pipeline import outline_to_video as o2v
from pipeline.edit_scene import apply_glossary_edit, apply_scene_edit
from pipeline.script_gen import ScriptGenError, ScriptInputError, ScriptLimitError

# 실패 메시지 원문을 api.log 에 남기는 오류: 메시지가 씬 번호·위반 종류·작업 폴더 경로뿐이다 (대본·원문 본문 없음).
# 다른 오류는 메시지에 원문·응답 조각이 들어갈 수 있어 지금처럼 클래스 이름(과 reason)만 남긴다.
LOGGED_MESSAGE_ERRORS = (ScriptGenError, ScriptInputError, ScriptLimitError)

log = logging.getLogger("api.jobs")

INPUT_NAME = "input.pptx"
MOCK_STYLE = "explainer"  # 웹 mock 실행(흐름 A)의 화면 스타일. 서버 상수이고 요청에서는 받지 않는다 (진짜 실행도 deck_real.STYLE 로 explainer)
LECTURE_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}\.mp4$")
STATE_KEYS = ("pending", "running", "done", "failed")
THUMB_WAIT_SEC = 35.0  # 같은 작업의 앞선 썸네일을 기다리는 최대 시간 (썸네일 제한 시간 30초보다 조금 길게)
EDIT_PENDING_NAME = ".edit_pending.json"  # 씬 수정을 시작하기 전 3_script/scenes.json 복사본 (서버가 끊겼을 때 되돌리는 용도)
FLOW_DECK, FLOW_DOC = "deck", "doc"
KIND_UPLOAD, KIND_EXAMPLE = "upload", "example"  # example = 서버 관리자가 register_result 로 등록한 미리 만든 결과
SECTION_MAX_LEN, SECTION_MAX_COUNT = 80, 60
RunFn = Callable[..., dict]
ProgressFn = Callable[[str, str, dict], None]
WorkFn = Callable[[Path, ProgressFn], None]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def clean_sections(raw: object) -> list[str]:
    """강의의 섹션 이름(= 슬라이드 제목) 목록. 문자열만, 제어문자 제거, 길이·개수 제한. 본문·글머리·대본은 여기 오지 않는다."""
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if isinstance(item, str):
            text = "".join(c for c in item if unicodedata.category(c)[0] != "C").strip()
            if text:
                out.append(text[:SECTION_MAX_LEN])
    return out[:SECTION_MAX_COUNT]


def version_query_urls(body: object) -> object:
    """로그인이 꺼진 서버(서명 없음)의 응답에만: 영상 주소 뒤에 ?v=<video_version> 을 붙인다.

    서명이 없으면 주소가 늘 같아서, 다시 만들어 덮어쓴 직후 브라우저 캐시(영상만 5분)의 옛 영상이 나올 수 있다.
    서명 주소에는 붙이지 않는다 (UrlSigner.valid 가 exp·sig 두 개만 받는다). 응답을 내보내기 직전에만 부른다."""
    if isinstance(body, dict):
        for kind in ("video", "preview"):  # 재생바 미리보기 그림(api/player_preview.py)도 영상을 다시 만들면 바뀐다
            url, version = body.get(f"{kind}_url"), body.get(f"{kind}_version")
            if isinstance(url, str) and isinstance(version, str) and "?" not in url:
                body[f"{kind}_url"] = f"{url}?v={version}"
        for v in body.values():
            version_query_urls(v)
    elif isinstance(body, list):
        for v in body:
            version_query_urls(v)
    return body


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def mock_settings() -> d2v.DeckSettings:
    """키 없는 설정. 환경변수에 키가 있어도 파이프라인에는 넘기지 않는다 (init 값이 환경변수보다 우선)."""
    return d2v.DeckSettings(_env_file=None, anthropic_api_key=None, elevenlabs_api_key=None)


def initial_status(input_sha: str) -> dict:
    blank = {k: None for k in d2v.STAGE_KEYS}
    blank.update(state="pending", reused=False)
    return {"version": d2v.STATUS_VERSION, "input_sha256": input_sha, "input_name": INPUT_NAME,
            "stage": d2v.STAGES[0], "state": "pending", "updated_at": now_iso(),
            "stages": {s: dict(blank) for s in d2v.STAGES}}  # fmt: skip


class JobStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def job_dir(self, job_id: str) -> Path:
        """검증된 job 폴더. 형식이 틀리거나 JOBS_DIR 밖이거나 심볼릭 링크면 job_not_found."""
        if not isinstance(job_id, str) or not JOB_ID_RE.match(job_id):
            raise ApiError("job_not_found")
        path = self.root / job_id
        if path.is_symlink() or not path.is_dir() or path.resolve().parent != self.root.resolve():
            raise ApiError("job_not_found")
        return path

    def all_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return [e.name for e in os.scandir(self.root) if JOB_ID_RE.match(e.name) and e.is_dir(follow_symlinks=False)]

    def status(self, job_dir: Path) -> dict:
        st = read_json(job_dir / "status.json")
        if st is None:
            return {"state": "failed", "stage": None, "stages": {}, "error": "status_unreadable", "updated_at": None}
        return st

    def meta(self, job_dir: Path) -> dict:
        return read_json(job_dir / "job.json") or {}

    def flow(self, job_dir: Path) -> str:
        """deck(PPT → 영상) | doc(자료 → 목차 → 영상과 PPT)."""
        return FLOW_DOC if self.meta(job_dir).get("flow") == FLOW_DOC else FLOW_DECK

    def failed_scene(self, job_dir: Path, st: dict) -> dict | None:
        """대본 만들기가 실패했을 때 어느 장면인지: {"scene_index": 0부터, "slide": PPT 슬라이드 번호 또는 None}. 숫자만 돌려준다.

        errors.json 의 첫 오류에서 scene_index 하나만 읽고 (다른 내용은 읽어도 싣지 않는다), PPT 작업은 2_scenes/plan.json 의
        scene_indexes 로 슬라이드 번호를 찾는다. 대본 실패가 아니거나 읽을 수 없으면 None.
        """
        if st.get("state") != "failed" or not any(
            isinstance(v, dict) and v.get("error") == "script_gen_failed" for v in (st.get("stages") or {}).values()
        ):
            return None
        doc = self.flow(job_dir) == FLOW_DOC
        base = job_dir / "video" if doc else job_dir
        errors = (read_json(base / (o2v if doc else d2v).STAGE_DIRS["script"] / "errors.json") or {}).get("errors")
        entry = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
        idx = entry.get("scene_index")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
            return None
        slide = None
        if not doc:
            for sl in (read_json(job_dir / d2v.STAGE_DIRS["scenes"] / "plan.json") or {}).get("slides") or []:
                if isinstance(sl, dict) and idx in (sl.get("scene_indexes") or []) and isinstance(sl.get("index"), int):
                    slide = sl["index"]
                    break
        return {"scene_index": idx, "slide": slide}

    def edit_scenes_path(self, job_dir: Path) -> Path:
        """씬 수정이 고치는 scenes.json: 흐름 A 는 <작업>/3_script, 흐름 B 는 <작업>/video/2_script."""
        if self.flow(job_dir) == FLOW_DOC:
            return job_dir / "video" / o2v.STAGE_DIRS["script"] / "scenes.json"
        return job_dir / d2v.STAGE_DIRS["script"] / "scenes.json"

    def edit_lock_path(self, job_dir: Path) -> Path:
        return (job_dir / "video" if self.flow(job_dir) == FLOW_DOC else job_dir) / "edits" / ".lock"

    def kind(self, job_dir: Path) -> str:
        return KIND_EXAMPLE if self.meta(job_dir).get("kind") == KIND_EXAMPLE else KIND_UPLOAD

    def mode(self, job_dir: Path) -> str:
        """표시용: example(관리자가 등록한 예시) | real(진짜 Claude·음성으로 시작한 작업) | mock."""
        if self.kind(job_dir) == KIND_EXAMPLE:
            return "example"
        return "real" if self.meta(job_dir).get("mode") == "real" else "mock"

    def mark_failed(self, job_dir: Path, code: str) -> None:
        """진행 중이던 단계(없으면 첫 단계)를 failed(code)로 바꾼다."""
        st = read_json(job_dir / "status.json")
        if st is None or st.get("state") == "done":
            return
        stages = st.get("stages", {})
        order = list(stages) or list(d2v.STAGES)  # 흐름마다 단계가 다르다 (status.json 의 순서를 따른다)
        target = next((s for s in order if stages.get(s, {}).get("state") == "running"), None)
        target = target or next((s for s in order if stages.get(s, {}).get("state") == "pending"), order[-1])
        if any(stages.get(s, {}).get("state") == "failed" for s in order):
            st["state"] = "failed"
        else:
            stages.setdefault(target, {}).update(state="failed", finished_at=now_iso(), error=code)
            st.update(stage=target, state="failed")
        st["updated_at"] = now_iso()
        write_json_atomic(job_dir / "status.json", st)

    def mark_cancelled(self, job_dir: Path) -> None:
        """사용자가 취소한 작업: 진행 중이던 단계를 failed(cancelled)로 남긴다. 파이프라인이 먼저 다른 코드로 failed 를 썼으면 그 코드를 cancelled 로 바꾼다.
        이미 done 이면 그대로 둔다 (취소가 끝나기 전에 영상이 다 만들어진 경우)."""
        st = read_json(job_dir / "status.json")
        if st is None or st.get("state") == "done":
            return
        stages = st.get("stages", {})
        order = list(stages) or list(d2v.STAGES)
        target = next((s for s in order if stages.get(s, {}).get("state") == "failed"), None)
        target = target or next((s for s in order if stages.get(s, {}).get("state") == "running"), None)
        target = target or next((s for s in order if stages.get(s, {}).get("state") == "pending"), order[-1])
        stages.setdefault(target, {}).update(state="failed", finished_at=now_iso(), error="cancelled")
        st.update(stage=target, state="failed", updated_at=now_iso())
        write_json_atomic(job_dir / "status.json", st)

    def failed_code(self, st: dict) -> str | None:
        """멈춘 단계의 오류 코드 (짧은 식별자만)."""
        for rec in (st.get("stages") or {}).values():
            if isinstance(rec, dict) and rec.get("state") == "failed" and isinstance(rec.get("error"), str) and re.fullmatch(r"[a-z_]{1,64}", rec["error"]):
                return rec["error"]
        return None

    def reset_deck_for_retry(self, job_dir: Path) -> None:
        """흐름 A 다시 시도: failed·running 단계를 pending 으로 되돌린다 (끝난 단계는 파이프라인이 inputs_key 로 재사용한다)."""
        st = read_json(job_dir / "status.json") or {}
        for rec in (st.get("stages") or {}).values():
            if isinstance(rec, dict) and rec.get("state") in ("failed", "running"):
                rec.update(state="pending", error=None, finished_at=None)
        st.update(state="pending", updated_at=now_iso())
        st.pop("error", None)
        write_json_atomic(job_dir / "status.json", st)

    def sweep_interrupted(self) -> list[str]:
        """서버 시작 시: running/pending 으로 남은 작업은 이 프로세스가 돌리지 않으므로 failed(interrupted).
        씬 수정(edit.state: running)이 끊긴 작업은 영상이 이미 있으므로 failed 가 아니라 done 으로 되돌린다 (수정만 interrupted)."""
        fixed = []
        for job_id in self.all_ids():
            d = self.root / job_id
            st = self.status(d)
            if (st.get("edit") or {}).get("state") == "running":
                self.finish_edit_failed(d, None, "interrupted")
                fixed.append(job_id)
            elif st.get("state") in ("pending", "running"):
                self.mark_failed(d, "interrupted")
                fixed.append(job_id)
        return fixed

    def start_edit_record(self, job_dir: Path, scene: int) -> dict:
        """수정을 시작하기 전: 되돌릴 상태(status.json 원본)를 돌려주고, edit 를 running 으로 기록하고, scenes.json 을 백업한다.
        202 를 돌려주기 전에 불러서, 화면의 첫 폴링에서 edit 가 running 으로 보이게 한다."""
        saved = read_json(job_dir / "status.json") or {}
        scenes = self.edit_scenes_path(job_dir)
        pending = job_dir / EDIT_PENDING_NAME
        pending.write_bytes(scenes.read_bytes())
        running = {**saved, "edit": {**(saved.get("edit") or {}), "state": "running", "scene": scene,
                                     "started_at": now_iso(), "finished_at": None, "error": None}}  # fmt: skip
        if self.flow(job_dir) == FLOW_DOC:
            # 흐름 A 는 edit_scene 이 이 파일의 state 를 running 으로 바꾼다. B 는 edit_scene 이 video/status.json 만 쓰므로 여기서 같이 맞춘다
            # (고치는 동안 영상 받기가 닫히고, 목차 저장과 승인이 not_in_review 로 막힌다)
            stages = {**(saved.get("stages") or {})}
            stages["lecture"] = {**stages.get("lecture", {}), "state": "running", "error": None}
            running = {**running, "state": "running", "stage": "lecture", "stages": stages, "updated_at": now_iso()}
        write_json_atomic(job_dir / "status.json", running)
        return saved

    def finish_edit_failed(self, job_dir: Path, saved: dict | None, code: str) -> None:
        """수정이 실패하거나 끊겼을 때: 작업 state 를 done 으로 되돌리고 edit 에는 실패 코드만 남긴다.
        영상(/video)과 PPT 받기는 state 가 done 이어야 나가므로, 고치기 전 영상이 그대로 보이게 한다.
        saved 가 없으면(서버 재시작) 지금 status.json 의 단계를 done 으로 돌린다. scenes.json 은 백업으로 되돌린다 (edit_scene 이 이미 했으면 같은 내용)."""
        pending = job_dir / EDIT_PENDING_NAME
        scenes = self.edit_scenes_path(job_dir)
        if pending.is_file() and not pending.is_symlink() and scenes.is_file() and not scenes.is_symlink():
            tmp = scenes.with_name(scenes.name + ".tmp")
            tmp.write_bytes(pending.read_bytes())
            os.replace(tmp, scenes)
        pending.unlink(missing_ok=True)
        self.edit_lock_path(job_dir).unlink(missing_ok=True)  # 끊긴 수정이 남긴 잠금
        now = read_json(job_dir / "status.json") or {}
        base = saved if saved is not None else now
        edit = {**(now.get("edit") or {}), "state": "failed", "finished_at": now_iso(), "error": code}
        stages = {k: {**v, "state": "done", "error": None} if isinstance(v, dict) else v for k, v in (base.get("stages") or {}).items()}
        write_json_atomic(job_dir / "status.json", {**base, "stages": stages, "state": "done", "updated_at": now_iso(), "edit": edit})
        video = job_dir / "video" / "status.json"
        if self.flow(job_dir) == FLOW_DOC and video.is_file() and not video.is_symlink():
            # 흐름 B: edit_scene 은 video/status.json 의 lecture 를 failed(또는 끊기면 running)로 남긴다. 그대로면 같은 영상을 다시 고칠 수 없다
            vs = read_json(video) or {}
            if vs.get("stages"):
                vstages = {k: {**v, "state": "done", "error": None} if isinstance(v, dict) else v for k, v in vs["stages"].items()}
                write_json_atomic(video, {**vs, "stages": vstages, "state": "done", "updated_at": now_iso()})

    def finish_edit_ok(self, job_dir: Path) -> None:
        (job_dir / EDIT_PENDING_NAME).unlink(missing_ok=True)
        if self.flow(job_dir) == FLOW_DOC:  # 흐름 A 는 edit_scene 이 이미 done 으로 써 두었다 (바이트 그대로 둔다)
            now = read_json(job_dir / "status.json") or {}
            stages = {k: {**v, "state": "done", "error": None} if isinstance(v, dict) else v for k, v in (now.get("stages") or {}).items()}
            edit = {**(now.get("edit") or {}), "state": "done", "finished_at": now_iso(), "error": None}
            write_json_atomic(job_dir / "status.json", {**now, "stages": stages, "state": "done", "updated_at": now_iso(), "edit": edit})

    def lecture_file(self, job_dir: Path, n: int, subdir: str = d2v.STAGE_DIRS["lecture"]) -> Path:
        """lectures.json 에 있는 n 번째(1부터) 강의의 mp4. 이름 형식, 심볼릭 링크, 폴더 밖을 거절한다."""
        lectures_dir = job_dir / subdir
        if self.status(job_dir).get("state") != "done" or lectures_dir.is_symlink():
            raise ApiError("lecture_not_found")
        if job_dir.resolve() not in lectures_dir.resolve().parents:  # 중간 폴더(video/)가 링크여도 작업 폴더 밖으로 못 나간다
            raise ApiError("lecture_not_found")
        data = read_json(lectures_dir / "lectures.json")
        items = data.get("lectures") if data else None
        if not isinstance(items, list) or not 1 <= n <= len(items) or not isinstance(items[n - 1], dict):
            raise ApiError("lecture_not_found")
        name = items[n - 1].get("file")
        if not isinstance(name, str) or not LECTURE_FILE_RE.match(name):
            raise ApiError("lecture_not_found")
        path = lectures_dir / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != lectures_dir.resolve():
            raise ApiError("lecture_not_found")
        return path

    def lecture_version(self, job_dir: Path, n: int, *subdir: str) -> str | None:
        """n 번째 강의 mp4 의 버전 (파일 수정 시각 ns + 크기, 16진수). 다시 만들어 같은 이름으로 덮어써도 바뀐다. 파일이 없으면 None."""
        try:
            s = self.lecture_file(job_dir, n, *subdir).stat()
        except (ApiError, OSError):
            return None
        return f"{s.st_mtime_ns:x}-{s.st_size:x}"

    def add_video_versions(self, job_dir: Path, lectures: object, *subdir: str) -> None:
        """강의 목록(응답의 dict 목록)에 "video_version" 을 넣는다. 화면은 이 값이 바뀔 때만 <video> 를 새로 만든다 (서명만 바뀌면 그대로)."""
        for lec in lectures if isinstance(lectures, list) else []:
            if isinstance(lec, dict) and isinstance(lec.get("n"), int) and isinstance(lec.get("video_url"), str):
                version = self.lecture_version(job_dir, lec["n"], *subdir)
                if version:
                    lec["video_version"] = version

    def add_player_info(self, job_id: str, job_dir: Path, lectures: object, *subdir: str) -> None:
        """강의 목록에 재생바용 장면 경계(chapters)와, 지금 영상에 맞는 미리보기 그림이 있으면 그 주소·정보를 넣는다 (api/player_preview.py)."""
        lectures_dir = job_dir / (subdir[0] if subdir else d2v.STAGE_DIRS["lecture"])
        if lectures_dir.is_symlink() or job_dir.resolve() not in lectures_dir.resolve().parents:
            return
        player_preview.add_to_lectures(lectures, lectures_dir, job_id, lambda n: self.lecture_version(job_dir, n, *subdir))

    def result_summary(self, job_id: str, job_dir: Path) -> dict | None:
        """deck_result.json 에서 숫자·코드와 강의별 섹션 이름만 골라 쓴다 (경로, 입력 해시, 씬 제목, 본문은 뺀다)."""
        res = read_json(job_dir / "deck_result.json")
        if res is None:
            return None
        st = res.get("stages", {})
        lectures = []
        for i, lec in enumerate(res.get("lectures", []), 1):
            lectures.append({
                "n": i,
                "duration_sec": lec.get("duration_sec"),
                "scene_count": len(lec.get("scenes", [])),
                "section_count": len(lec.get("sections", [])),
                "sections": clean_sections(lec.get("sections")),
                "templates": [s.get("template") for s in lec.get("scenes", [])],
                "warning_count": lec.get("warning_count"),
                "video_url": f"/api/jobs/{job_id}/lectures/{i}/video",
            })  # fmt: skip
        return {
            "slide_count": st.get("import", {}).get("slide_count"),
            "scene_count": st.get("scenes", {}).get("scene_count"),
            "skipped_slides": st.get("scenes", {}).get("skipped_slides"),
            "warning_count": st.get("scenes", {}).get("warning_count"),
            "templates": st.get("scenes", {}).get("templates"),
            "themes": st.get("scenes", {}).get("themes"),
            "lecture_count": len(lectures),
            "total_duration_sec": res.get("total_duration_sec"),
            "mode": {"llm": res.get("calls", {}).get("llm", {}).get("mode"), "tts": res.get("calls", {}).get("tts", {}).get("mode")},
            "elapsed_sec": res.get("elapsed_sec"),
            # PPT 받기: 장면 마지막 화면 + 노트에 대본 (받을 때 만든다, api/deck_frames_pptx.py). 예시 결과는 받지 않는다
            "pptx": {"slides": sum(lec["scene_count"] for lec in lectures), "url": f"/api/jobs/{job_id}/deck.pptx"}
            if lectures and self.kind(job_dir) != KIND_EXAMPLE else None,
            "lectures": lectures,
        }  # fmt: skip

    def recent(self, limit: int | None = 20, scope: Callable[[dict], str | None] | None = None, extra: Callable[[dict], dict] | None = None) -> list[dict]:
        """최근 limit 개 + 예시 결과(항상 포함: 최근 업로드가 많아도 밀려나지 않게. 예시는 관리자가 등록한 소수). limit 이 None 이면 전부.
        scope 가 있으면(로그인이 켜진 서버) job.json 으로 이 사용자에게 보이는 작업만 남기고 줄마다 scope(mine|public|other)를 붙인다. 없으면 예전과 같다.
        extra 가 있으면 job.json 으로 만든 칸을 줄마다 더한다 (로그인이 켜진 서버의 visibility, owner)."""
        dirs = []
        for job_id in self.all_ids():
            try:
                dirs.append((os.stat(self.root / job_id).st_mtime, job_id))
            except OSError:
                continue
        rows = []
        for _, job_id in sorted(dirs, reverse=True):
            d = self.root / job_id
            st, meta = self.status(d), self.meta(d)
            seen = scope(meta) if scope else None
            if scope and seen is None:
                continue
            rows.append({**({"scope": seen} if scope else {}), "job_id": job_id, "name": meta.get("display_name", ""), "state": st.get("state"),
                         "kind": self.kind(d), "mode": self.mode(d), "flow": self.flow(d), "created_at": meta.get("created_at"), "updated_at": st.get("updated_at"),
                         **(extra(meta) if extra else {}),
                         **({"thumb_url": f"/api/jobs/{job_id}/thumb"} if thumb_file(d) else {})})  # fmt: skip  (썸네일이 있을 때만 키가 생긴다)
        examples = [r for r in rows if r["kind"] == KIND_EXAMPLE][:limit]
        uploads = [r for r in rows if r["kind"] != KIND_EXAMPLE][:limit]
        return sorted(uploads + examples, key=lambda j: j["created_at"] or "", reverse=True)


class JobManager:
    def __init__(self, settings: ApiSettings, run_fn: RunFn = d2v.run_deck_to_video,
                 video_fn: RunFn = o2v.run_outline_to_video, edit_fn: RunFn = apply_scene_edit, tts_fn: Callable | None = None,
                 glossary_fn: RunFn = apply_glossary_edit, thumb_fn: Callable[[Path], object] | None = None) -> None:  # fmt: skip
        self.settings = settings
        self.thumb_fn = thumb_fn  # 영상이 완성된 작업의 썸네일 (api/thumbnail.py). 없으면 만들지 않는다 (테스트 기본). 실패해도 작업은 성공이다
        self.tts_fn = tts_fn  # 진짜 음성 수정의 provider 를 만드는 함수(DeckSettings -> TTSProvider). 없으면 api.real_run.make_real_tts. 테스트는 가짜를 넣는다
        self.edit_fn = edit_fn  # 씬 수정 (api/scene_edit.py). 테스트는 가짜 렌더러를 넣은 것을 준다
        self.glossary_fn = glossary_fn  # 읽는 법 수정 (api/pronunciation.py). 테스트는 가짜 렌더러를 넣은 것을 준다
        self.store = JobStore(settings.resolved_jobs_dir())
        self.run_fn = run_fn  # deck 흐름
        self.video_fn = video_fn  # 흐름 B 의 승인 뒤 단계
        self._lock = threading.Lock()
        self._active: dict[str, threading.Thread] = {}
        self._cancellable: set[str] = set()  # 취소할 수 있는 실행 (대본 수정·읽는 법 수정은 빠진다)
        self._progress: dict[str, dict] = {}
        self._thumbs: dict[str, threading.Thread] = {}  # 슬롯을 돌려준 뒤 썸네일을 만드는 중인 스레드 (슬롯과 별개. 삭제가 기다리고, 같은 작업의 썸네일은 한 번에 하나)
        self._thumb_stop: set[str] = set()  # 삭제가 기다리는 작업: 썸네일 스레드의 재생바 미리보기가 다음 묶음 전에 멈춘다

    # --- 동시 실행 상한 (큐 없음: 가득 차면 busy)
    def running_count(self) -> int:
        with self._lock:
            return len(self._active)

    def is_busy(self) -> bool:
        return self.running_count() >= self.settings.max_running_jobs

    def is_active(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._active

    def progress(self, job_id: str) -> dict | None:
        with self._lock:
            return dict(self._progress[job_id]) if job_id in self._progress else None

    def cancel(self, job_id: str) -> bool:
        """실행 중인 작업을 취소한다: 취소 표시를 세우고 돌고 있는 렌더·ffmpeg 자손을 죽인다 (스레드가 정리하고 슬롯을 놓는다).
        취소할 수 없는 실행(대본 수정 등)이거나 돌고 있지 않으면 False."""
        with self._lock:
            if job_id not in self._active or job_id not in self._cancellable:
                return False
        return proc.cancel_group(job_id)

    def start(self, job_id: str, work: WorkFn | None = None, *, cancellable: bool = True) -> None:
        """슬롯을 잡고 스레드를 시작한다. 가득 차 있으면 busy. work 가 없으면 deck 흐름(run_fn)을 돌린다."""
        with self._lock:
            if len(self._active) >= self.settings.max_running_jobs:
                raise ApiError("busy")
            proc.open_group(job_id)
            if cancellable:
                self._cancellable.add(job_id)
            t = threading.Thread(target=self._guard, args=(job_id, work or self._run_deck), name=f"job-{job_id[:8]}", daemon=True)
            self._active[job_id] = t
        t.start()

    def deck_work(self) -> WorkFn:
        """흐름 A 의 기본(mock) 실행 함수. 다시 시도가 같은 일을 감싸서 쓴다."""
        return self._run_deck

    def wait_idle(self, timeout: float = 30) -> bool:
        """테스트와 종료 처리용: 실행 중인 스레드가 끝나길 기다린다."""
        with self._lock:
            threads = list(self._active.values())
        for t in threads:
            t.join(timeout)
        return not any(t.is_alive() for t in threads)

    def wait_stopped(self, job_id: str, timeout: float) -> bool:
        """이 작업의 러너 스레드가 끝나길 최대 timeout 초 기다린다 (작업 삭제용). 끝났거나 돌고 있지 않았으면 True."""
        with self._lock:
            t = self._active.get(job_id)
        if t is not None:
            t.join(timeout)
            if t.is_alive():
                return False
            with self._lock:  # join 이 끝나도 finally 의 슬롯 반납이 막 끝난 참이다: 같은 스레드가 아직 남아 있으면 기다린 것이 아니다
                if self._active.get(job_id) is t:
                    return False
        with self._lock:  # 슬롯을 돌려준 뒤 썸네일을 만드는 스레드도 끝나길 기다린다 (지운 폴더에 파일을 만들지 않게)
            th = self._thumbs.get(job_id)
        if th is not None:
            with self._lock:
                self._thumb_stop.add(job_id)
            try:
                th.join(timeout)
            finally:
                with self._lock:
                    self._thumb_stop.discard(job_id)
            return not th.is_alive()
        return True

    def thumb_running(self, job_id: str) -> bool:
        """영상이 완성된 뒤 썸네일·재생바 미리보기를 만드는 중인가 (결과 화면이 미리보기를 조금 뒤에 다시 묻게)."""
        with self._lock:
            return job_id in self._thumbs

    def thumb_wanted(self, job_id: str) -> bool:
        """썸네일 스레드가 하던 일(재생바 미리보기)을 이어 가도 되는가: 삭제가 기다리는 중이 아니다."""
        with self._lock:
            return job_id not in self._thumb_stop

    def _run_deck(self, job_dir: Path, on_progress: ProgressFn) -> None:
        # 인자가 고정이다: mock, 확인 단계 우회 없음(yes=False 이지만 mock 이라 묻지 않는다), 키 없는 설정, provider 직접 주입 없음
        self.run_fn(
            job_dir / INPUT_NAME, job_dir, llm_mode="mock", tts_mode="mock", voice=None, yes=False, dry_run=False,
            on_progress=on_progress, say=lambda _m: None, settings=mock_settings(),
            style=MOCK_STYLE,
            **subtitles.run_kwargs(self.store.meta(job_dir)),  # 업로드에서 고른 자막(file, burn)만. off 면 빈 dict 라 인자가 자막 전과 같다
        )  # fmt: skip

    def _guard(self, job_id: str, work: WorkFn) -> None:
        """work 를 돌리고, 실패하면 status.json 을 failed 로 남기고, 끝나면 슬롯을 돌려준다."""
        job_dir = self.store.root / job_id

        def on_progress(stage: str, state: str, info: dict) -> None:
            with self._lock:
                self._progress[job_id] = {"stage": stage, "state": state, **{k: v for k, v in info.items() if isinstance(v, int | bool)}}
            proc.check_cancelled()  # 단계 사이에서도 취소 표시를 본다

        want_thumb = False
        prev: threading.Thread | None = None
        proc.bind(job_id)
        try:
            work(job_dir, on_progress)
        except BaseException as e:  # noqa: BLE001  (스레드가 조용히 죽지 않게. 메시지는 남기지 않는다)
            code = getattr(e, "code", None)
            code = code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,64}", code) else None
            reason = getattr(e, "reason", "")  # ScenesGenError 의 한 줄 사유 (개수·필드 경로만. 글 내용은 없다)
            if isinstance(e, LOGGED_MESSAGE_ERRORS):  # 예: "씬 3 대본 생성 실패, 중단합니다 (marker_set, length_out_of_range). …/errors.json 참고"
                reason = str(e)
            log.warning("job %s failed: %s%s", job_id, type(e).__name__, f" ({reason[:500]})" if isinstance(reason, str) and reason else "")
            st = self.store.status(job_dir)
            if st.get("state") != "failed":
                self.store.mark_failed(job_dir, code or "unexpected_error")
        else:
            log.info("job %s step finished", job_id)
            want_thumb = self.thumb_fn is not None and not proc.is_cancelled(job_id) and self.store.status(job_dir).get("state") == "done"
        finally:
            if proc.is_cancelled(job_id):
                self.store.mark_cancelled(job_dir)  # 어떤 코드로 멈췄든 사용자가 취소한 작업은 cancelled 로 남긴다
            proc.bind(None)
            proc.close_group(job_id)
            with self._lock:
                self._cancellable.discard(job_id)
                self._active.pop(job_id, None)  # 썸네일보다 먼저: status 가 done 이 된 뒤 곧바로 다음 수정이 시작될 수 있다
                self._progress.pop(job_id, None)
                if want_thumb:  # 같은 잠금 안에서 등록한다: 슬롯이 비었는데 썸네일 스레드도 안 보이는 틈이 없다 (삭제가 그 사이에 지우지 않게)
                    prev = self._thumbs.get(job_id)
                    self._thumbs[job_id] = threading.current_thread()
        if want_thumb:
            self._make_thumb(job_id, job_dir, prev)

    def _make_thumb(self, job_id: str, job_dir: Path, prev: threading.Thread | None) -> None:
        """슬롯을 돌려준 뒤 썸네일을 만든다. 실패해도 작업은 성공이다. 이 사이에 다음 수정이 시작돼도 안전하다:
        같은 작업의 이전 썸네일이 끝나길 먼저 기다리고(thumb.tmp.jpg 를 같이 쓰지 않게), 이 작업이 다시 done 이 아니면 만들지 않는다."""
        me = threading.current_thread()
        try:
            if prev is not None and prev is not me:
                prev.join(THUMB_WAIT_SEC)
            if self.thumb_fn is not None and job_dir.is_dir() and self.store.status(job_dir).get("state") == "done":
                self.thumb_fn(job_dir)
        except Exception as e:  # noqa: BLE001  (썸네일이 작업을 실패시키지 않게)
            log.info("job %s thumbnail failed: %s", job_id, type(e).__name__)
        finally:
            with self._lock:
                if self._thumbs.get(job_id) is me:
                    del self._thumbs[job_id]
