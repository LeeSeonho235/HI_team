"""미리 계산용 업로드(doc-recommend, deck-estimate)도 본문을 읽는 도중에 413 으로 끊는다. 실제 호출 없음."""
import os

import pytest
from fastapi.testclient import TestClient

from tests.test_api import make


@pytest.mark.parametrize("path", ["/api/doc-recommend", "/api/deck-estimate"])
def test_estimate_uploads_are_cut_by_body_limit(tmp_path, path):
    app, _, _ = make(tmp_path, max_upload_mb=1)
    big = os.urandom(2 * 1024 * 1024)
    with TestClient(app) as c:
        r = c.post(path, files={"file": ("a.pptx", big, "application/octet-stream")})
        assert r.status_code == 413 and r.json()["error"] == "file_too_large"
        chunks = (big[i : i + 65536] for i in range(0, len(big), 65536))  # Content-Length 없이
        r = c.post(path, content=chunks, headers={"Content-Type": "multipart/form-data; boundary=x"})
        assert r.status_code == 413 and r.json()["error"] == "file_too_large"
