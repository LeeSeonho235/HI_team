"""api.cleanup: 지울 것이 없는데 작업이 상한의 80% 이상이면 --days 안내 한 줄."""
from api import cleanup
from api.jobs import write_json_atomic


def test_hint_when_nothing_to_delete_and_near_limit(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBS_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_STORED_JOBS", "5")
    for i in range(4):
        d = tmp_path / f"{i:032x}"
        d.mkdir()
        write_json_atomic(d / "status.json", {"state": "done"})
    assert cleanup.main([]) == 0
    assert "--days" in capsys.readouterr().out


def test_no_hint_when_far_from_limit(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBS_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_STORED_JOBS", "100")
    assert cleanup.main([]) == 0
    assert "--days" not in capsys.readouterr().out
