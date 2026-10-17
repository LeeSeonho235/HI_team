import json
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
BAD = SERVER.parent / "samples" / "bad_deck.pptx"

pytestmark = pytest.mark.skipif(not BAD.exists(), reason="samples/ missing")


def test_cli_writes_json_and_media(tmp_path):
    out = tmp_path / "import"
    r = subprocess.run(
        [sys.executable, "-m", "pipeline.import_", str(BAD), "--out", str(out)],
        cwd=SERVER,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "slides.json").read_text(encoding="utf-8"))
    assert data["source"] == "bad_deck.pptx"
    assert len(data["slides"]) == 8
    assert (out / "media" / "slide04_img1.png").exists()
