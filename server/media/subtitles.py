"""자막: 씬 timing.json(원래 글자별 음성 시각)으로 문장별 자막 시각과 줄을 만든다 + 강의 단위 SRT·VTT.

입력은 mock 이든 ElevenLabs 든 같은 모양이다: clean_text(마커만 지운 원래 대본 글자)와 chars(글자마다 [시작초, 끝초],
media/speech.clean_char_times). 마커 위치(clean_text 글자 위치)는 cues.parse_markers 의 Marker.char_index.

규칙
- 화면 글 정리: 마커 자리 양옆이 모두 공백이 아니면 공백을 넣는다("통하려면{{e3}}프로토콜" -> "통하려면 프로토콜").
  문장부호(.?!) 바로 뒤에 한글이나 여는 따옴표가 붙어 있으면 공백을 넣는다("Node.js", "3.5" 는 그대로). 공백 여러 개는 하나로.
  시각은 원래 글자 위치로 계산하고, 넣은 공백은 시각 계산에 쓰지 않는다.
- 문장: .?!… 다음이 공백·줄바꿈·끝이면 끊는다(닫는 따옴표·괄호는 앞 문장에 붙인다). 줄바꿈도 문장 경계다.
- 한 자막은 MAX_LINES 줄 x MAX_LINE_CHARS 자 이하. 긴 문장은 가운데 쪽 쉼표, 없으면 가운데에 가까운 공백에서 여러 자막으로 나눈다.
  줄은 가운데에 가까운 공백에서 나누고, 그렇게 해도 한 줄이 넘치면 MAX_LINE_CHARS 자에서 끊는다(공백 없는 긴 낱말).
- 시각: 공백이 아닌 첫 글자의 시작 ~ 마지막 글자의 끝. 앞 자막보다 앞서지 않게 정리하고(ElevenLabs 시각이 거꾸로 가는 경우),
  다음 자막까지 틈이 MERGE_GAP_SEC 보다 짧으면 이어 붙인다(깜빡임 방지). 씬 끝 페이드(8프레임) 전까지만 보인다.
- chars 가 없으면(타임스탬프 없음) 음성 길이를 글자 수 비율로 나누고 경고를 남긴다. 음성 길이도 없으면 자막 없음 + 경고.
"""

import re
from dataclasses import dataclass, field

MAX_LINE_CHARS = 34  # 48px 에서 34자 한 줄은 칸 너비가 화면의 약 66% (공백 없는 한글이면 약 76%)
MAX_LINES = 1  # 1줄이면 띠 윗변이 y 968: image_focus 의 긴 그림(평소 y 973, 강조 때 1014)을 빼면 어느 템플릿과도 겹치지 않는다
MERGE_GAP_SEC = 0.5
FADE_SEC = 8 / 30  # renderer Scene.tsx FADE_OUT_FRAMES / FPS
SUBTITLE_MODES = ("off", "file", "burn")  # off: 없음, file: 강의 SRT·VTT 만, burn: 파일 + 화면

_ENDS = ".?!…"
_CLOSERS = "\"'”’)]}」』>"
_OPENERS = "\"'“‘([{「『<"
_NO_SPACE_BEFORE = _CLOSERS + _ENDS + ",;:"
_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")

# 자막 크기 (대본 수정 화면에서 장면마다, 3_script/scenes.json 의 "subtitle": {"scale": 120}). 퍼센트 정수, 키가 없으면 100 이고 예전과 같다.
# 화면 띠(renderer subtitle/Subtitle.tsx)는 글자·줄 높이·안쪽 여백에 배율을 곱한다. 1줄 띠 윗변 = 1080 - 28 - 84 x 배율:
# 80 -> 984.8, 100 -> 968, 140 -> 934.4. 내용 아래 끝(image_focus 를 뺀 템플릿 실측 최대 898)과 36px 이상 떨어지는 140 까지만 받는다.
# image_focus 는 그림이 기본 크기에서도 띠와 겹칠 수 있어(평소 y 973, 강조 때 1014) 100 이하만 받는다.
SUBTITLE_SCALE_DEFAULT = 100
SUBTITLE_SCALE_MIN = 80
SUBTITLE_SCALE_MAX = 140
SUBTITLE_SCALE_STEP = 5
SUBTITLE_SCALE_MAX_BY_TEMPLATE = {"image_focus": 100}
# 자막 위치 "lift": 띠를 위로 올리는 px (1080 기준, 0 이상 정수, 5 단위, 키가 없으면 0). 띠 윗변 = 1052 - lift - 84 x 배율 >= 914
# (내용 아래 끝 898 + 여유 16) 이 되게 크기마다 최대 floor(138 - 84 x 배율)를 5 단위로 내린 값까지 (80 -> 70, 100 -> 50, 120 -> 35, 140 -> 20).
# image_focus 는 그림이 띠와 겹칠 수 있어 0 만. slide_image 는 렌더러가 그림을 띠 윗변 위까지 줄인다.
SUBTITLE_LIFT_DEFAULT = 0
SUBTITLE_LIFT_STEP = 5
SUBTITLE_LIFT_SAFE_TOP = 914  # 띠 윗변이 이 y 보다 위로 오지 않는다
SUBTITLE_LIFT_SAFE_TOP_ROOM = 1080 - 28 - SUBTITLE_LIFT_SAFE_TOP  # 138: 띠 아래 끝(1052)에서 안전 윗변까지
SUBTITLE_LIFT_ZERO_TEMPLATES = ("image_focus",)
SUBTITLE_STYLE_KEYS = ("scale", "lift")

WARN_ESTIMATED = "subtitle_estimated"
WARN_NO_TIMING = "subtitle_no_timing"


@dataclass
class SubtitleResult:
    cues: list[dict]  # [{"start": 초, "end": 초, "lines": [..]}], 씬 기준
    warnings: list[str] = field(default_factory=list)


Unit = tuple[str, int | None]  # (글자, clean_text 위치). 넣은 공백은 None


def _units(clean_text: str, marker_idxs: list[int]) -> list[Unit]:
    t = clean_text
    insert: set[int] = set()
    for m in marker_idxs:
        if 0 < m < len(t) and not t[m - 1].isspace() and not t[m].isspace() \
                and t[m - 1] not in _OPENERS and t[m] not in _NO_SPACE_BEFORE:  # fmt: skip
            insert.add(m)
    for i in range(1, len(t)):
        if t[i - 1] in _ENDS and (_HANGUL.match(t[i]) or t[i] in "“‘「『"):
            insert.add(i)
    out: list[Unit] = []
    for i, ch in enumerate(t):
        if i in insert:
            out.append((" ", None))
        out.append((ch, i))
    return out


def _sentences(units: list[Unit]) -> list[list[Unit]]:
    out: list[list[Unit]] = []
    cur: list[Unit] = []
    i, n = 0, len(units)
    while i < n:
        ch = units[i][0]
        if ch == "\n":
            out.append(cur)
            cur = []
            i += 1
            continue
        cur.append(units[i])
        i += 1
        if ch in _ENDS:
            while i < n and units[i][0] in _ENDS:
                cur.append(units[i])
                i += 1
            while i < n and units[i][0] in _CLOSERS:
                cur.append(units[i])
                i += 1
            if i >= n or units[i][0].isspace():
                out.append(cur)
                cur = []
    out.append(cur)
    return [s for s in (_tidy(s) for s in out) if s]


def _tidy(units: list[Unit]) -> list[Unit]:
    """앞뒤 공백을 떼고 안쪽 공백 여러 개(줄바꿈·탭 포함)를 공백 하나로."""
    out: list[Unit] = []
    for ch, idx in units:
        if ch.isspace():
            if out and not out[-1][0].isspace():
                out.append((" ", idx))
        else:
            out.append((ch, idx))
    while out and out[-1][0].isspace():
        out.pop()
    return out


def _text(units: list[Unit]) -> str:
    return "".join(ch for ch, _ in units)


def _split_long(units: list[Unit], limit: int) -> list[list[Unit]]:
    """limit 자를 넘으면 가운데 쪽 쉼표 뒤 공백, 없으면 가운데에 가까운 공백, 그것도 없으면 limit 자에서 나눈다."""
    if len(units) <= limit:
        return [units]
    n = len(units)
    spaces = [k for k, (ch, _) in enumerate(units) if ch == " " and 0 < k < n - 1]
    commas = [k for k in spaces if units[k - 1][0] in ",;:" and n / 4 <= k <= 3 * n / 4]
    pick = commas or spaces
    if pick:
        k = min(pick, key=lambda x: (abs(x - n / 2), x))
        left, right = units[:k], units[k + 1 :]
    else:
        left, right = units[:limit], units[limit:]
    return _split_long(_tidy(left), limit) + _split_long(_tidy(right), limit)


def wrap(text: str, max_line: int = MAX_LINE_CHARS) -> list[str]:
    """한 자막 글(max_line * MAX_LINES 자 이하)을 줄로 나눈다."""
    if len(text) <= max_line:
        return [text]
    spaces = [k for k, ch in enumerate(text) if ch == " "]
    best = min(spaces, key=lambda k: (max(k, len(text) - k - 1), k), default=None)
    if best is not None and max(best, len(text) - best - 1) <= max_line:
        return [text[:best], text[best + 1 :]]
    head, rest = text[:max_line].rstrip(), text[max_line:].lstrip()
    return [head, *wrap(rest, max_line)] if rest else [head]


def sentence_spans(
    clean_text: str, marker_idxs: list[int], chars: list[list[float]] | None, audio_sec: float | None
) -> list[dict]:
    """씬 하나의 문장별 음성 구간 [{"text", "start", "end"}] (씬 기준 초). 대본 수정 화면이 고치지 않은 문장의 원래 음성을 들려줄 때 쓴다.
    문장 나누기는 자막과 같다(긴 문장도 나누지 않는다). 글자 시각이 없으면 음성 길이를 글자 수로 나눈 어림, 그것도 없으면 []."""
    if not clean_text:
        return []
    if chars is None or len(chars) != len(clean_text):
        if not audio_sec or audio_sec <= 0:
            return []
        step = audio_sec / len(clean_text)
        chars = [[i * step, (i + 1) * step] for i in range(len(clean_text))]
    out: list[dict] = []
    for sent in _sentences(_units(clean_text, marker_idxs)):
        idxs = [i for _, i in sent if i is not None]
        if idxs:
            out.append({"text": _text(sent), "start": round(float(chars[idxs[0]][0]), 3), "end": round(float(chars[idxs[-1]][1]), 3)})
    return out


def scene_subtitles(
    clean_text: str,
    marker_idxs: list[int],
    chars: list[list[float]] | None,
    audio_sec: float | None,
    clip_sec: float | None = None,
    max_line: int = MAX_LINE_CHARS,  # 한 줄 글자 수. 자막 크기를 키우면 subtitle_max_line 으로 줄인다 (기본이면 예전과 같다)
) -> SubtitleResult:
    """씬 하나의 자막. 시각은 씬 기준 초(소수 셋째 자리). clip_sec 가 있으면 페이드 전까지로 자른다."""
    warnings: list[str] = []
    if chars is None or len(chars) != len(clean_text):
        if not audio_sec or audio_sec <= 0 or not clean_text:
            return SubtitleResult([], [WARN_NO_TIMING])
        step = audio_sec / len(clean_text)
        chars = [[i * step, (i + 1) * step] for i in range(len(clean_text))]
        warnings.append(WARN_ESTIMATED)

    raw: list[tuple[float, float, list[str]]] = []
    for sent in _sentences(_units(clean_text, marker_idxs)):
        for chunk in _split_long(sent, max_line * MAX_LINES):
            idxs = [i for _, i in chunk if i is not None]
            if not idxs:
                continue
            raw.append((float(chars[idxs[0]][0]), float(chars[idxs[-1]][1]), wrap(_text(chunk), max_line)))

    limit = clip_sec - FADE_SEC if clip_sec else None
    cues: list[dict] = []
    prev_end = 0.0
    for k, (start, end, lines) in enumerate(raw):
        start = max(start, prev_end)
        end = max(end, start)
        if k + 1 < len(raw) and raw[k + 1][0] - end < MERGE_GAP_SEC:
            end = max(end, raw[k + 1][0])
        if limit is not None:
            end = min(end, limit)
        start, end = round(start, 3), round(end, 3)
        if end <= start:
            continue
        cues.append({"start": start, "end": end, "lines": lines})
        prev_end = end
    return SubtitleResult(cues, warnings)


# ---------------------------------------------------------------- 자막 크기


class SubtitleStyleError(ValueError):
    """자막 크기 값이 규칙에 맞지 않는다. code 는 짧은 식별자."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def subtitle_lift_max(scale: int, template: str | None = None) -> int:
    """그 크기에서 올릴 수 있는 최대 px: floor(138 - 84 x 배율)를 5 단위로 내림 (정수 계산). image_focus 는 0."""
    if template in SUBTITLE_LIFT_ZERO_TEMPLATES:
        return 0
    room = (SUBTITLE_LIFT_SAFE_TOP_ROOM * SUBTITLE_SCALE_DEFAULT - 84 * scale) // SUBTITLE_SCALE_DEFAULT
    return max(0, room - room % SUBTITLE_LIFT_STEP)



def check_subtitle(style: object, template: str | None) -> tuple[int, int]:
    """{"scale": 정수 퍼센트, "lift": 정수 px} (둘 다 선택) -> (퍼센트, px). 다른 키, 정수가 아닌 값, 범위·단위 밖, 템플릿 상한을 넘으면 SubtitleStyleError."""
    scale = check_subtitle_style(style, template)
    lift = style.get("lift", SUBTITLE_LIFT_DEFAULT)
    if isinstance(lift, bool) or not isinstance(lift, int):
        raise SubtitleStyleError("subtitle_invalid", "자막 위치(lift)는 px 정수여야 합니다")
    top = subtitle_lift_max(scale, template)
    if not 0 <= lift <= top or lift % SUBTITLE_LIFT_STEP:
        where = f"{template} 화면은 " if template in SUBTITLE_LIFT_ZERO_TEMPLATES else f"크기 {scale}% 에서는 "
        raise SubtitleStyleError("subtitle_out_of_range", f"{where}자막 위치를 0~{top}px 사이 {SUBTITLE_LIFT_STEP}px 단위로만 고를 수 있습니다 (받은 값: {lift})")
    return scale, lift


def check_subtitle_style(style: object, template: str | None) -> int:
    """{"scale": 정수 퍼센트} -> 퍼센트 (lift 는 check_subtitle 이 본다). 다른 키, 정수가 아닌 값, 범위·단위 밖, 템플릿 상한을 넘으면 SubtitleStyleError."""
    if not isinstance(style, dict) or not style or not set(style) <= set(SUBTITLE_STYLE_KEYS):
        raise SubtitleStyleError("subtitle_invalid", f'자막 모양은 {{"scale": 정수, "lift": 정수}} 형식이어야 합니다 (받는 키: {", ".join(SUBTITLE_STYLE_KEYS)})')
    scale = style.get("scale", SUBTITLE_SCALE_DEFAULT)
    if isinstance(scale, bool) or not isinstance(scale, int):
        raise SubtitleStyleError("subtitle_invalid", "자막 크기(scale)는 퍼센트 정수여야 합니다")
    if not SUBTITLE_SCALE_MIN <= scale <= SUBTITLE_SCALE_MAX or scale % SUBTITLE_SCALE_STEP:
        raise SubtitleStyleError("subtitle_out_of_range", f"자막 크기는 {SUBTITLE_SCALE_MIN}~{SUBTITLE_SCALE_MAX}% 사이 "
                                 f"{SUBTITLE_SCALE_STEP}% 단위여야 합니다 (받은 값: {scale})")  # fmt: skip
    top = SUBTITLE_SCALE_MAX_BY_TEMPLATE.get(template or "")
    if top is not None and scale > top:
        raise SubtitleStyleError("subtitle_out_of_range", f"{template} 화면은 자막 크기를 {top}% 이하로만 고를 수 있습니다 (받은 값: {scale})")
    return scale


def scene_subtitle(scene: dict) -> tuple[int, int]:
    """장면(scenes.json·in.json)의 자막 (크기 퍼센트, 위치 px). "subtitle" 키가 없으면 (100, 0). 값이 규칙에 맞지 않으면 SubtitleStyleError."""
    if "subtitle" not in scene:
        return SUBTITLE_SCALE_DEFAULT, SUBTITLE_LIFT_DEFAULT
    return check_subtitle(scene["subtitle"], scene.get("template"))


def scene_subtitle_scale(scene: dict) -> int:
    """장면의 자막 크기 퍼센트 (위치도 함께 검사한다). "subtitle" 키가 없으면 100."""
    return scene_subtitle(scene)[0]


def subtitle_scene_value(scale: int, lift: int = SUBTITLE_LIFT_DEFAULT) -> dict | None:
    """scenes.json 에 저장할 "subtitle" 값. 크기 100·위치 0 이면 None (키를 지운다), 위치가 0 이면 lift 키를 넣지 않는다."""
    if scale == SUBTITLE_SCALE_DEFAULT and lift == SUBTITLE_LIFT_DEFAULT:
        return None
    return {"scale": scale, **({"lift": lift} if lift != SUBTITLE_LIFT_DEFAULT else {})}


def subtitle_max_line(scale: int) -> int:
    """자막 크기에 맞는 한 줄 글자 수: 100 이하는 34 그대로, 넘으면 floor(34 / 배율) (정수 계산, 120 -> 28, 140 -> 24)."""
    return MAX_LINE_CHARS if scale <= SUBTITLE_SCALE_DEFAULT else MAX_LINE_CHARS * SUBTITLE_SCALE_DEFAULT // scale


def subtitle_render_style(scale: int, lift: int = SUBTITLE_LIFT_DEFAULT) -> dict | None:
    """렌더러 props 의 subtitleStyle ({"scale": 배율, "lift": px}). 기본 크기·위치면 None (props 에 키를 넣지 않아 예전과 같다). 위치가 0 이면 lift 키 없음."""
    if scale == SUBTITLE_SCALE_DEFAULT and lift == SUBTITLE_LIFT_DEFAULT:
        return None
    return {"scale": scale / SUBTITLE_SCALE_DEFAULT, **({"lift": lift} if lift != SUBTITLE_LIFT_DEFAULT else {})}


# ---------------------------------------------------------------- 강의 파일 (SRT, WebVTT)


def lecture_cues(scenes: list[tuple[float, float, list[dict]]]) -> list[dict]:
    """[(씬 시작초, 씬 끝초, 씬 자막)] -> 강의 기준 자막. 시각은 정수 ms 로 더해 반올림 오차가 쌓이지 않게 하고, 씬 끝을 넘지 않는다."""
    out: list[dict] = []
    for start, end, cues in scenes:
        s0, s1 = round(start * 1000), round(end * 1000)
        for c in cues:
            a = s0 + round(c["start"] * 1000)
            b = min(s0 + round(c["end"] * 1000), s1)
            if out:
                a = max(a, out[-1]["end_ms"])
            if b > a:
                out.append({"start_ms": a, "end_ms": b, "lines": list(c["lines"])})
    return out


def _ts(ms: int, sep: str) -> str:
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[dict]) -> str:
    blocks = [f"{n}\n{_ts(c['start_ms'], ',')} --> {_ts(c['end_ms'], ',')}\n" + "\n".join(c["lines"]) + "\n"
              for n, c in enumerate(cues, 1)]  # fmt: skip
    return "\n".join(blocks)


def to_vtt(cues: list[dict]) -> str:
    blocks = [f"{_ts(c['start_ms'], '.')} --> {_ts(c['end_ms'], '.')}\n" + "\n".join(c["lines"]) + "\n" for c in cues]
    return "WEBVTT\n\n" + "\n".join(blocks)
