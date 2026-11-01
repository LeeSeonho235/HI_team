"""웹 진짜 실행의 흐름 A (PPT로 만들기). 업로드는 그대로 바로 mock 으로 만들고, 끝난 mock 작업의 input.pptx 로 새 real 작업을 만든다.

real_run.py(토큰, 해시, 하루 카운터, 상한)를 그대로 쓰고 여기에는 흐름 A 만의 것을 둔다:
  - 원본 mock 작업의 자격 (끝난 업로드 하나에서 real 은 한 번만: job.json 의 real_job. 첫 real 이 환불되면 다시 허용)
  - 예상 계산: 파이프라인 dry_run (외부 호출 0회). import·scenes 단계가 실제로 돌아 LibreOffice 가 뜨므로 임시 폴더에서만, 제한 시간 안에서만 한다
  - 지문: input.pptx 의 sha256 + SLIDE_IMAGES 설정값 (슬라이드 그림이 씬 수를 바꾸므로 예상과 실행이 같은 원본·같은 설정이어야 한다)
  - 실행 인자: explainer(설명형), 자막 burn 고정. allow_length_warning 은 서버가 고정 (흐름 B 와 같다)
"""

import hashlib
import json
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from api import subtitles
from api.jobs import INPUT_NAME, KIND_UPLOAD, JobStore, read_json, sha256_file, write_json_atomic
from api.uploads import ApiError
from core.config import get_settings
from pipeline import deck_to_video as d2v

STYLE, SUBTITLES = "explainer", subtitles.REAL  # v1 고정 (요청 본문에서 style 을 받지 않는다. 웹 mock 의 jobs.MOCK_STYLE 과 같다). 자막은 burn 고정


# ---------------------------------------------------------------- 원본 mock 작업의 자격


def check_source(store: JobStore, job_dir: Path) -> Path:
    """real 을 시작할 수 있는 원본인가. 아니면 real_source_invalid(reason). 원본의 input.pptx 경로를 돌려준다."""

    def no(reason: str) -> ApiError:
        return ApiError("real_source_invalid", {"reason": reason})

    meta = store.meta(job_dir)
    if store.kind(job_dir) != KIND_UPLOAD:
        raise no("example")
    if meta.get("mode") == "real":
        raise no("real_made")  # real 로 만든 작업을 다시 real 로 돌리지 않는다
    if store.status(job_dir).get("state") != "done":
        raise no("not_done")
    if meta.get("real_job"):
        raise no("already_real")  # 같은 원본에서는 한 번만 (환불된 경우에만 real_job 이 지워진다)
    pptx = job_dir / INPUT_NAME
    if pptx.is_symlink() or not pptx.is_file():
        raise no("input_missing")
    return pptx


def mark_real_job(job_dir: Path, meta: dict, real_job: str | None) -> None:
    out = {k: v for k, v in meta.items() if k != "real_job"}
    write_json_atomic(job_dir / "job.json", {**out, "real_job": real_job} if real_job else out)


# ---------------------------------------------------------------- 지문과 예상


def deck_digest(pptx: Path) -> str:
    """해시 입력의 `inputs`: 원본 sha256, SLIDE_IMAGES 설정값(파이프라인 import 가 읽는 것과 같은 함수), 고정한 style·자막."""
    info = {"input_sha256": sha256_file(pptx), "slide_images": bool(get_settings().slide_images), "style": STYLE, "subtitles": SUBTITLES}
    return hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()



def estimate_for_deck(pptx: Path, *, run_fn: Callable[..., dict], settings: d2v.DeckSettings, voice: str, max_scenes: int,
                      max_chars: int, timeout: float, slot: threading.Semaphore) -> dict:  # fmt: skip
    """진짜 실행 예상. 원본은 읽기만 하고(복사 없음) 파이프라인 출력은 임시 폴더에만 쓴다. 외부 호출은 0회 (dry_run 은 provider 를 만들기 전에 끝난다).

    제한 시간을 넘으면 estimate_timeout. 파이썬 스레드는 죽일 수 없어서, 일꾼이 끝나는 순간(LibreOffice 자체 제한 안) 임시 폴더를 지운다.
    일꾼이 끝나기 전에는 새 예상을 받지 않는다(slot 하나, busy)."""
    if not slot.acquire(blocking=False):
        raise ApiError("busy")
    tmp = Path(tempfile.mkdtemp(prefix="real-estimate-"))
    done = threading.Event()
    box: dict = {}

    def work() -> None:
        try:
            res = run_fn(pptx, tmp / "out", llm_mode="real", tts_mode="real", voice=voice, max_scenes=max_scenes, max_chars=max_chars,
                         yes=False, dry_run=True, say=lambda _m: None, settings=settings, style=STYLE, subtitles=SUBTITLES)  # fmt: skip
            box["est"] = res["estimate"]
        except BaseException as e:  # noqa: BLE001  (호출한 쪽에서 다시 던진다)
            box["err"] = e
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            slot.release()
            done.set()

    try:
        threading.Thread(target=work, name="real-estimate", daemon=True).start()
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        slot.release()
        raise
    if not done.wait(timeout):
        raise ApiError("estimate_timeout")
    if "err" in box:
        raise box["err"]
    return box["est"]


# ---------------------------------------------------------------- 실행 (새 real 작업의 스레드에서)


def tts_started(job_dir: Path) -> bool:
    """음성(lecture) 단계에 들어갔는가 (흐름 A 는 작업 폴더의 status.json). 들어간 뒤 실패하면 ElevenLabs 글자를 이미 썼을 수 있어 환불하지 않는다."""
    st = read_json(job_dir / "status.json") or {}
    return ((st.get("stages") or {}).get("lecture") or {}).get("state") not in (None, "pending")


def run_real(run_fn: Callable[..., dict], job_dir: Path, on_progress: Callable, *, settings: d2v.DeckSettings, real: dict) -> None:
    """real={voice, max_scenes, max_chars, confirm}. yes 는 항상 False 라 파이프라인의 확인(confirm)을 거친다."""
    run_fn(
        job_dir / INPUT_NAME, job_dir, llm_mode="real", tts_mode="real", voice=real["voice"], max_scenes=real["max_scenes"],
        max_chars=real["max_chars"], confirm=real["confirm"], allow_length_warning=True, yes=False, dry_run=False,
        on_progress=on_progress, say=lambda _m: None, settings=settings, style=STYLE, subtitles=SUBTITLES,
    )  # fmt: skip
