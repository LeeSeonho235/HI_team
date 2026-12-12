"""회사 도메인 가입(ALLOWED_EMAIL_DOMAINS): 비우면 예전과 같고, 적으면 이메일 인증을 마친 그 도메인 계정은 허용 목록 밖이어도 일반 사용자다.
진짜 Supabase 호출 없음. 이메일과 도메인은 모두 example.com 계열 가짜 값이다. 기존 test_auth.py 의 도구를 그대로 쓴다."""

import pytest
from test_auth import ADMIN, ALICE, HEADER, KEYS, OUTSIDER, SUPABASE, Env, auth, jwks_cache

from api.main import create_app

VERIFIED = {"user_metadata": {"email_verified": True}}
STAFF = "staff@corp.example.com"  # 회사 도메인 사용자 (허용 목록에는 없다)


class DomainEnv(Env):
    def __init__(self, tmp_path, domains="corp.example.com", **kw):
        super().__init__(tmp_path, allowed_email_domains=domains, **kw)
        gate = auth.AuthGate(supabase_url=SUPABASE, allowed=auth.split_emails(self.settings.allowed_emails), admins=auth.split_emails(self.settings.admin_emails),
                             signer=self.signer, jwks=jwks_cache(), job_meta=auth.job_meta_reader(self.root),
                             allowed_domains=auth.split_domains(self.settings.allowed_email_domains))  # fmt: skip
        self.app = create_app(self.settings, manager=self.manager, gate=gate)

    def client(self, email=None, **extra):
        from fastapi.testclient import TestClient

        return TestClient(self.app, headers={HEADER: KEYS.token(email, **extra)} if email else {})


def test_split_domains_cleans_and_rejects_bad_values():
    assert auth.split_domains("") == frozenset()
    assert auth.split_domains(" Corp.Example.com , @other.example ,") == frozenset({"corp.example.com", "other.example"})
    for bad in ("corp", "*.corp.example.com", "corp..example.com", "corp.example.com/x", "a@b.example", "-corp.example.com"):
        with pytest.raises(ValueError):
            auth.split_domains(bad)


def test_off_by_default_config_and_access_are_unchanged(tmp_path):
    e = DomainEnv(tmp_path, domains="")
    with e.client(STAFF, **VERIFIED) as c:
        assert c.get("/api/jobs").json()["error"] == "forbidden"
        a = c.get("/api/config").json()["auth"]
        assert "signup" not in a and "signup_domains" not in a
    with e.client(ALICE) as c:
        assert c.get("/api/jobs").status_code == 200


def test_on_verified_company_account_is_a_regular_user_and_config_opens_signup(tmp_path):
    e = DomainEnv(tmp_path)
    with e.client(STAFF, **VERIFIED) as c:
        assert c.get("/api/jobs").status_code == 200
        a = c.get("/api/config").json()["auth"]
        assert a["signup"] is True and a["signup_domains"] == ["corp.example.com"]


@pytest.mark.parametrize("email", [OUTSIDER, "staff@evil-corp.example.com", "staff@sub.corp.example.com", "staff@corp.example.com.evil.example"])
def test_on_other_domains_are_refused_even_when_verified(tmp_path, email):
    e = DomainEnv(tmp_path)
    with e.client(email, **VERIFIED) as c:
        r = c.get("/api/jobs")
        assert r.status_code == 403 and r.json()["error"] == "forbidden"


@pytest.mark.parametrize("extra", [{}, {"user_metadata": {}}, {"user_metadata": {"email_verified": False}}, {"user_metadata": {"email_verified": "true"}}])
def test_on_unverified_company_account_is_refused(tmp_path, extra):
    e = DomainEnv(tmp_path)
    with e.client(STAFF, **extra) as c:
        assert c.get("/api/jobs").json()["error"] == "forbidden"


def test_company_domain_never_makes_an_admin():
    gate = auth.AuthGate(supabase_url=SUPABASE, allowed=frozenset(), admins=auth.split_emails(ADMIN), signer=auth.UrlSigner(b"s", 60),
                         jwks=jwks_cache(), job_meta=lambda _id: None, allowed_domains=frozenset({"example.com"}))  # fmt: skip
    p = gate.principal(KEYS.token(OUTSIDER, **VERIFIED))  # 관리자와 같은 도메인이어도
    assert p.email == OUTSIDER and p.is_admin is False


def test_bad_domain_setting_refuses_to_start(tmp_path):
    e = Env(tmp_path)
    s = e.settings.model_copy(update={"allowed_email_domains": "*.corp.example.com"})
    with pytest.raises(ValueError):
        auth.make_gate(s, lambda _id: None)
