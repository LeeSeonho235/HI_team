"""Lucide 아이콘(renderer/src/icons/lucide.ts)을 PPTX 자유형 도형 경로(DrawingML custGeom)로 바꾼다.

아이콘 하나의 모든 경로(path, circle, rect, line, polyline, ellipse)를 <a:path> 여러 개로 담아 도형 하나로 만든다.
다시 가져올 때(pptx_parse) 글 없는 도형은 하나로 세어지므로 아이콘 하나가 빈 도형 하나다.
호(A)·원·타원·둥근 사각형은 3차 베지어로 근사한다 (90도 이하 조각, 오차 화면에서 보이지 않음). 결정적이다.
"""

import json
import math
import re
from functools import lru_cache
from pathlib import Path

LUCIDE_TS = Path(__file__).resolve().parents[2] / "renderer" / "src" / "icons" / "lucide.ts"
GRID = 24  # Lucide 격자
SCALE = 1000  # custGeom 좌표 = 격자 x SCALE (정수)
_ENTRY = re.compile(r'^\s*"([a-z0-9-]+)": (\[.*\]),?$')
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


@lru_cache(maxsize=1)
def icon_nodes() -> dict[str, list]:
    """lucide.ts 의 ICONS 표 (줄마다 "이름": [노드 JSON]). 손으로 고치지 않는 생성 파일이라 줄 단위로 읽는다."""
    out = {}
    for line in LUCIDE_TS.read_text(encoding="utf-8").splitlines():
        m = _ENTRY.match(line)
        if m:
            out[m.group(1)] = json.loads(m.group(2))
    return out


# 경로 조각: ("M", (x, y)) | ("L", (x, y)) | ("C", (x1, y1, x2, y2, x, y)) | ("Q", (x1, y1, x, y)) | ("Z", ())


def _arc_to_cubic(x1, y1, rx, ry, phi_deg, large, sweep, x2, y2) -> list[tuple]:
    """SVG 호(끝점 표현)를 3차 베지어 조각으로 (SVG 1.1 부록 F.6.5, 조각당 90도 이하)."""
    if (x1, y1) == (x2, y2):
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [("L", (x2, y2))]
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx, cy = cp * cxp - sp * cyp + (x1 + x2) / 2, sp * cxp + cp * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, math.ceil(abs(dt) / (math.pi / 2) - 1e-9))
    step = dt / n
    k = 4 / 3 * math.tan(step / 4)
    segs = []

    def pt(t):
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        return cp * ex - sp * ey + cx, sp * ex + cp * ey + cy

    def deriv(t):
        ex, ey = -rx * math.sin(t), ry * math.cos(t)
        return cp * ex - sp * ey, sp * ex + cp * ey

    t = t1
    for i in range(n):
        ta, tb = t, t + step
        (ax, ay), (bx, by) = pt(ta), pt(tb)
        (dax, day), (dbx, dby) = deriv(ta), deriv(tb)
        end = (x2, y2) if i == n - 1 else (bx, by)
        segs.append(("C", (ax + k * dax, ay + k * day, bx - k * dbx, by - k * dby, *end)))
        t = tb
    return segs


_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_SEP = re.compile(r"[\s,]*")


class _Scanner:
    """경로 글자 읽기. 호(A)의 플래그는 구분자 없이 붙어 쓸 수 있어("a2 2 0 012-2") 한 글자로 읽는다."""

    def __init__(self, d: str) -> None:
        self.d, self.i = d, 0

    def skip(self) -> None:
        self.i = _SEP.match(self.d, self.i).end()

    def done(self) -> bool:
        self.skip()
        return self.i >= len(self.d)

    def command(self) -> str | None:
        self.skip()
        if self.i < len(self.d) and self.d[self.i] in _ARGS_ALL:
            self.i += 1
            return self.d[self.i - 1]
        return None

    def number(self) -> float:
        self.skip()
        m = _NUM.match(self.d, self.i)
        if not m:
            raise ValueError(f"숫자가 와야 함: {self.d[self.i : self.i + 12]!r}")
        self.i = m.end()
        return float(m.group(0))

    def flag(self) -> int:
        self.skip()
        if self.i >= len(self.d) or self.d[self.i] not in "01":
            raise ValueError(f"호 플래그가 와야 함: {self.d[self.i : self.i + 12]!r}")
        self.i += 1
        return int(self.d[self.i - 1])


_ARGS_ALL = "MmLlHhVvCcSsQqTtAaZz"


def parse_path(d: str) -> list[list[tuple]]:
    """SVG path d -> 하위 경로 목록 (각각 M 으로 시작). 상대 명령은 절대 좌표로 바꾼다."""
    sc = _Scanner(d)
    subs: list[list[tuple]] = []
    cur: list[tuple] = []
    x = y = sx = sy = 0.0
    last_c = last_q = None  # S, T 의 반사 제어점
    cmd = None
    while not sc.done():
        cmd = sc.command() or cmd
        if cmd is None:
            raise ValueError(f"경로가 명령으로 시작하지 않음: {d[:20]}")
        up, rel = cmd.upper(), cmd.islower()
        if up == "Z":
            if cur:
                cur.append(("Z", ()))
            x, y = sx, sy
            last_c = last_q = None
            cmd = None  # Z 뒤에는 새 명령이 와야 한다
            continue
        if up == "A":
            a = [sc.number(), sc.number(), sc.number(), sc.flag(), sc.flag(), sc.number(), sc.number()]
        else:
            a = [sc.number() for _ in range(_ARGS[up])]
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up == "M":
            x, y = a[0] + ox, a[1] + oy
            sx, sy = x, y
            cur = [("M", (x, y))]
            subs.append(cur)
            cmd = "l" if rel else "L"  # M 뒤의 좌표 쌍은 L
            last_c = last_q = None
            continue
        if up in ("C", "S"):
            r = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
            c = (a[0] + ox, a[1] + oy, a[2] + ox, a[3] + oy, a[4] + ox, a[5] + oy) if up == "C" else (*r, a[0] + ox, a[1] + oy, a[2] + ox, a[3] + oy)
            cur.append(("C", c))
            last_c, last_q, x, y = (c[2], c[3]), None, c[4], c[5]
            continue
        if up in ("Q", "T"):
            r = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
            q = (a[0] + ox, a[1] + oy, a[2] + ox, a[3] + oy) if up == "Q" else (*r, a[0] + ox, a[1] + oy)
            cur.append(("Q", q))
            last_q, last_c, x, y = (q[0], q[1]), None, q[2], q[3]
            continue
        if up == "L":
            x, y = a[0] + ox, a[1] + oy
            cur.append(("L", (x, y)))
        elif up == "H":
            x = a[0] + ox
            cur.append(("L", (x, y)))
        elif up == "V":
            y = a[0] + oy
            cur.append(("L", (x, y)))
        elif up == "A":
            ex, ey = a[5] + ox, a[6] + oy
            cur.extend(_arc_to_cubic(x, y, a[0], a[1], a[2], a[3], a[4], ex, ey))
            x, y = ex, ey
        last_c = last_q = None
    return [s for s in subs if len(s) > 1]


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> list[tuple]:
    """타원 = 사분원 베지어 4조각 (오른쪽 끝에서 시계 방향, SVG 좌표)."""
    kx, ky = 4 / 3 * math.tan(math.pi / 8) * rx, 4 / 3 * math.tan(math.pi / 8) * ry
    return [
        ("M", (cx + rx, cy)),
        ("C", (cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry)),
        ("C", (cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy)),
        ("C", (cx - rx, cy - ky, cx - kx, cy - ry, cx, cy - ry)),
        ("C", (cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy)),
        ("Z", ()),
    ]


def _rect(x: float, y: float, w: float, h: float, rx: float, ry: float) -> list[tuple]:
    rx, ry = min(rx, w / 2), min(ry, h / 2)
    if rx <= 0 or ry <= 0:
        return [("M", (x, y)), ("L", (x + w, y)), ("L", (x + w, y + h)), ("L", (x, y + h)), ("Z", ())]
    out = [("M", (x + rx, y)), ("L", (x + w - rx, y))]
    out += _arc_to_cubic(x + w - rx, y, rx, ry, 0, 0, 1, x + w, y + ry)
    out.append(("L", (x + w, y + h - ry)))
    out += _arc_to_cubic(x + w, y + h - ry, rx, ry, 0, 0, 1, x + w - rx, y + h)
    out.append(("L", (x + rx, y + h)))
    out += _arc_to_cubic(x + rx, y + h, rx, ry, 0, 0, 1, x, y + h - ry)
    out.append(("L", (x, y + ry)))
    out += _arc_to_cubic(x, y + ry, rx, ry, 0, 0, 1, x + rx, y)
    out.append(("Z", ()))
    return out


def icon_subpaths(name: str) -> list[tuple[bool, list[tuple]]]:
    """아이콘 하나의 모든 하위 경로 (채움 여부, 24 격자 좌표). 채움은 fill="currentColor" 인 노드(점 등). 이름이 없으면 KeyError."""
    out: list[tuple[bool, list[tuple]]] = []
    for tag, at in icon_nodes()[name]:
        filled = at.get("fill") == "currentColor"
        f = {k: float(v) for k, v in at.items() if k not in ("d", "points", "fill")}
        start = len(out)
        if tag == "path":
            out.extend(parse_path(at["d"]))
        elif tag == "circle":
            out.append(_ellipse(f["cx"], f["cy"], f["r"], f["r"]))
        elif tag == "ellipse":
            out.append(_ellipse(f["cx"], f["cy"], f["rx"], f["ry"]))
        elif tag == "line":
            out.append([("M", (f["x1"], f["y1"])), ("L", (f["x2"], f["y2"]))])
        elif tag == "polyline":
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", at["points"])]
            pts = list(zip(nums[::2], nums[1::2], strict=True))
            out.append([("M", pts[0]), *(("L", p) for p in pts[1:])])
        elif tag == "rect":
            rx = f.get("rx", f.get("ry", 0.0))
            ry = f.get("ry", rx)
            out.append(_rect(f.get("x", 0.0), f.get("y", 0.0), f["width"], f["height"], rx, ry))
        else:
            raise ValueError(f"허용 밖 태그: {tag}")
        out[start:] = [(filled, sub) for sub in out[start:]]
    return out


def _p(x: float, y: float) -> str:
    return f'<a:pt x="{round(x * SCALE)}" y="{round(y * SCALE)}"/>'


def cust_geom_xml(name: str) -> str:
    """<a:custGeom> 문자열 (a: 네임스페이스 접두어). 선 경로는 fill="none", 채움 노드만 도형 채움을 쓴다."""
    size = GRID * SCALE
    paths = []
    for filled, sub in icon_subpaths(name):
        parts = []
        for op, v in sub:
            if op == "M":
                parts.append(f"<a:moveTo>{_p(*v)}</a:moveTo>")
            elif op == "L":
                parts.append(f"<a:lnTo>{_p(*v)}</a:lnTo>")
            elif op == "C":
                parts.append(f"<a:cubicBezTo>{_p(v[0], v[1])}{_p(v[2], v[3])}{_p(v[4], v[5])}</a:cubicBezTo>")
            elif op == "Q":
                parts.append(f"<a:quadBezTo>{_p(v[0], v[1])}{_p(v[2], v[3])}</a:quadBezTo>")
            else:
                parts.append("<a:close/>")
        fill = "" if filled else ' fill="none"'  # 채움 경로는 도형 채움 색(선 색과 같게)을 쓴다
        paths.append(f'<a:path w="{size}" h="{size}"{fill}>{"".join(parts)}</a:path>')
    return ('<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst>{"".join(paths)}</a:pathLst></a:custGeom>')  # fmt: skip
