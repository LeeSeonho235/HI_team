"""진짜 실행(진짜 Claude, 진짜 ElevenLabs)의 공통 장치. 흐름에 중립이다: 흐름마다 예상을 계산하는 함수와 저작권 문구만 다르다 (흐름 B: doc_flow.estimate_for_review, 흐름 A: deck_real.estimate_for_deck).

2단계다 (docs/Architecture.md 11-6):
  1) real-estimate: 호출 0회로 예상(씬 수, Claude 호출 수, ElevenLabs 글자 수)과 해시를 돌려준다. 사람이 숫자를 보고 정한다.
  2) real-approve: 같은 해시를 다시 계산해 맞을 때만 시작한다. 하루 누적 글자 상한을 먼저 예약한다.
관리자 토큰(WEB_ADMIN_TOKEN, 헤더 X-Admin-Token)과 WEB_ALLOW_REAL 이 둘 다 있어야 하고, 키는 모든 검사를 통과한 뒤에만 읽는다.
응답과 로그에는 키, 토큰, 보이스 ID 가 나가지 않는다 (보이스 ID 는 해시 입력에만 쓴다).

하루 카운터: <real_storage_dir>/usage-YYYY-MM-DD.json (Asia/Seoul 날짜). 잠금 파일(flock) 안에서 읽고 원자적으로 쓴다.
정산: 성공하면 예약을 그대로 둔다. 음성 단계에 들어가기 전에 실패하면 환불한다. 음성 단계에 들어간 뒤 실패하거나 서버가 끊기면 환불하지 않는다.
"""

import argparse
import fcntl
import hashlib
import hmac
import json
import math
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from api.settings import ApiSettings
from api.uploads import ApiError
from pipeline.deck_to_video import DeckSettings
from media.page_reader import READ_MAX_TOKENS, READ_MODEL
from providers.base import TTSProvider
from providers.factory import get_tts
from api import usage_report
from providers.llm.claude import ClaudeLLM
from providers.tts.elevenlabs import DEFAULT_MODEL, DEFAULT_OUTPUT_FORMAT, TTSLimitError, is_cached

TZ = ZoneInfo("Asia/Seoul")
RESERVE_FACTOR = 1.1  # 예상 글자는 씬 목표 글자의 근사(실제 대본 ±10%)라 예약은 10% 더 센다
HASH_RE = r"[0-9a-f]{64}"
ADMIN_HEADER = "x-admin-token"
Clock = Callable[[], datetime]


def now_kst() -> datetime:
    return datetime.now(TZ)


# ---------------------------------------------------------------- 관리자 확인과 설정


def check_admin(settings: ApiSettings, header: str | None) -> None:
    """꺼져 있으면 real_disabled, 토큰이 없거나 틀리면 같은 admin_required (구분하지 않는다)."""
    if not settings.real_enabled():
        raise ApiError("real_disabled")
    expected = settings.web_admin_token.get_secret_value()  # type: ignore[union-attr]
    got = (header or "").encode("utf-8", "replace")
    if not header or not hmac.compare_digest(hashlib.sha256(got).digest(), hashlib.sha256(expected.encode("utf-8")).digest()):
        raise ApiError("admin_required")


def load_real_settings() -> tuple[DeckSettings, str]:
    """서버 환경(또는 루트 .env)의 키와 보이스. 모든 검사를 통과한 뒤에만 부른다. 없으면 real_not_configured (호출 0회)."""
    s = DeckSettings()
    voice = (s.elevenlabs_default_voice_id or "").strip()
    has_keys = all(k is not None and k.get_secret_value().strip() for k in (s.anthropic_api_key, s.elevenlabs_api_key))
    if not has_keys or voice in ("", "mock"):
        raise ApiError("real_not_configured")
    return s, voice


def make_real_tts(deck: DeckSettings) -> TTSProvider:
    """진짜 ElevenLabs provider (모든 검사를 통과한 뒤에만 부른다. 호출은 synthesize 때 일어난다)."""
    return get_tts(deck.model_copy(update={"provider_mode": "real"}))


QUIZ_MAX_TOKENS = 2000


def make_read_llm(deck: DeckSettings) -> ClaudeLLM:
    """글자 없는 PDF 를 읽는 Claude (load_real_settings 를 통과한 설정으로만 만든다). max_tokens 는 읽기 상한(READ_MAX_TOKENS)이다."""
    return ClaudeLLM(deck.anthropic_api_key, model=READ_MODEL, max_tokens=READ_MAX_TOKENS)


def make_quiz_llm(deck: DeckSettings) -> ClaudeLLM:
    """수강 퀴즈를 만드는 Claude (api/learning.py, WEB_QUIZ_AI 를 켠 실제 AI 모드만). 강의 하나에 한 번 부른다."""
    return ClaudeLLM(deck.anthropic_api_key, model=deck.llm_model, max_tokens=QUIZ_MAX_TOKENS)


TRANSLATE_MAX_TOKENS = 6000


def make_translate_llm(deck: DeckSettings) -> ClaudeLLM:
    """영어 자막 번역 Claude (api/translate.py, 실제 AI 모드만). 자막 60줄마다 한 번 부른다."""
    return ClaudeLLM(deck.anthropic_api_key, model=deck.llm_model, max_tokens=TRANSLATE_MAX_TOKENS)


class BudgetedTTS:
    """진짜 음성 수정에 쓰는 provider 껍데기. 예약한 새 글자(budget)를 넘는 요청은 보내지 않고, 요청을 실제로 보내기 직전에 started 를 세운다.

    캐시에 있는 요청은 글자를 쓰지 않으므로 세지 않는다. 예약은 호출 전에 계산한 것이라, 그 뒤 캐시가 사라져 더 부르게 되는 경우를 여기서 막는다.
    started 가 서 있으면 음성 단계에 들어간 것이다 (실패해도 환불하지 않는다).
    """

    def __init__(self, inner: TTSProvider, budget: int) -> None:
        self._inner, self.budget, self.spent, self.started = inner, budget, 0, False

    def __getattr__(self, name: str):  # noqa: ANN204  (last_cached, model_id 등은 안쪽 provider 의 값)
        return getattr(self._inner, name)

    def synthesize(self, text: str, voice_id: str, settings: dict):  # noqa: ANN201
        inner = self._inner
        cached = is_cached(text, voice_id, model_id=getattr(inner, "model_id", DEFAULT_MODEL),
                           output_format=getattr(inner, "output_format", DEFAULT_OUTPUT_FORMAT), settings=settings,
                           cache_dir=getattr(inner, "cache_dir", None))  # fmt: skip
        if not cached:
            chars = len(text)
            if chars > getattr(inner, "max_chars", chars):
                raise TTSLimitError(f"글자 수 {chars}자가 씬 상한을 넘어 호출하지 않았습니다")
            if self.spent + chars > self.budget:
                raise TTSLimitError("예약한 글자 수를 넘는 호출이라 보내지 않았습니다")
            self.spent += chars
            self.started = True
        return inner.synthesize(text, voice_id, settings)


# ---------------------------------------------------------------- 하루 누적 카운터


class Usage:
    def __init__(self, root: Path, clock: Clock = now_kst) -> None:
        self.root, self.clock = Path(root), clock
        # 로그인이 켜졌을 때만 create_app 이 채운다 (사용자별 하루 상한과 소유자 조회). 비어 있으면 아래 사용자별 로직은 전혀 돌지 않는다
        self.user_chars: int | None = None
        self.user_jobs: int | None = None
        self.owner_of: Callable[[str], str | None] | None = None

    def day(self) -> str:
        return self.clock().date().isoformat()

    def _file(self, day: str) -> Path:
        return self.root / f"usage-{day}.json"

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _read(self, day: str) -> dict:
        try:
            data = json.loads(self._file(day).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        jobs = {k: int(v) for k, v in (data.get("jobs") or {}).items() if isinstance(k, str) and isinstance(v, int)}
        starts = data.get("starts")
        owners = {k: v for k, v in (data.get("owners") or {}).items() if isinstance(k, str) and isinstance(v, str)}
        user_starts = {k: int(v) for k, v in (data.get("user_starts") or {}).items() if isinstance(k, str) and isinstance(v, int) and v > 0}
        return {"date": day, "jobs": jobs, "reserved_chars": sum(jobs.values()), "starts": starts if isinstance(starts, int) and starts > 0 else 0,
                "owners": owners, "user_starts": user_starts}

    def _write(self, day: str, data: dict) -> None:
        path = self._file(day)
        tmp = path.with_name(path.name + ".tmp")
        out = {"date": day, "reserved_chars": data["reserved_chars"], "jobs": data["jobs"]}
        if data.get("starts"):  # 시작 횟수는 자동 모드가 센 날에만 적는다 (꺼진 서버의 카운터 파일은 예전과 같다)
            out["starts"] = data["starts"]
        if data.get("owners"):  # 사용자별 기록은 로그인이 켜진 날에만 적는다
            out["owners"] = data["owners"]
        if data.get("user_starts"):
            out["user_starts"] = data["user_starts"]
        tmp.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def used(self, day: str | None = None) -> int:
        return self._peek(day or self.day())["reserved_chars"]

    def _peek(self, day: str) -> dict:
        """잠그지도 폴더를 만들지도 않고 읽는다 (파일은 os.replace 로 통째로 바뀌므로 반쯤 쓴 것을 읽지 않는다). estimate 와 --show 용."""
        return self._read(day)

    def starts(self, day: str | None = None) -> int:
        return self._peek(day or self.day())["starts"]

    def user_used(self, owner: str, day: str | None = None) -> int:
        d = self._peek(day or self.day())
        return sum(c for k, c in d["jobs"].items() if d["owners"].get(k) == owner)

    def user_starts_count(self, owner: str, day: str | None = None) -> int:
        return self._peek(day or self.day())["user_starts"].get(owner, 0)

    def _owner(self, job_id: str, owner: str | None) -> str | None:
        """사용자별 상한을 걸 소유자. 로그인이 꺼져 있으면(상한이 없으면) 항상 None."""
        if self.user_chars is None and self.user_jobs is None:
            return None
        return owner or (self.owner_of(job_id.split(":")[0]) if self.owner_of else None)

    def reserve(self, job_id: str, chars: int, limit: int, day: str, max_starts: int | None = None, owner: str | None = None) -> None:
        """예약. 하루 상한을 넘으면 estimate_exceeded (같은 시각 다른 요청과 겹쳐도 잠금 안에서 확인).
        max_starts 가 있으면(자동 모드) 하루 시작 횟수도 함께 센다: 넘으면 daily_jobs_exceeded, 아니면 1회 더한다. 같은 작업의 재예약은 두 번 세지 않는다.
        로그인이 켜졌으면 소유자별 하루 글자(user_chars)와 시작 횟수(user_jobs)도 센다: user_chars_exceeded, user_jobs_exceeded (씬 수정의 예약 `<작업>:edit:...` 은 시작으로 세지 않는다)."""
        who = self._owner(job_id, owner)
        with self._locked():
            data = self._read(day)
            if limit > 0 and data["reserved_chars"] - data["jobs"].get(job_id, 0) + chars > limit:  # limit 0 = 제한 없음
                raise ApiError("estimate_exceeded", {"exceeded": ["daily_chars_exceeded"]})
            counts_start = job_id not in data["jobs"] and ":" not in job_id
            if who:
                mine = sum(c for k, c in data["jobs"].items() if k != job_id and data["owners"].get(k) == who)
                if self.user_chars is not None and mine + chars > self.user_chars:
                    raise ApiError("estimate_exceeded", {"exceeded": ["user_chars_exceeded"]})
                if counts_start and self.user_jobs is not None and data["user_starts"].get(who, 0) >= self.user_jobs:
                    raise ApiError("estimate_exceeded", {"exceeded": ["user_jobs_exceeded"]})
            if max_starts is not None and job_id not in data["jobs"]:
                if data["starts"] >= max_starts:
                    raise ApiError("estimate_exceeded", {"exceeded": ["daily_jobs_exceeded"]})
                data["starts"] += 1
            if who:
                data["owners"][job_id] = who
                if counts_start:
                    data["user_starts"][who] = data["user_starts"].get(who, 0) + 1
            data["jobs"][job_id] = chars
            data["reserved_chars"] = sum(data["jobs"].values())
            self._write(day, data)

    def release(self, job_id: str, day: str, uncount: bool = False) -> None:
        """예약 환불. 시작 횟수는 돌려주지 않는다 (실패해도 1회로 센다). 시작조차 못 했을 때만 uncount=True 로 돌려준다."""
        with self._locked():
            data = self._read(day)
            if data["jobs"].pop(job_id, None) is not None:
                data["reserved_chars"] = sum(data["jobs"].values())
                if uncount and data["starts"] > 0:
                    data["starts"] -= 1
                who = data["owners"].pop(job_id, None)
                if uncount and who and ":" not in job_id and data["user_starts"].get(who, 0) > 0:
                    data["user_starts"][who] -= 1
                self._write(day, data)

    # 읽은 쪽 수: 사용량 기록만 (예약·환불 없음). 글자 카운터 파일과 따로 reads-YYYY-MM-DD.json 에 둔다 (읽기를 안 쓰는 서버의 파일은 예전과 같다)
    def read_pages(self, day: str | None = None) -> int:
        try:
            data = json.loads((self.root / f"reads-{day or self.day()}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        n = data.get("pages") if isinstance(data, dict) else 0
        return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0

    def add_read_pages(self, n: int, day: str | None = None) -> None:
        if n <= 0:
            return
        day = day or self.day()
        with self._locked():
            path = self.root / f"reads-{day}.json"
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps({"date": day, "pages": self.read_pages(day) + n}, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)

    def show(self, limit: int) -> dict:
        day = self.day()
        data = self._peek(day)
        return {"date": day, "limit": limit, "reserved_chars": data["reserved_chars"],
                "remaining": max(0, limit - data["reserved_chars"]) if limit > 0 else None, "jobs": len(data["jobs"])}  # fmt: skip  (limit 0 = 제한 없음)


# ---------------------------------------------------------------- 예상과 해시


@dataclass(frozen=True)
class Quote:
    view: dict  # real-estimate 응답 본문
    hash: str
    reserve: int  # 하루 카운터에 예약할 글자
    approved: dict  # 사람이 본 숫자 (실행 때 파이프라인의 예상과 맞는지 확인하는 데 쓴다)


def make_quote(
    api: ApiSettings, deck: DeckSettings, voice: str, *, flow: str, job_id: str, digest: str, est: dict, usage: Usage, busy: bool, notice: str,
) -> Quote:  # fmt: skip
    """파이프라인 dry-run 예상(est) → 사람에게 보일 숫자와 해시. 상한을 넘으면 estimate_exceeded (예상을 같이 돌려준다)."""
    day = usage.day()
    used = usage.used(day)
    chars = int(est["tts"]["estimated_chars"])
    reserve = math.ceil(chars * RESERVE_FACTOR)
    llm = est["llm"]
    shown = {
        "scenes": int(est["scenes"]),
        "claude": {"model": llm["model"], "min_calls": int(llm["min_calls"]), "max_calls": int(llm["max_calls"])},
        "tts": {"chars": chars, "chars_reserved": reserve},
        "limits": {"max_scenes": api.real_max_scenes, "max_chars": api.real_max_chars},  # 0 = 제한 없음
        "daily": {"limit": api.real_daily_chars, "used": used,
                  "remaining_after": api.real_daily_chars - used - reserve if api.real_daily_chars > 0 else None},  # 한도가 꺼졌으면 남은 글자 없음(None)
    }  # fmt: skip
    exceeded = list(est.get("exceeded", []))
    if api.real_daily_chars > 0 and used + reserve > api.real_daily_chars:
        exceeded.append("daily_chars_exceeded")
    if usage_report.over_budget(api, usage.clock()):  # 이번 달 추정 비용이 예산(USAGE_MONTHLY_BUDGET_KRW)에 닿았다
        exceeded.append(usage_report.EXCEEDED)
    if exceeded:
        raise ApiError("estimate_exceeded", {"exceeded": exceeded, "estimate": shown})
    payload = {
        "job_id": job_id, "flow": flow, "inputs": digest, "day": day, "used": used, "estimate": shown,
        "scenes_prompt_chars": (est.get("scenes_prompt") or {}).get("input_chars"),  # 흐름 B 만 (장면 구성 호출). 흐름 A 는 없다
        "limits": {"tts_max_chars": deck.tts_max_chars, "llm_max_tokens": deck.llm_max_tokens,
                   "llm_scenes_max_tokens": deck.llm_scenes_max_tokens, "llm_scenes_max_input_chars": deck.llm_scenes_max_input_chars},
        "models": {"llm": llm["model"], "tts": deck.elevenlabs_model_id, "voice": voice},  # 보이스 ID 는 해시 입력에만 쓴다
    }  # fmt: skip
    token = api.web_admin_token.get_secret_value()  # type: ignore[union-attr]
    digest_hex = hmac.new(token.encode("utf-8"), json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"), hashlib.sha256).hexdigest()
    view = {"job_id": job_id, "estimate_hash": digest_hex, "estimate": shown, "copyright_notice": notice, "busy": busy}
    approved = {"scenes": shown["scenes"], "chars": chars, "min_calls": shown["claude"]["min_calls"], "max_calls": shown["claude"]["max_calls"]}
    return Quote(view=view, hash=digest_hex, reserve=reserve, approved=approved)


def hash_matches(quote: Quote, given: str) -> bool:
    return hmac.compare_digest(quote.hash.encode(), given.encode())


def confirm_matching(approved: dict) -> Callable[[dict], bool]:
    """파이프라인의 확인 단계(confirm)에 넣는 함수. 실행 직전 파이프라인이 다시 계산한 예상이 사람이 본 숫자와 같을 때만 True (아니면 호출 0회로 중단)."""

    def confirm(est: dict) -> bool:
        return (est["scenes"] == approved["scenes"] and est["tts"]["estimated_chars"] == approved["chars"]
                and est["llm"]["min_calls"] == approved["min_calls"] and est["llm"]["max_calls"] == approved["max_calls"])  # fmt: skip

    return confirm


# ---------------------------------------------------------------- 읽기 전용 확인: python -m api.real_run --show


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="api.real_run", description="진짜 실행의 하루 누적 글자(숫자만 출력, 키·토큰·보이스 ID 없음)")
    ap.add_argument("--show", action="store_true", required=True, help="오늘의 예약 글자와 남은 글자를 보여 준다 (읽기 전용)")
    ap.parse_args(argv)
    s = ApiSettings()
    info = Usage(s.resolved_real_dir()).show(s.real_daily_chars)
    print(f"날짜 {info['date']} (Asia/Seoul)")
    if info["limit"] > 0:
        print(f"하루 상한 {info['limit']:,}자, 예약 {info['reserved_chars']:,}자, 남음 {info['remaining']:,}자, 작업 {info['jobs']}개")
    else:
        print(f"하루 상한 제한 없음, 예약 {info['reserved_chars']:,}자, 작업 {info['jobs']}개")
    print(f"진짜 실행: {'켜짐' if s.real_enabled() else '꺼짐'}")
    if s.real_auto_enabled():
        cap = f"{s.real_daily_jobs}회" if s.real_daily_jobs > 0 else "제한 없음"
        print(f"자동 진짜 실행: 켜짐, 오늘 시작 {Usage(s.resolved_real_dir()).starts()}회 / 상한 {cap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
