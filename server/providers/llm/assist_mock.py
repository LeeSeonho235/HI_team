"""AI 도우미의 가짜 LLM (ASSIST_PROVIDER=mock 과 테스트용). 네트워크 호출 없이 결정적인 답을 만든다.

프롬프트의 <scene>...</scene>(현재 장면 JSON)과 <request>...</request>(사용자 요청)만 읽는다.
요청에 낱말이 있으면 그 템플릿으로 바꾸고(단계 → explain_flow 등), 없으면 같은 템플릿을 유지한다.
화면 글은 현재 항목을 개수에 맞게 쓰고, 대본은 현재 글을 그대로 두고 마커만 다시 넣는다 (목소리는 그대로 캐시를 쓴다).
"""

import json
import re

from media.cues import parse_markers
from media.templates import TEMPLATES
from providers.base import T
from providers.llm.claude import LLMResponseError

_SCENE = re.compile(r"<scene>(.*?)</scene>", re.DOTALL)
_REQUEST = re.compile(r"<request>(.*?)</request>", re.DOTALL)
# 낱말 -> 바꿀 템플릿 (앞에 있는 것이 우선)
KEYWORDS = (("단계", "explain_flow"), ("체크", "explain_checklist"), ("강조", "explain_callout"), ("주의", "explain_callout"), ("문장", "explain_lines"))


def _markers_reinserted(script: str, n: int) -> str:
    """대본의 마커를 모두 지우고 문장 첫머리에 {{e1}}..{{eN}} 을 다시 넣는다 (문장이 모자라면 같은 문장 앞에 이어 붙인다)."""
    clean = parse_markers(script).clean_text.strip() if "{{" in script else script.strip()
    sentences = [s for s in re.split(r"(?<=[.!?。])\s+", clean) if s]
    if n == 0:
        return " ".join(sentences)
    last = len(sentences) - 1
    out = []
    for i, sent in enumerate(sentences):
        ids = [j for j in range(1, n + 1) if min(j - 1, last) == i]  # 문장이 마커보다 적으면 남는 마커는 마지막 문장 앞에 이어 붙인다
        out.append("".join(f"{{{{e{j}}}}}" for j in ids) + sent)
    return " ".join(out)


class AssistMockLLM:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.last_cached: bool | None = False

    def generate_json(self, system: str, prompt: str, schema: type[T], images: list[str] | None = None, timeout: float | None = None) -> T:
        self.calls.append((system, prompt))
        m = _SCENE.search(prompt)
        if not m:
            raise LLMResponseError("장면 정보를 찾지 못했습니다")
        cur = json.loads(m.group(1))
        req = (_REQUEST.search(prompt) or [None, ""])[1]
        bullets = [str(b) for b in cur.get("bullets", [])]
        if images:  # 사진이 함께 왔다: image_focus (캡션 0~3개, 마커는 사진 e1 + 캡션)
            caps = [b[:14].strip() for b in bullets[:3]]
            return schema.model_validate({"template": "image_focus", "title": cur["title"], "bullets": caps,
                                          "script": _markers_reinserted(cur["script"], len(caps) + 1)})  # fmt: skip
        default = cur["template"] if cur["template"] in TEMPLATES and TEMPLATES[cur["template"]].image == "none" else "explain_lines"  # 사진 빼기: 그림 없는 장면으로
        template = next((t for word, t in KEYWORDS if word in req), default)
        spec = TEMPLATES[template]
        n = max(spec.min_items, min(spec.max_items, len(bullets)))
        if template == "explain_callout":
            n = min(n, 2)
        fill = bullets[:n] + [f"{cur['title']} 확인 {i}" for i in range(len(bullets) + 1, n + 1)]
        if template != cur["template"]:  # 모양이 바뀌면 화면 글을 짧게 (설명형 줄 수 한도 안에 들어가게)
            fill = [b[:14].strip() for b in fill]
        out: dict = {"template": template, "title": cur["title"], "bullets": fill, "script": _markers_reinserted(cur["script"], n)}
        if template == "explain_callout":
            out["badge"] = "주의"
        if template == "explain_fanout":
            out["hub"] = cur["title"]
        return schema.model_validate(out)
