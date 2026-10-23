"""scripts/check_video_rules.py: 화면 글·대본의 회사 규칙 점검 (PASS, SOURCE_MISMATCH, MISSING, 지어낸 숫자 후보)."""

from scripts.check_video_rules import check

RULES = [
    {"id": 1, "name": "90일", "groups": [["90일"], ["비밀번호"]]},
    {"id": 2, "name": "7700", "groups": [["7700"]]},
    {"id": 3, "name": "모래금고", "groups": [["모래금고"]]},
    {"id": 4, "name": "노란 스티커", "groups": [["노란스티커"]]},
]
CHUNKS = {"c1": "비밀번호는 **90일마다** 바꾼다.", "c2": "유출은 내선 7700 으로 알린다."}


def scene(title, bullets, **kw):
    return {"title": title, "template": "explain_lines", "bullets": bullets, "source_text": kw.pop("source_text", ""), **kw}


def test_check_statuses_and_numbers():
    scenes_in = [
        scene("비밀번호", ["90일마다 바꿔요"]),
        scene("신고", ["바로 알려요"]),
        scene("공용 계정", ["모래금고에서 신청"]),
    ]
    rows = [{"sources": ["c1"]}, {"sources": ["c2"]}, {"sources": []}]
    scripts = [{"script": "{{e1}}비밀번호는 90일마다 바꿔요. 3번 강조해요."}, {"script": "{{e1}}내선 7700 으로 알려요."}, {"script": "{{e1}}신청해요."}]
    res = check(scenes_in, rows, scripts, CHUNKS, RULES)
    st = {r["id"]: (r["status"], r["scenes"]) for r in res["rules"]}
    assert st[1] == ("PASS", ["1(화면+대본)"])
    assert st[2] == ("PASS", ["2(대본)"])  # 화면에는 없고 대본에만
    assert st[3] == ("SOURCE_MISMATCH", ["3(화면)"])  # 근거 글에 없음
    assert st[4][0] == "MISSING"  # 공백 무시: "노란 스티커" 도 찾지만 어디에도 없음
    assert res["unsupported_numbers"] == [{"scene": 1, "where": "대본", "numbers": ["3번"]}]


def test_source_text_counts_as_grounding():
    scenes_in = [scene("정리", ["모래금고에서 신청"], source_text="공용 계정은 '모래금고'에서 신청한다")]
    res = check(scenes_in, [{"sources": []}], [{"script": ""}], CHUNKS, RULES[2:3])
    assert res["rules"][0]["status"] == "PASS"


def test_unfinished_folder_message(tmp_path, capsys):
    from scripts.check_video_rules import main

    (tmp_path / "1_scenes").mkdir()
    (tmp_path / "1_scenes" / "scenes_input.json").write_text('{"scenes": []}')
    (tmp_path / "1_scenes" / "plan.json").write_text('{"scenes": []}')
    assert main([str(tmp_path), "unused.json"]) == 2
    assert "2_script/scenes.json 이 없음: 대본 단계가 끝나지 않았다" in capsys.readouterr().err
