"""열린 가입(AUTH_OPEN_SIGNUP): 꺼져 있으면 예전과 같고, 켜면 이메일 인증이 끝난 로그인 사용자는 허용 목록 밖이어도 일반 사용자다.
진짜 Supabase 호출 없음. 이메일은 모두 example.com 가짜 값이다. 기존 test_auth.py 의 도구를 그대로 쓴다."""

import pytest
from test_api import upload, wait_state  # noqa: F401
from test_auth import ADMIN, ALICE, HEADER, KEYS, OUTSIDER, SUPABASE, Env, auth, jwks_cache
from test_api_doc import review_job

from api import real_run
from api.main import create_app
from api.uploads import ApiError

VERIFIED = {"user_metadata": {"email_verified": True}}


class OpenEnv(Env):
    def __init__(self, tmp_path, open_signup=True, **kw):
        super().__init__(tmp_path, auth_open_signup=open_signup, **kw)
        gate = auth.AuthGate(supabase_url=SUPABASE, allowed=auth.split_emails(self.settings.allowed_emails), admins=auth.split_emails(self.settings.admin_emails),
                             signer=self.signer, jwks=jwks_cache(), job_meta=auth.job_meta_reader(self.root), open_signup=open_signup)  # fmt: skip
        self.app = create_app(self.settings, manager=self.manager, gate=gate)

    def client(self, email=None, **extra):
        from fastapi.testclient import TestClient

        return TestClient(self.app, headers={HEADER: KEYS.token(email, **extra)} if email else {})


def test_off_by_default_refuses_verified_outsider_and_config_has_no_signup_key(tmp_path):
    e = OpenEnv(tmp_path, open_signup=False)
    with e.client(OUTSIDER, **VERIFIED) as c:
        r = c.get("/api/jobs")
        assert r.status_code == 403 and r.json()["error"] == "forbidden"
        assert "signup" not in c.get("/api/config").json()["auth"]
    with e.client(ALICE) as c:  # 허용 목록 사용자는 인증 클레임 없이도 예전처럼 통과
        assert c.get("/api/jobs").status_code == 200


def test_on_config_exposes_signup_flag(tmp_path):
    e = OpenEnv(tmp_path)
    with e.client() as c:
        assert c.get("/api/config").json()["auth"]["signup"] is True


def test_on_verified_outsider_is_a_regular_user(tmp_path):
    e = OpenEnv(tmp_path)
    with e.client(OUTSIDER, **VERIFIED) as c:
        assert c.get("/api/jobs").status_code == 200
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
    assert e.manager.wait_idle()
    assert e.meta(job_id)["owner"] == OUTSIDER  # 소유자는 가입한 이메일
    with e.client(ALICE) as c:  # 남의 작업은 보이지 않는다
        assert c.get(f"/api/jobs/{job_id}").json()["error"] == "job_not_found"


@pytest.mark.parametrize("extra", [{}, {"user_metadata": {}}, {"user_metadata": {"email_verified": False}}, {"user_metadata": {"email_verified": "true"}},
                                   {"user_metadata": "x"}, {"app_metadata": {"email_verified": True}}])
def test_on_unverified_or_missing_claim_is_refused(tmp_path, extra):
    e = OpenEnv(tmp_path)
    with e.client(OUTSIDER, **extra) as c:
        r = c.get("/api/jobs")
        assert r.status_code == 403 and r.json()["error"] == "forbidden"


def test_on_invalid_token_is_still_refused(tmp_path):
    e = OpenEnv(tmp_path)
    for kw in ({"exp": 1}, {"iss": "https://evil.example.com/auth/v1"}):
        with e.client(OUTSIDER, **VERIFIED, **kw) as c:
            assert c.get("/api/jobs").json()["error"] == "invalid_token"
    with e.client() as c:
        assert c.get("/api/jobs").json()["error"] == "login_required"


def test_on_admin_stays_limited_to_admin_emails(tmp_path):
    e = OpenEnv(tmp_path, web_allow_real=True, web_admin_token="tok-ADMIN-789")
    with e.client(ALICE) as c:
        job_id, _ = review_job(c)
    with e.client(OUTSIDER, **VERIFIED) as c:  # 가입 사용자는 관리자가 아니다 (남의 작업은 404, 진짜 실행 승인 경로는 403)
        assert c.post(f"/api/jobs/{job_id}/real-estimate").status_code in {403, 404}
        assert auth.Principal(email=OUTSIDER, sub="u", is_admin=False).is_admin is False
    gate = e.app.state.__dict__.get("gate")
    assert gate is None or OUTSIDER not in gate.admins
    with e.client(ADMIN) as c:
        assert c.post(f"/api/jobs/{job_id}/real-estimate").json().get("error") not in {"forbidden", "login_required", "invalid_token"}


def test_on_principal_is_not_admin_and_admin_list_unchanged():
    gate = auth.AuthGate(supabase_url=SUPABASE, allowed=frozenset(), admins=auth.split_emails(ADMIN), signer=auth.UrlSigner(b"s", 60),
                         jwks=jwks_cache(), job_meta=lambda _id: None, open_signup=True)  # fmt: skip
    p = gate.principal(KEYS.token(OUTSIDER, **VERIFIED))
    assert p.email == OUTSIDER and p.is_admin is False
    assert gate.admins == frozenset({ADMIN})


def test_on_user_limits_still_apply_to_signed_up_users(tmp_path):
    u = real_run.Usage(tmp_path / "real")
    u.user_chars, u.user_jobs, u.owner_of = 2000, 3, {"j1": OUTSIDER, "j2": OUTSIDER}.get
    day = u.day()
    u.reserve("j1", 1500, 6000, day)
    with pytest.raises(ApiError) as e:
        u.reserve("j2", 600, 6000, day)
    assert e.value.extra == {"exceeded": ["user_chars_exceeded"]}
    with pytest.raises(ApiError) as e:
        u.reserve("jx", 1, 1000, day, owner=OUTSIDER)  # 전체 상한도 그대로
    assert e.value.extra == {"exceeded": ["daily_chars_exceeded"]}
