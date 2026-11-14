"""AI 도우미 되돌리기: 클립·지문 보관으로 렌더 없이 복원한다 (가짜 렌더러·가짜 LLM만 사용, 실제 호출 없음).

기존 도우미 테스트의 fixture 를 가져다 쓰고, 거기 있는 테스트는 건드리지 않는다.
"""

import shutil

from test_api_scene_assist import SCENE, ctx  # noqa: F401
from test_api_scene_assist_undo import do_apply, finish, undo

from api import assist_undo, scene_assist
from pipeline import edit_scene as es


def rd_of(env):
    return es.ResultDir(env.video, es.LAYOUT_DOC)


def clip_paths(env, k=SCENE):
    d = rd_of(env).lecture_dir / "scenes" / f"{k:02d}"
    return d / "clip.mp4", d / "clip.fingerprint"


def test_apply_keeps_the_clip_and_fingerprint_of_the_scene_before_it(ctx):
    env = ctx.env
    clip, fp = clip_paths(env)
    old_clip, old_fp = clip.read_bytes(), fp.read_text()
    do_apply(ctx)
    d = assist_undo.clips_dir(rd_of(env), SCENE)
    assert (d / f"{SCENE:02d}.mp4").read_bytes() == old_clip and (d / f"{SCENE:02d}.fingerprint").read_text() == old_fp
    assert fp.read_text() != old_fp  # 적용 뒤의 클립은 새 지문
    assert not assist_undo._clips_tmp(rd_of(env), SCENE).exists()


def test_undo_with_matching_fingerprint_renders_zero_times_and_restores_the_clip(ctx):
    env = ctx.env
    clip, fp = clip_paths(env)
    old_clip, old_fp = clip.read_bytes(), fp.read_text()
    do_apply(ctx)
    env.render.scenes.clear()
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert env.render.scenes == []  # 렌더 0회
    assert clip.read_bytes() == old_clip and fp.read_text() == old_fp
    assert ctx.c.get(env.scenes()["lectures"][0]["video_url"]).status_code == 200
    assert not assist_undo.clips_dir(rd_of(env), SCENE).exists()  # 되돌린 뒤 저장본과 함께 정리


def test_undo_renders_when_the_fingerprint_does_not_match(ctx):
    env = ctx.env
    do_apply(ctx)
    d = assist_undo.clips_dir(rd_of(env), SCENE)
    (d / f"{SCENE:02d}.fingerprint").write_text("0" * 64)  # 렌더러·음성·그림이 바뀐 것과 같은 효과
    env.render.scenes.clear()
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert sorted(set(env.render.scenes)) == [SCENE]  # 잘못된 클립을 쓰지 않고 다시 렌더
    assert clip_paths(env)[1].read_text() != "0" * 64


def test_old_snapshot_without_clips_still_undoes_by_rendering(ctx):
    env = ctx.env
    do_apply(ctx)
    shutil.rmtree(assist_undo.clips_dir(rd_of(env), SCENE))  # 클립 보관 이전의 저장본
    env.render.scenes.clear()
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert sorted(set(env.render.scenes)) == [SCENE]


def test_clip_without_fingerprint_is_not_restored(ctx):
    env = ctx.env
    do_apply(ctx)
    d = assist_undo.clips_dir(rd_of(env), SCENE)
    (d / f"{SCENE:02d}.fingerprint").unlink()
    env.render.scenes.clear()
    assert undo(ctx).status_code == 202
    finish(ctx)
    assert sorted(set(env.render.scenes)) == [SCENE]


def test_failed_apply_leaves_no_clip_files(ctx):
    from test_api_scene_edit import EditRender

    env = ctx.env
    ctx.use(__import__("providers.llm.assist_mock", fromlist=["AssistMockLLM"]).AssistMockLLM())
    body = ctx.ask().json()
    ctx.env.manager.edit_fn.keywords["render"] = EditRender(fail=True)
    assert ctx.apply(body["proposal_id"]).status_code == 202
    env.wait_edit(states=("failed",))
    undo_dir = env.video / "edits" / assist_undo.UNDO_DIR
    assert not undo_dir.exists() or not list(undo_dir.glob("*clips*"))


def test_clips_are_stored_only_in_that_jobs_edits_folder(ctx):
    env = ctx.env
    before = {str(p) for p in env.dir.parent.rglob("*")}
    do_apply(ctx)
    new = {p for p in {str(p) for p in env.dir.parent.rglob("*")} - before if ".clips" in p.split("/jobs/", 1)[-1]}
    assert new and all(p.startswith(str(env.dir)) and "/edits/assist_undo/" in p for p in new)


def test_drop_removes_clips(ctx):
    env = ctx.env
    do_apply(ctx)
    rd = rd_of(env)
    assist_undo._clips_tmp(rd, SCENE).mkdir()
    assist_undo.drop(rd, SCENE)
    assert not assist_undo.clips_dir(rd, SCENE).exists() and not assist_undo._clips_tmp(rd, SCENE).exists()


def test_clip_scenes_include_only_neighbors_whose_transition_flags_change():
    ex = {"template": "explain_lines"}
    classic = {"template": "title_bullets"}
    assert scene_assist._clip_scenes([ex, ex, ex], [ex, ex, ex], 2) == [2]  # 같은 종류로 바꾸면 이웃 표시는 그대로
    assert scene_assist._clip_scenes([ex, ex, ex], [ex, classic, ex], 2) == [1, 2, 3]  # 설명형 -> 일반: 앞뒤 이웃의 slideOut·slideIn 이 바뀐다
    assert scene_assist._clip_scenes([ex, ex, ex], [classic, ex, ex], 1) == [1, 2]
    assert scene_assist._clip_scenes([classic, ex], [classic, ex], 1) == [1]
