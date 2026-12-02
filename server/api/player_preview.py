"""재생바 미리보기: 강의 영상에서 일정 간격으로 작은 화면(256×144)을 뽑아 한 장(스프라이트)으로 합치고, 장면 경계를 알려 준다.

- 영상이 완성되면(대본 수정·도우미 적용으로 다시 만든 뒤에도) 카드 썸네일과 같은 자리(JobManager 의 thumb_fn)에서 부른다.
  실패해도 작업은 성공이다: 이 모듈은 어떤 오류도 작업 쪽으로 보내지 않는다. 그림이 없으면 화면은 시간 글자만 보여 준다.
- 강의마다 lectures.json 옆에 preview_N.jpg(스프라이트)와 preview_N.json(간격·장수·칸 수·영상 버전)을 둔다.
  json 을 마지막에 쓰고, 그 안의 영상 버전이 지금 영상과 같을 때만 내보낸다: 옛 그림이 새 영상에 붙어 나가지 않는다.
  새로 만들기 전에 그 강의의 옛 파일을 먼저 지운다.
- 낱장 대신 한 장으로 합치는 이유: 주소 하나(로그인 서버의 서명도 하나), 요청 한 번이라 처음 마우스를 올릴 때부터 바로 보인다.
- ffmpeg 는 렌더러에 들어 있는 것(`npx remotion ffmpeg`)이다. fps·tile·select 필터가 없어 -ss 로 한 장씩 뽑되,
  한 번 실행에 BATCH 장씩 입력을 여러 개 열어 같이 뽑는다 (한 장씩 따로 실행하면 실행마다 1.5초가 더 든다). 외부 서비스 호출은 없다.
"""

import json
import logging
import math
import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from api.thumbnail import RENDERER_DIR
from core.proc import run_limited

log = logging.getLogger("api.player_preview")

WIDTH, HEIGHT = 256, 144
BASE_INTERVAL_SEC = 2.0
MAX_FRAMES = 300  # 긴 영상은 간격을 넓힌다 (1시간이면 12초마다). 스프라이트가 너무 커지지 않게
COLS = 10
BATCH = 12  # ffmpeg 한 번에 뽑는 장수 (공용 서버를 오래 붙잡지 않게, 삭제가 기다리는 10초 안에 한 묶음이 끝나게)
TIMEOUT_SEC = 60.0  # 한 묶음의 제한 시간
QUALITY = 70
Runner = Callable[..., object]


def sprite_name(n: int) -> str:
    return f"preview_{n}.jpg"


def meta_name(n: int) -> str:
    return f"preview_{n}.json"


def plan(duration: float) -> tuple[float, int]:
    """(간격 초, 장수). 2초마다, 300장을 넘으면 간격을 넓힌다. 길이를 모르면 (0, 0)."""
    if not isinstance(duration, int | float) or not math.isfinite(duration) or duration <= 0:
        return 0.0, 0
    interval = max(BASE_INTERVAL_SEC, math.ceil(duration / MAX_FRAMES / BASE_INTERVAL_SEC) * BASE_INTERVAL_SEC)
    return interval, max(1, math.ceil(duration / interval))


def frame_times(duration: float) -> list[float]:
    """칸 i 는 [i*간격, (i+1)*간격) 를 맡고, 그 가운데 시각의 화면을 쓴다 (첫 칸이 검은 첫 프레임이 되지 않게). 끝을 넘지 않는다."""
    interval, count = plan(duration)
    last = max(0.0, duration - 0.05)
    return [round(min(i * interval + interval / 2, last), 3) for i in range(count)]


def chapters(boundaries: object) -> list[dict]:
    """lectures.json 의 scene_boundaries → [{title, start}] (시작 순). 제목이 비면 '장면 N'. 모양이 이상한 항목은 뺀다."""
    out = []
    for i, b in enumerate(boundaries if isinstance(boundaries, list) else [], 1):
        if not isinstance(b, dict) or not isinstance(b.get("start"), int | float) or not math.isfinite(b["start"]):
            continue
        title = b.get("title") if isinstance(b.get("title"), str) and b["title"].strip() else f"장면 {i}"
        out.append({"title": title.strip()[:200], "start": round(max(0.0, float(b["start"])), 3)})
    out.sort(key=lambda c: c["start"])
    return out


def _remove(lecture_dir: Path, n: int) -> None:
    for name in (meta_name(n), sprite_name(n)):  # json 먼저: 지우는 도중에도 '준비됨'으로 보이지 않게
        (lecture_dir / name).unlink(missing_ok=True)


def extract_frames(video: Path, times: list[float], out_dir: Path, *, runner: Runner = run_limited,
                   keep_going: Callable[[], bool] = lambda: True) -> list[Path | None]:  # fmt: skip
    """times 의 화면을 out_dir/fNNNN.jpg 로. 묶음마다 ffmpeg 한 번. 못 뽑은 장은 None. 실행 오류·중단은 예외 그대로 (부르는 쪽이 받는다)."""
    src = str(Path(video).resolve())
    paths = [out_dir / f"f{i:04d}.jpg" for i in range(len(times))]
    for start in range(0, len(times), BATCH):
        if not keep_going():
            raise InterruptedError("preview stopped")
        idx = range(start, min(start + BATCH, len(times)))
        cmd = ["npx", "remotion", "ffmpeg", "-y", "-loglevel", "error"]
        for i in idx:
            cmd += ["-ss", str(times[i]), "-i", src]
        for k, i in enumerate(idx):
            cmd += ["-map", f"{k}:v:0", "-frames:v", "1", "-vf", f"scale={WIDTH}:{HEIGHT}", "-q:v", "5", "-update", "1", str(paths[i].resolve())]
        runner(cmd, cwd=RENDERER_DIR, timeout=TIMEOUT_SEC)
    return [p if p.is_file() and p.stat().st_size > 0 else None for p in paths]


def make_sprite(frames: list[Path | None], out: Path) -> bool:
    """낱장을 COLS 칸씩 줄지어 한 장으로. 못 뽑은 장은 앞 장으로 채운다 (영상 끝 근처). 한 장도 없으면 False."""
    from PIL import Image

    if not any(frames):
        return False
    rows = math.ceil(len(frames) / COLS)
    sheet = Image.new("RGB", (WIDTH * min(COLS, len(frames)), HEIGHT * rows), "black")
    last = None
    for i, p in enumerate(frames):
        if p is not None:
            try:
                with Image.open(p) as im:
                    last = im.convert("RGB").resize((WIDTH, HEIGHT))
            except OSError:
                pass
        if last is None:  # 앞쪽이 비었으면 처음으로 뽑힌 장으로
            first = next(f for f in frames if f is not None)
            with Image.open(first) as im:
                last = im.convert("RGB").resize((WIDTH, HEIGHT))
        sheet.paste(last, ((i % COLS) * WIDTH, (i // COLS) * HEIGHT))
    tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex}.tmp")
    try:
        sheet.save(tmp, "JPEG", quality=QUALITY, optimize=True)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def make_for_lecture(lecture_dir: Path, n: int, video: Path, duration: float, version: str, *, runner: Runner = run_limited,
                     keep_going: Callable[[], bool] = lambda: True) -> bool:  # fmt: skip
    """강의 n 의 미리보기를 새로 만든다. 옛 파일은 먼저 지운다. 성공하면 True. 어떤 실패도 False (예외를 내지 않는다)."""
    lecture_dir = Path(lecture_dir)
    work = lecture_dir / f".preview-{n}-{uuid.uuid4().hex}"  # 같은 작업의 썸네일 스레드가 겹쳐도 서로의 낱장을 덮지 않게
    try:
        _remove(lecture_dir, n)
        times = frame_times(duration)
        if not times:
            return False
        work.mkdir()
        frames = extract_frames(video, times, work, runner=runner, keep_going=keep_going)
        if not keep_going() or not make_sprite(frames, lecture_dir / sprite_name(n)):
            _remove(lecture_dir, n)
            return False
        interval, count = plan(duration)
        meta = {"video_version": version, "interval": interval, "count": count, "cols": COLS, "width": WIDTH, "height": HEIGHT}
        tmp = lecture_dir / f".{meta_name(n)}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps(meta), encoding="utf-8")
        os.replace(tmp, lecture_dir / meta_name(n))  # 마지막에: 이 파일이 있어야 '준비됨'
        return True
    except Exception as e:  # noqa: BLE001  (제한 시간, 취소, ffmpeg 없음, 그림 오류: 모두 미리보기만 없다)
        log.info("player preview skipped (lecture %s): %s", n, type(e).__name__)
        try:
            _remove(lecture_dir, n)
        except OSError:
            pass
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)


def make_for_job(lecture_dir: Path, *, video_of: Callable[[int], Path], version_of: Callable[[int], str | None],
                 runner: Runner = run_limited, keep_going: Callable[[], bool] = lambda: True) -> int:  # fmt: skip
    """lectures.json 의 강의마다 미리보기를 만든다. 만든 개수. 예외를 내지 않는다."""
    try:
        data = json.loads((Path(lecture_dir) / "lectures.json").read_text(encoding="utf-8"))
        items = data.get("lectures") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return 0
    except (OSError, ValueError):
        return 0
    made = 0
    for n, lec in enumerate(items, 1):
        if not keep_going():
            break
        try:
            video, version = video_of(n), version_of(n)
        except Exception:  # noqa: BLE001
            continue
        duration = lec.get("duration_sec") if isinstance(lec, dict) else None
        if version and make_for_lecture(lecture_dir, n, video, duration, version, runner=runner, keep_going=keep_going):
            made += 1
    return made


def ready(lecture_dir: Path, n: int, version: str | None) -> dict | None:
    """지금 영상(version)에 맞는 미리보기가 있으면 그 정보, 아니면 None. 링크·빈 파일은 없는 것으로 본다."""
    if not version:
        return None
    lecture_dir = Path(lecture_dir)
    meta_p, sprite_p = lecture_dir / meta_name(n), lecture_dir / sprite_name(n)
    try:
        for p in (meta_p, sprite_p):
            if p.is_symlink() or not p.is_file() or p.stat().st_size == 0 or p.resolve().parent != lecture_dir.resolve():
                return None
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or meta.get("video_version") != version:
        return None
    keys = ("interval", "count", "cols", "width", "height")
    if not all(isinstance(meta.get(k), int | float) and meta[k] > 0 for k in keys):
        return None
    return {k: meta[k] for k in keys}


def sprite_file(lecture_dir: Path, n: int, version: str | None) -> Path | None:
    return Path(lecture_dir) / sprite_name(n) if ready(lecture_dir, n, version) else None


def add_to_lectures(lectures: object, lecture_dir: Path | None, job_id: str, version_of: Callable[[int], str | None]) -> None:
    """응답의 강의 목록(dict 마다 n)에 chapters([{title,start}])와, 준비된 미리보기가 있으면 preview_url·preview_version·preview 를 넣는다."""
    if lecture_dir is None or not isinstance(lectures, list):
        return
    try:
        data = json.loads((Path(lecture_dir) / "lectures.json").read_text(encoding="utf-8"))
        items = data.get("lectures") if isinstance(data, dict) else None
    except (OSError, ValueError):
        items = None
    if not isinstance(items, list):
        return
    for lec in lectures:
        if not isinstance(lec, dict) or not isinstance(lec.get("n"), int) or not 1 <= lec["n"] <= len(items):
            continue
        n, src = lec["n"], items[lec["n"] - 1]
        found = chapters(src.get("scene_boundaries")) if isinstance(src, dict) else []
        if found:
            lec["chapters"] = found
        version = version_of(n)
        info = ready(lecture_dir, n, version)
        if info:
            lec["preview"] = info
            lec["preview_url"] = f"/api/jobs/{job_id}/lectures/{n}/preview.jpg"
            lec["preview_version"] = version
