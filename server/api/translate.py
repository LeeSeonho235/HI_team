"""영어 자막 (LG CNS 요청: "영어로 번역할 수 있는 기능"). 대본 수정 화면의 자막 칸에서 [English] 를 누르면 쓴다.

- 원본은 강의의 한국어 자막 lecture_N.vtt (파이프라인이 만든 것). 자막 줄(cue)의 시각은 그대로 두고 글만 영어로 바꾼다.
- 결과는 같은 폴더의 lecture_N.en.vtt·lecture_N.en.srt 와 lecture_N.en.json({"source": 한국어 vtt 의 sha256, "cues": [...]}).
  한국어 자막이 바뀌면(대본 수정) 해시가 달라져 다시 번역한다. 같으면 저장된 것을 그대로 돌려준다 (호출 0회).
- 번역기: 실제 AI 모드(real_enabled, 키 있음)에서는 Claude 를 prompts/translate.md 로 부른다 (줄 번호를 지킨 JSON, Pydantic 검사,
  틀리면 1회 다시 부르고 그래도 틀리면 translate_failed). 개발·테스트(mock)는 "[EN] 원문" 을 돌려주는 가짜 번역기 (호출 0회).
- 영상에 구운 한국어 자막은 그대로다. 화면은 재생 중에 한국어 자막 자리를 덮고 영어 줄을 그린다 (EnglishSubtitleLayer.jsx).
  영어 자막을 구운 영상 파일은 아직 만들지 않는다 (영어 SRT·VTT 를 내려받아 LMS·유튜브에 따로 올린다).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from api import subtitles
from api.jobs import FLOW_DOC, JobStore, read_json, write_json_atomic
from api.uploads import ApiError
from media.subtitles import to_srt, to_vtt

LANGS = ("en",)
BODY_MAX_BYTES = 256
CHUNK = 60  # 한 번에 번역할 줄 수
LINE_MAX = 200
PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "translate.md"
TS_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[.,](\d{3}) --> (\d{2}):(\d{2}):(\d{2})[.,](\d{3})")
EXT_RE = re.compile(r"^en\.(vtt|srt)$")

_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def parse_vtt(text: str) -> list[dict]:
    """WEBVTT → [{"start_ms", "end_ms", "text"}] (줄바꿈은 공백으로 잇는다). 시각 줄이 없는 덩어리는 건너뛴다."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [x for x in block.strip().split("\n") if x.strip()]
        for i, line in enumerate(lines):
            m = TS_RE.match(line.strip())
            if m:
                g = [int(x) for x in m.groups()]
                start = ((g[0] * 60 + g[1]) * 60 + g[2]) * 1000 + g[3]
                end = ((g[4] * 60 + g[5]) * 60 + g[6]) * 1000 + g[7]
                body = " ".join(x.strip() for x in lines[i + 1:]).strip()
                if body and end > start:
                    cues.append({"start_ms": start, "end_ms": end, "text": body})
                break
    return cues


class TItem(BaseModel):
    i: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=LINE_MAX)


class TOut(BaseModel):
    items: list[TItem]


def mock_translate(texts: list[str]) -> list[str]:
    """개발·테스트용 (호출 0회)."""
    return [f"[EN] {t}" for t in texts]


def llm_translator(llm: object, glossary: str = "") -> Callable[[list[str]], list[str]]:
    system = PROMPT.read_text(encoding="utf-8")

    def run(texts: list[str]) -> list[str]:
        prompt = json.dumps({"glossary": glossary, "lines": [{"i": i, "text": t} for i, t in enumerate(texts)]}, ensure_ascii=False)
        for _ in range(2):  # CLAUDE.md 5번: 틀리면 한 번 다시
            try:
                out = llm.generate_json(system, prompt, TOut)
            except Exception:  # noqa: BLE001
                continue
            got = {x.i: x.text.strip() for x in out.items}
            if set(got) == set(range(len(texts))) and all(got.values()):
                return [got[i] for i in range(len(texts))]
        raise ApiError("translate_failed")

    return run


def _lines(text: str, width: int = 42) -> list[str]:
    """영어 한 줄이 너무 길면 두 줄로 (SRT·VTT 파일용, 낱말 단위)."""
    if len(text) <= width:
        return [text]
    cut = text.rfind(" ", 0, len(text) // 2 + width // 4)
    return [text[:cut].strip(), text[cut:].strip()] if cut > 0 else [text]


def translate_lecture(ldir: Path, n: int, korean_vtt: Path, lang: str, translate: Callable[[list[str]], list[str]]) -> dict:
    """번역해 저장하고 {"lang", "cues": [{"start", "end", "text"}]} 를 돌려준다 (원본이 같으면 저장된 것)."""
    src = korean_vtt.read_text(encoding="utf-8")
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()
    out = ldir / f"lecture_{n}.{lang}.json"
    with _lock(str(out)):
        cur = read_json(out)
        if cur and cur.get("source") == digest and isinstance(cur.get("cues"), list):
            return {"lang": lang, "cues": cur["cues"]}
        cues = parse_vtt(src)
        texts: list[str] = []
        for k in range(0, len(cues), CHUNK):
            part = [c["text"] for c in cues[k : k + CHUNK]]
            done = translate(part)
            if len(done) != len(part):
                raise ApiError("translate_failed")
            texts += [t.strip()[:LINE_MAX] for t in done]
        en = [{"start_ms": c["start_ms"], "end_ms": c["end_ms"], "lines": _lines(t)} for c, t in zip(cues, texts, strict=True)]
        (ldir / f"lecture_{n}.{lang}.vtt").write_text(to_vtt(en), encoding="utf-8")
        (ldir / f"lecture_{n}.{lang}.srt").write_text(to_srt(en), encoding="utf-8")
        view = [{"start": c["start_ms"] / 1000, "end": c["end_ms"] / 1000, "text": t} for c, t in zip(cues, texts, strict=True)]
        write_json_atomic(out, {"source": digest, "cues": view})
        return {"lang": lang, "cues": view}


def saved(ldir: Path, n: int, korean_vtt: Path, lang: str) -> dict | None:
    cur = read_json(ldir / f"lecture_{n}.{lang}.json")
    if not cur or not isinstance(cur.get("cues"), list):
        return None
    digest = hashlib.sha256(korean_vtt.read_bytes()).hexdigest()
    return {"lang": lang, "cues": cur["cues"]} if cur.get("source") == digest else None


def parse_body(raw: bytes) -> str:
    if len(raw) > BODY_MAX_BYTES:
        raise ApiError("approve_body_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_lang") from None
    if not isinstance(body, dict) or set(body) != {"lang"} or body["lang"] not in LANGS:
        raise ApiError("bad_lang")
    return body["lang"]


def add_routes(app: FastAPI, *, store: JobStore, precheck: Callable[..., None], translator: Callable[[], Callable[[list[str]], list[str]]],
               sign: Callable[[dict, Request, Path], dict]) -> None:  # fmt: skip
    def source(job_id: str, n: str) -> tuple[Path, Path, int]:
        d = store.job_dir(job_id)
        if not re.fullmatch(r"[0-9]{1,3}", n) or int(n) < 1:
            raise ApiError("subtitles_not_found")
        vtt = subtitles.subtitle_file(store.status(d), d, store.flow(d) == FLOW_DOC, n, "vtt")  # 한국어 자막이 없으면 subtitles_not_found
        return d, vtt.parent, int(n)

    def urls(job_id: str, n: int, lang: str) -> dict:
        base = f"/api/jobs/{job_id}/lectures/{n}/subtitles.{lang}"
        return {"vtt_url": f"{base}.vtt", "srt_url": f"{base}.srt"}

    @app.post("/api/jobs/{job_id}/lectures/{n}/translate")
    async def post_translate(request: Request, job_id: str, n: str):
        """{"lang": "en"} → 번역(또는 저장된 것). 편집 권한 (문지기가 POST 를 소유자·관리자만 통과시킨다)."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > BODY_MAX_BYTES:
                raise ApiError("approve_body_too_large")
        lang = parse_body(bytes(raw))
        d, ldir, k = source(job_id, n)

        def work() -> dict:
            return {**translate_lecture(ldir, k, ldir / f"lecture_{k}.vtt", lang, translator()), **urls(job_id, k, lang)}

        return sign(await run_in_threadpool(work), request, d)

    @app.get("/api/jobs/{job_id}/lectures/{n}/translation/{lang}")
    def get_translation(request: Request, job_id: str, n: str, lang: str):
        """저장된 번역 (한국어 자막이 그대로일 때만). 없으면 translation_not_found (화면이 [English] 를 누를 때 만든다)."""
        if lang not in LANGS:
            raise ApiError("bad_lang")
        d, ldir, k = source(job_id, n)
        got = saved(ldir, k, ldir / f"lecture_{k}.vtt", lang)
        if got is None:
            raise ApiError("translation_not_found")
        return sign({**got, **urls(job_id, k, lang)}, request, d)


def file_for(store: JobStore, job_id: str, n: str, ext: str) -> FileResponse:
    """GET .../subtitles.en.vtt|srt (main.get_subtitles 가 en. 으로 시작하는 ext 를 넘긴다). 번역이 지금 한국어 자막과 맞을 때만."""
    m = EXT_RE.match(ext)
    if not m:
        raise ApiError("subtitles_not_found")
    d = store.job_dir(job_id)
    vtt = subtitles.subtitle_file(store.status(d), d, store.flow(d) == FLOW_DOC, n, "vtt")
    ldir, k, kind = vtt.parent, int(n), m.group(1)
    if saved(ldir, k, vtt, "en") is None:
        raise ApiError("subtitles_not_found")
    path = ldir / f"lecture_{k}.en.{kind}"
    if path.is_symlink() or not path.is_file():
        raise ApiError("subtitles_not_found")
    return FileResponse(path, media_type=subtitles.MEDIA_TYPES[kind], content_disposition_type="inline" if kind == "vtt" else "attachment",
                        filename=f"lecture_{k}.en.{kind}")  # fmt: skip
