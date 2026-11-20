"""같은 이름 영상 번호 ("제목", "제목 (2)" …): 이어서 만들기와 PPT 진짜 승인에만. 소유자별, 번호 떼고 다시 붙이기, 80자, 동시 요청."""

import json
import threading

import pytest
from fastapi.testclient import TestClient
from test_api import upload, wait_state
from test_api_doc import MD, make, post_doc, review_job
from test_auth import ALICE, BOB, Env

from api import title_number as tn
from api.jobs import JobStore
from api.uploads import DISPLAY_NAME_MAX


def put(root, job_id, **meta):
    d = root / job_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.json").write_text(json.dumps(meta), encoding="utf-8")


def store_with(tmp_path, rows):
    for i, meta in enumerate(rows):
        put(tmp_path, f"{i:032x}", **meta)
    return JobStore(tmp_path)


# ---------------------------------------------------------------- 순수 함수


def test_split_and_with_number():
    assert tn.split_number("제목") == ("제목", 1)
    assert tn.split_number("제목 (2)") == ("제목", 2)
    assert tn.split_number("제목 (2) (2)") == ("제목 (2)", 2)
    assert tn.split_number("보고서 (2024)") == ("보고서 (2024)", 1)  # 연도는 번호가 아니다
    assert tn.split_number("제목 (1)") == ("제목 (1)", 1)
    assert tn.with_number("제목", 1) == "제목" and tn.with_number("제목", 3) == "제목 (3)"


def test_with_number_keeps_80_chars():
    long = "가" * 80
    out = tn.with_number(long, 12)
    assert len(out) == DISPLAY_NAME_MAX and out.endswith(" (12)")


def test_next_title_counts_by_owner_and_strips_the_number(tmp_path):
    s = store_with(tmp_path, [
        {"display_name": "수칙", "owner": "a@x.com"},
        {"display_name": "수칙 (2)", "owner": "a@x.com"},
        {"display_name": "수칙 (7)", "owner": "b@x.com"},  # 다른 사용자: 세지 않는다
        {"display_name": "수칙 (9)", "kind": "example"},
    ])
    assert tn.next_title(s, "수칙 (2)", "a@x.com") == "수칙 (3)"  # "(2) (2)" 가 아니다
    assert tn.next_title(s, "수칙", "a@x.com") == "수칙 (3)"
    assert tn.next_title(s, "수칙", "b@x.com") == "수칙 (8)"
    assert tn.next_title(s, "수칙", "c@x.com") == "수칙"  # 이 사용자에게 같은 이름이 없으면 번호 없음
    assert tn.next_title(s, "", "a@x.com") == ""


def test_next_title_is_unique_under_threads(tmp_path):
    s = store_with(tmp_path, [{"display_name": "수칙", "owner": "a@x.com"}])
    got = []

    def go(i):
        with tn.LOCK:
            name = tn.next_title(s, "수칙", "a@x.com")
            put(tmp_path, f"{i + 100:032x}", display_name=name, owner="a@x.com")
            got.append(name)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == sorted(f"수칙 ({n})" for n in range(2, 10))


# ---------------------------------------------------------------- 이어서 만들기 (서버 전체)


def continue_from(c, job_id, **kw):
    r = post_doc(c, from_job=job_id, **kw)
    assert r.status_code == 202, r.text
    new = r.json()["job_id"]
    assert wait_state(c, new, {"review", "failed"})["state"] == "review"
    return new


def name_of(c, job_id):
    return c.get(f"/api/jobs/{job_id}").json()["name"]


def test_continue_numbers_the_new_video_and_again_to_3_first_video_has_none(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        first = review_job(c)[0]
        assert name_of(c, first) == "사내 보안 수칙"  # 처음 영상은 번호 없음
        second = continue_from(c, first)
        assert name_of(c, second) == "사내 보안 수칙 (2)"
        third = continue_from(c, second)  # 번호가 붙은 영상에서 다시 이어서 만들기
        assert name_of(c, third) == "사내 보안 수칙 (3)"
        assert name_of(c, first) == "사내 보안 수칙"
        assert manager.wait_idle()


def test_reupload_of_the_same_material_is_not_numbered(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        first = review_job(c)[0]
        again = review_job(c)[0]  # from_job 없이 같은 자료를 다시 올림
        assert name_of(c, again) == name_of(c, first) == "사내 보안 수칙"
        assert manager.wait_idle()


def test_continue_with_a_new_topic_is_not_numbered(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        first = review_job(c)[0]
        other = continue_from(c, first, topic="다른 주제")
        assert name_of(c, other) == "다른 주제"
        assert manager.wait_idle()


def test_empty_topic_continue_renumbers_after_the_outline_title(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        first = review_job(c, topic="")[0]  # 주제 없음: 목차 제목이 이름이 된다
        base = name_of(c, first)
        assert base and not base.endswith(")")
        second = continue_from(c, first, topic="")
        assert name_of(c, second) == f"{base} (2)"  # 목차 제목으로 덮어쓴 뒤에도 번호가 다시 붙는다
        assert manager.wait_idle()


def test_numbers_do_not_mix_between_owners(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        a1 = review_job(c)[0]
        a2 = continue_from(c, a1)
        assert name_of(c, a2) == "사내 보안 수칙 (2)"
    assert e.manager.wait_idle()
    with e.client(BOB) as c:
        b1 = review_job(c)[0]  # 같은 이름이지만 다른 사용자의 처음 영상
        assert name_of(c, b1) == "사내 보안 수칙"
        b2 = continue_from(c, b1)
        assert name_of(c, b2) == "사내 보안 수칙 (2)"  # Alice 의 (2) 와 섞이지 않는다
    assert e.manager.wait_idle()


def test_concurrent_continues_get_different_numbers(tmp_path):
    app, manager, settings = make(tmp_path, max_running_jobs=5)
    with TestClient(app) as c:
        first = review_job(c)[0]
        out = []

        def go():
            r = post_doc(c, from_job=first)
            out.append(r.json()["job_id"] if r.status_code == 202 else r.status_code)

        ts = [threading.Thread(target=go) for _ in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        ids = [x for x in out if isinstance(x, str)]
        assert len(ids) >= 2
        for i in ids:
            wait_state(c, i, {"review", "failed"})
        names = [name_of(c, i) for i in ids]
        assert len(set(names)) == len(names) and "사내 보안 수칙" not in names
        assert manager.wait_idle()


def test_long_title_stays_within_80_chars(tmp_path):
    app, manager, settings = make(tmp_path)
    topic = "가" * 40  # 주제 상한 안의 긴 이름
    with TestClient(app) as c:
        first = review_job(c, topic=topic)[0]
        second = continue_from(c, first, topic=topic)
        n = name_of(c, second)
        assert len(n) <= DISPLAY_NAME_MAX and n.endswith(" (2)")
        assert manager.wait_idle()
