"""수강 기능 (api/learning.py): 퀴즈, 필수 강의, 수강 기록·현황. 가짜 렌더러와 가짜 로그인만 쓴다 (실제 API 호출 없음)."""

import json

from fastapi.testclient import TestClient
from test_api import make, upload, wait_state
from test_auth import ADMIN, ALICE, BOB, Env, made_by

from api import learning


def done_job(c, manager):
    job_id = upload(c).json()["job_id"]
    wait_state(c, job_id, {"done"})
    assert manager.wait_idle()
    return job_id


def set_learning(c, job_id, **body):
    return c.post(f"/api/jobs/{job_id}/learning", json=body)


def test_settings_default_off_and_quiz_has_no_answers(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        body = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()
        assert body["learning"] == {"required": False, "quiz": False} and body["questions"] == [] and body["can_edit"] is True
        assert body["record"]["max_sec"] == 0 and body["record"]["duration"] > 200

        r = set_learning(c, job_id, required=True, quiz=True)
        assert r.status_code == 200 and r.json()["learning"] == {"required": True, "quiz": True}
        body = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()
        qs = body["questions"]
        assert 2 <= len(qs) <= learning.MAX_QUESTIONS
        for q in qs:
            assert set(q) == {"id", "scene", "at", "title", "question", "choices"}  # 정답·해설은 보내지 않는다
            assert len(q["choices"]) == 4 and len(set(q["choices"])) == 4
        assert [q["at"] for q in qs] == sorted(q["at"] for q in qs)
        saved = json.loads((settings.resolved_jobs_dir() / job_id / "learning" / "quiz_1.json").read_text(encoding="utf-8"))
        assert saved["source"] == "rule" and saved["version"]


def test_rule_quiz_uses_only_screen_keywords_and_is_stable():
    scenes = [
        {"i": 1, "title": "표지", "template": "section_title", "bullets": [], "script": "", "start": 0, "end": 10},
        {"i": 2, "title": "계층을 나누는 이유", "template": "explain_fanout", "bullets": ["역할 분담", "부분 교체"], "script": "", "start": 10, "end": 40},
        {"i": 3, "title": "한눈에 보기", "template": "explain_lines", "bullets": ["응용", "표현", "세션"], "script": "", "start": 40, "end": 70},
        {"i": 4, "title": "한눈에 보기", "template": "explain_lines", "bullets": ["네트워크", "물리"], "script": "", "start": 70, "end": 100},
        {"i": 5, "title": "전송 계층", "template": "explain_table", "bullets": ["TCP", "UDP"], "script": "", "start": 100, "end": 110},
        {"i": 6, "title": "오늘의 핵심 요약", "template": "explain_lines", "bullets": ["요약 문장"], "script": "", "start": 110, "end": 120},
    ]
    a = learning.rule_quiz(scenes)
    assert a == learning.rule_quiz(scenes)  # 실행마다 같다
    assert [q["scene"] for q in a] == [2, 3, 4, 5]  # 표지와 마지막 요약 장면은 문제를 내지 않는다
    words = {b for s in scenes for b in s["bullets"]}
    for q in a:
        own = next(s for s in scenes if s["i"] == q["scene"])
        assert set(q["choices"]) <= words  # 원문 키워드만
        assert q["choices"][q["answer"]] in own["bullets"]
        same_title = {b for s in scenes if s["title"] == own["title"] for b in s["bullets"]}
        assert not ({c for i, c in enumerate(q["choices"]) if i != q["answer"]} & same_title)  # 같은 제목으로 나뉜 장면 키워드는 오답에 없다
        assert "요약 문장" not in q["choices"]


def test_answer_is_graded_on_server_and_first_answer_counts(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_learning(c, job_id, quiz=True)
        q = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()["questions"][0]
        first = c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": q["id"], "choice": 0}).json()
        right = first["answer"]
        assert first["correct"] is (right == 0) and first["explain"]
        again = c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": q["id"], "choice": right}).json()
        assert again["correct"] is True
        assert again["record"]["answers"][q["id"]] == {"choice": 0, "correct": right == 0}  # 점수는 첫 답 그대로
        assert c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": "s99", "choice": 0}).json()["error"] == "question_not_found"
        for bad in ({"id": q["id"]}, {"id": q["id"], "choice": 4}, {"id": q["id"], "choice": True}, {"id": "x", "choice": 0}, [1]):
            assert c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json=bad).json()["error"] == "bad_learning"


def test_watch_progress_cannot_jump_to_the_end(tmp_path):
    now = [1000.0]
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    rec = learning.update_watch(job_dir, 1, "a", 200.0, 300.0, None, clock=lambda: now[0])
    assert rec["max_sec"] == learning.JUMP_SLACK_SEC  # 첫 보고에서 끝으로 건너뛰어도 5초만 인정
    now[0] += 10
    rec = learning.update_watch(job_dir, 1, "a", 30.0, 300.0, None, clock=lambda: now[0])
    assert rec["max_sec"] == 30.0  # 10초 x 2.5 + 5 = 30 까지
    now[0] += 200
    rec = learning.update_watch(job_dir, 1, "a", 10.0, 300.0, None, clock=lambda: now[0])
    assert rec["max_sec"] == 30.0  # 뒤로 돌아가 다시 봐도 줄지 않는다
    now[0] += 200
    rec = learning.update_watch(job_dir, 1, "a", 299.0, 300.0, ["s2"], clock=lambda: now[0])
    assert rec["max_sec"] == 299.0 and "completed_at" not in rec  # 문제를 다 풀어야 끝
    rec = learning.update_watch(job_dir, 1, "a", 299.0, 300.0, None, clock=lambda: now[0])
    assert rec["completed_at"]


def test_report_needs_edit_rights_and_lists_users(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_learning(c, job_id, required=True, quiz=True)
        assert c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 3}).status_code == 200
        rep = c.get(f"/api/jobs/{job_id}/learning/report").json()
        assert rep["learning"] == {"required": True, "quiz": True}
        lec = rep["lectures"][0]
        assert lec["n"] == 1 and lec["questions"] >= 2 and lec["users"][0]["user"] == learning.LOCAL_USER
        assert lec["users"][0]["max_sec"] == 3 and lec["users"][0]["answered"] == 0
        for bad in ({}, {"required": 1}, {"other": True}, {"required": True, "x": False}):
            assert set_learning(c, job_id, **bad).json()["error"] == "bad_learning"


def test_viewer_of_public_job_can_record_but_not_change_settings_or_see_report(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    with e.client(ALICE) as c:
        assert c.post(f"/api/jobs/{job_id}/visibility", json={"visibility": "public"}).status_code == 200
        assert set_learning(c, job_id, required=True, quiz=True).status_code == 200
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()
        assert body["can_edit"] is False and body["learning"]["required"] is True and body["questions"]
        assert c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 2}).status_code == 200
        q = body["questions"][0]
        assert c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": q["id"], "choice": 1}).status_code == 200
        assert set_learning(c, job_id, required=False).json()["error"] == "job_not_found"
        assert c.get(f"/api/jobs/{job_id}/learning/report").json()["error"] == "job_not_found"
    for who in (ALICE, ADMIN):
        with e.client(who) as c:
            users = c.get(f"/api/jobs/{job_id}/learning/report").json()["lectures"][0]["users"]
            assert [u["user"] for u in users] == [BOB] and users[0]["answered"] == 1


def test_private_job_viewer_cannot_record(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    with e.client(BOB) as c:
        assert c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 2}).json()["error"] == "job_not_found"
        assert c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()["error"] == "job_not_found"


class FakeQuizLLM:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def generate_json(self, system, prompt, schema):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return schema.model_validate(reply)


def test_ai_quiz_retries_once_then_falls_back_to_rule(tmp_path):
    scenes = [
        {"i": 1, "title": "A", "template": "explain_lines", "bullets": ["가", "나"], "script": "s", "start": 0, "end": 10},
        {"i": 2, "title": "B", "template": "explain_lines", "bullets": ["다", "라"], "script": "s", "start": 10, "end": 20},
    ]
    good = {"questions": [{"scene": 2, "question": "B 장면의 핵심은?", "choices": ["다", "가", "나", "마"], "answer": 0, "explain": "다예요"}]}
    llm = FakeQuizLLM([ValueError("bad json"), good])
    assert learning.ai_quiz(llm, scenes)[0]["scene"] == 2 and llm.calls == 2
    llm = FakeQuizLLM([ValueError("x"), ValueError("y")])
    try:
        learning.ai_quiz(llm, scenes)
        raise AssertionError("should raise")
    except ValueError:
        pass
    assert llm.calls == 2
    unknown_scene = {"questions": [{"scene": 9, "question": "없는 장면?", "choices": ["1", "2", "3", "4"], "answer": 0}]}
    llm = FakeQuizLLM([unknown_scene, unknown_scene])
    try:
        learning.ai_quiz(llm, scenes)
        raise AssertionError("should raise")
    except ValueError:
        pass
