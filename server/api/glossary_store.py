"""계정(회사) 용어집: 한 번 등록한 읽는 법을 다음 영상부터 자동으로 쓴다.

- 저장: <glossary 폴더>/<계정 키>.json ({"words": {...}, "phrases": {...}}, 공통 사전·이 영상 용어집과 같은 형식).
  계정 키는 이메일의 sha256 앞 24자(파일 이름에 이메일을 쓰지 않는다). 로그인이 꺼진 서버는 공용 하나(shared).
- 적용: 업로드할 때 계정 용어집을 그 작업의 glossary.json 으로 복사한다(snapshot_into). 그 뒤 계정 용어집을 바꿔도 이미 만든 영상은 그대로다.
- 형식 검사는 media.speech.check_glossary, 낱말 구분(words/phrases)은 edit_scene.split_entries 와 같다.
"""

import hashlib
import json
import os
import threading
from pathlib import Path

from api.uploads import ApiError
from media.speech import GLOSSARY_FILE, PronunciationError, check_glossary
from pipeline.edit_scene import split_entries

SHARED = "shared"
_lock = threading.Lock()  # 같은 서버 프로세스 안에서 동시에 고치는 것을 막는다 (api.serve 는 프로세스 하나)


def account_key(owner: str | None) -> str:
    """계정 파일 이름: 이메일(소문자)의 sha256 앞 24자, 로그인이 꺼져 있으면 shared."""
    if not owner:
        return SHARED
    return hashlib.sha256(owner.strip().lower().encode("utf-8")).hexdigest()[:24]


class GlossaryStore:
    def __init__(self, root: Path, max_entries: int = 500) -> None:
        self.root = Path(root)
        self.max_entries = max_entries

    def path(self, owner: str | None) -> Path:
        return self.root / f"{account_key(owner)}.json"

    def load(self, owner: str | None) -> dict[str, dict]:
        """{"words": {...}, "phrases": {...}}. 없으면 빈 용어집. 깨진 파일은 빈 용어집으로 본다 (영상 만들기를 막지 않는다)."""
        path = self.path(owner)
        if not path.is_file() or path.is_symlink():
            return {"words": {}, "phrases": {}}
        try:
            lex = check_glossary(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, PronunciationError):
            return {"words": {}, "phrases": {}}
        return {"words": lex.words, "phrases": lex.phrases}

    def flat(self, owner: str | None) -> dict[str, str]:
        g = self.load(owner)
        return {**g["words"], **g["phrases"]}

    def update(self, owner: str | None, entries: dict[str, str | None]) -> dict[str, str]:
        """낱말 등록·지우기(값이 None). 형식이 틀리면 glossary_invalid, 상한을 넘으면 glossary_too_large. 바뀐 뒤의 용어집(낱말 → 읽는 법)."""
        with _lock:
            g = self.load(owner)
            for part, items in split_entries(entries).items():
                for k, v in items.items():
                    if v is None:
                        g[part].pop(k, None)
                    else:
                        g[part][k] = v
            try:
                check_glossary(g)
            except PronunciationError:
                raise ApiError("glossary_invalid") from None
            if len(g["words"]) + len(g["phrases"]) > self.max_entries:
                raise ApiError("glossary_too_large")
            self.root.mkdir(parents=True, exist_ok=True)
            path = self.path(owner)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        return {**g["words"], **g["phrases"]}

    def snapshot_into(self, owner: str | None, job_dir: Path) -> bool:
        """업로드한 작업 폴더에 계정 용어집을 glossary.json 으로 복사 (비어 있으면 쓰지 않아 작업 폴더가 예전과 같다). 썼으면 True."""
        g = self.load(owner)
        if not g["words"] and not g["phrases"]:
            return False
        (Path(job_dir) / GLOSSARY_FILE).write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return True
