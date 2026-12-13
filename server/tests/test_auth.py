"""로그인(Supabase) 검증: JWT(ES256, JWKS), 허용 이메일, 작업 접근 규칙, 서명 주소, 사용자별 하루 상한, assign_owner.
진짜 Supabase 호출 없음 (JWKS 는 가짜 함수). 이메일은 모두 example.com 가짜 값이다. AUTH_REQUIRED 가 꺼져 있으면 예전과 같다는 것도 고정한다."""

import base64
import json
import re
import time
from functools import partial
from urllib.parse import parse_qsl

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from fastapi.testclient import TestClient
from test_api import FakeRender, make, pipeline_run_fn, upload, wait_state  # noqa: F401
from test_api_doc import MD, review_job

from api import assign_owner, auth, real_run
from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from api.uploads import ApiError
from pipeline.outline_to_video import run_outline_to_video

SUPABASE = "https://proj.supabase.co"
ISS = f"{SUPABASE}/auth/v1"
ALICE, BOB, ADMIN, OUTSIDER = "alice@example.com", "bob@example.com", "admin@example.com", "mallory@example.com"
ENV = {"allowed_emails": f"{ALICE}, {BOB.upper()}", "admin_emails": ADMIN}
HEADER = "X-Auth-Token"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Keys:
    def __init__(self, kid="k1"):
        self.kid, self.priv = kid, ec.generate_private_key(ec.SECP256R1())

    def jwk(self):
        n = self.priv.public_key().public_numbers()
        return {"kty": "EC", "crv": "P-256", "kid": self.kid, "alg": "ES256", "x": b64(n.x.to_bytes(32, "big")), "y": b64(n.y.to_bytes(32, "big"))}

    def token(self, email=ALICE, *, alg="ES256", kid=None, exp=None, iss=ISS, aud="authenticated", sub="u-1", **extra):
        head = {"alg": alg, "typ": "JWT", "kid": kid or self.kid}
        body = {"iss": iss, "aud": aud, "sub": sub, "email": email, "exp": exp if exp is not None else time.time() + 3600, **extra}
        signing = f"{b64(json.dumps(head).encode())}.{b64(json.dumps(body).encode())}"
        r, s = utils.decode_dss_signature(self.priv.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{signing}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


KEYS = Keys()


def jwks_cache(keys=KEYS, calls=None):
    def fetch():
        if calls is not None:
            calls.append(1)
        return {"keys": [keys.jwk(), {"kty": "RSA", "kid": "rsa-1", "n": "AQAB", "e": "AQAB"}]}

    return auth.JwksCache(fetch)


# ---------------------------------------------------------------- JWT 검증


def verify(token, jwks=None):
    return auth.verify_jwt(token, jwks or jwks_cache(), issuer=ISS, now=time.time())


def test_valid_token_is_accepted():
    assert verify(KEYS.token())["email"] == ALICE


@pytest.mark.parametrize("kw", [
    {"alg": "HS256"}, {"alg": "none"}, {"alg": "RS256"}, {"exp": time.time() - 5}, {"iss": "https://evil.example.com/auth/v1"},
    {"aud": "anon"}, {"sub": ""}, {"email": 7}, {"is_anonymous": True}, {"kid": "unknown"}, {"nbf": time.time() + 600},
])
def test_bad_tokens_are_rejected(kw):
    with pytest.raises(ApiError) as e:
        verify(KEYS.token(**kw))
    assert e.value.code == "invalid_token"


def test_forged_signature_and_tampered_payload_are_rejected():
    other = Keys("k1")  # 같은 kid 의 다른 키로 서명
    with pytest.raises(ApiError):
        verify(other.token())
    head, body, sig = KEYS.token().split(".")
    forged = json.dumps({**json.loads(base64.urlsafe_b64decode(body + "==")), "email": ADMIN}).encode()
    with pytest.raises(ApiError):
        verify(f"{head}.{b64(forged)}.{sig}")
    for junk in ("", "a.b", "a.b.c.d", "x" * 9000, "!!.!!.!!"):
        with pytest.raises(ApiError):
            verify(junk)


def test_aud_list_is_accepted():
    assert verify(KEYS.token(aud=["authenticated", "x"]))["sub"] == "u-1"


def test_jwks_is_cached_and_unknown_kid_does_not_hammer_the_fetch():
    calls: list = []
    jwks = jwks_cache(calls=calls)
    for _ in range(3):
        verify(KEYS.token(), jwks)
    assert len(calls) == 1
    for _ in range(5):
        with pytest.raises(ApiError):
            verify(KEYS.token(kid="nope"), jwks)
    assert len(calls) == 1  # 30초 안에는 다시 받지 않는다


def test_jwks_failure_is_a_rejection_not_a_crash():
    def boom():
        raise OSError("network")

    with pytest.raises(ApiError):
        verify(KEYS.token(), auth.JwksCache(boom))


# ---------------------------------------------------------------- 앱: 꺼짐이면 예전과 같다


def test_off_changes_nothing(tmp_path):
    app, manager, settings = make(tmp_path, real_storage_dir=tmp_path / "real")
    assert not settings.auth_enabled() and app.state.usage.user_chars is None
    assert all(m.cls.__name__ != "AuthMiddleware" for m in app.user_middleware)
    with TestClient(app) as c:
        assert "auth" not in c.get("/api/config").json()
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        assert "scope" not in c.get("/api/jobs").json()["jobs"][0]
        lec = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert lec["video_url"] == f"/api/jobs/{job_id}/lectures/1/video?v={lec['video_version']}"  # 서명이 없으면 ?v=버전만 (덮어쓴 영상이 캐시에서 나오지 않게)
        assert "owner" not in json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        pre = c.options("/api/jobs", headers={"Origin": "http://localhost:3007", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-auth-token"})
        assert pre.status_code == 400  # 꺼져 있으면 허용 헤더에 X-Auth-Token 이 없다
        assert manager.wait_idle()
    assert not (tmp_path / "real").exists()


def test_off_version_query_follows_an_overwritten_video(tmp_path):
    """로그인이 꺼진 서버: 같은 이름으로 덮어쓰면 video_version 과 ?v= 가 바뀌어 브라우저 캐시(5분)의 옛 영상을 쓰지 않는다."""
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        before = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        mp4 = manager.store.lecture_file(settings.resolved_jobs_dir() / job_id, 1)
        mp4.write_bytes(mp4.read_bytes() + b"new")  # 다시 만들어 같은 이름으로 덮어씀
        after = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        assert after["video_version"] != before["video_version"]
        assert after["video_url"] == f"/api/jobs/{job_id}/lectures/1/video?v={after['video_version']}" != before["video_url"]
        assert c.get(after["video_url"]).content == mp4.read_bytes()
        assert manager.wait_idle()


def test_start_is_refused_when_auth_required_but_not_configured(tmp_path):
    for kw in ({"admin_emails": ADMIN}, {"supabase_url": SUPABASE}, {"supabase_url": "http://evil.example.com", "admin_emails": ADMIN}):
        with pytest.raises(ValueError):
            settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "j", auth_required=True, **kw)
            create_app(settings, manager=JobManager(settings, pipeline_run_fn(FakeRender())))


@pytest.mark.parametrize("env", ["prod", "production", " PROD ", "Production"])
def test_start_is_refused_in_prod_when_login_is_off_even_in_mock_mode(tmp_path, env):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "j", env=env)
    assert settings.is_prod() and not settings.auth_enabled() and not settings.real_enabled()  # mock 모드
    with pytest.raises(ValueError) as e:
        create_app(settings, manager=JobManager(settings, pipeline_run_fn(FakeRender())))
    msg = str(e.value)
    assert "시작을 거절" in msg and f"ENV={env.strip()}" in msg  # 이유
    assert "AUTH_REQUIRED=1" in msg and "SUPABASE_URL" in msg and "ADMIN_EMAILS" in msg and "ENV=dev" in msg  # 고치는 방법


def test_prod_from_the_environment_variable_is_refused_too(tmp_path, monkeypatch):
    monkeypatch.setenv("ENV", "prod")
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "j")
    assert settings.is_prod()
    with pytest.raises(ValueError, match="AUTH_REQUIRED=1"):
        create_app(settings, manager=JobManager(settings, pipeline_run_fn(FakeRender())))


@pytest.mark.parametrize("env", [None, "dev", "", "staging", "prod-test"])
def test_outside_prod_login_off_still_starts(tmp_path, env):
    app, manager, settings = make(tmp_path, **({} if env is None else {"env": env}))
    assert not settings.is_prod() and not settings.auth_enabled()
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200


def test_prod_with_login_configured_starts(tmp_path):
    e = Env(tmp_path, env="prod")
    assert e.settings.is_prod() and e.settings.auth_enabled()
    with e.client() as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/jobs").status_code == 401  # 로그인이 켜져 있다


# ---------------------------------------------------------------- 앱: 켜짐


class Env:
    def __init__(self, tmp_path, now=None, **kw):
        kw.setdefault("jobs_dir", tmp_path / "jobs")
        kw.setdefault("real_storage_dir", tmp_path / "real")
        kw.setdefault("upload_rate_per_min", 0)
        self.settings = ApiSettings(_env_file=None, auth_required=True, supabase_url=SUPABASE, supabase_anon_key="anon-public-key", **ENV, **kw)
        self.now = [time.time()] if now is None else now
        self.root = self.settings.resolved_jobs_dir()
        self.signer = auth.UrlSigner(b"test-secret", 3600, clock=lambda: self.now[0])
        gate = auth.AuthGate(supabase_url=SUPABASE, allowed=auth.split_emails(ENV["allowed_emails"]), admins=auth.split_emails(ENV["admin_emails"]),
                             signer=self.signer, jwks=jwks_cache(), job_meta=auth.job_meta_reader(self.root))  # fmt: skip
        render = FakeRender()  # 흐름 B 도 가짜 렌더러로 (기본값이면 진짜 Remotion 렌더가 뜬다)
        self.manager = JobManager(self.settings, pipeline_run_fn(render), video_fn=partial(run_outline_to_video, render=render, probe=render.probe, concat=render.concat))
        self.app = create_app(self.settings, manager=self.manager, gate=gate)

    def client(self, email=None, **kw):
        return TestClient(self.app, headers={HEADER: KEYS.token(email)} if email else {}, **kw)

    def meta(self, job_id):
        return json.loads((self.root / job_id / "job.json").read_text(encoding="utf-8"))

    def set_owner(self, job_id, owner):
        assign_owner.assign(self.manager.store, job_id, owner)


def made_by(e, email=ALICE):
    with e.client(email) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
    assert e.manager.wait_idle()
    return job_id


def test_login_is_required_except_health_and_config(tmp_path):
    e = Env(tmp_path)
    with e.client() as c:
        assert c.get("/api/health").status_code == 200
        cfg = c.get("/api/config").json()
        assert cfg["auth"] == {"required": True, "supabase_url": SUPABASE, "supabase_anon_key": "anon-public-key"}
        for r in (c.get("/api/jobs"), c.post("/api/jobs", files={"file": ("a.pptx", b"x")}), c.post("/api/doc-jobs", data={"topic": "t"}),
                  c.get("/api/jobs/" + "a" * 32), c.post("/api/jobs/" + "a" * 32 + "/approve")):
            assert r.status_code == 401 and r.json()["error"] == "login_required"
        assert e.root.exists() is False or not list(e.root.iterdir())  # 아무것도 저장되지 않았다
    with e.client(OUTSIDER) as c:
        r = c.get("/api/jobs")
        assert r.status_code == 403 and r.json()["error"] == "forbidden"
    with TestClient(e.app, headers={HEADER: "garbage"}) as c:
        assert c.get("/api/jobs").json()["error"] == "invalid_token"
    with TestClient(e.app, headers={HEADER: KEYS.token(exp=time.time() - 1)}) as c:
        assert c.get("/api/jobs").json()["error"] == "invalid_token"
    with TestClient(e.app, headers={HEADER: KEYS.token(BOB.upper())}) as c:  # 허용 목록과 토큰의 이메일 대소문자는 구분하지 않는다
        assert c.get("/api/jobs").status_code == 200


def test_upload_records_owner_and_other_users_cannot_see_it(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    assert e.meta(job_id)["owner"] == ALICE
    with e.client(BOB) as c:
        for path in (f"/api/jobs/{job_id}", f"/api/jobs/{job_id}/scenes", f"/api/jobs/{job_id}/lectures/1/video"):
            r = c.get(path)
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert c.post(f"/api/jobs/{job_id}/scenes/1/check", json={"script": "x"}).status_code == 404
        assert c.post(f"/api/jobs/{job_id}/scenes/1/speak", json={"text": "x"}).status_code == 404
        assert c.get("/api/jobs").json()["jobs"] == []
    with e.client(ALICE) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
        assert [j["scope"] for j in c.get("/api/jobs").json()["jobs"]] == ["mine"]
        assert c.get(f"/api/jobs/{job_id}/scenes").status_code == 200
    with e.client(ADMIN) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
        assert [j["scope"] for j in c.get("/api/jobs").json()["jobs"]] == ["other"]


def test_unowned_jobs_are_admin_only_and_legacy_public_jobs_show_everything_but_edits(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    e.set_owner(job_id, None)
    with e.client(ALICE) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 404  # 소유자 없는 기존 작업은 관리자만
    with e.client(ADMIN) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
    e.set_owner(job_id, "PUBLIC")
    assert e.meta(job_id)["owner"] == "public"
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert body["state"] == "done" and [j["scope"] for j in c.get("/api/jobs").json()["jobs"]] == ["public"]
        assert c.get(body["result"]["lectures"][0]["video_url"]).status_code == 200  # 영상은 본다
        assert c.get(f"/api/jobs/{job_id}/scenes").status_code == 200  # 전체 공개는 대본도 본다 (docs/visibility/README.md)
        assert c.post(f"/api/jobs/{job_id}/scenes/1/check", json={"script": "x"}).status_code == 404  # 고치기는 소유자와 관리자만
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 404


def test_registered_examples_are_visible_to_every_allowed_user(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    meta = e.meta(job_id)
    (e.root / job_id / "job.json").write_text(json.dumps({k: v for k, v in meta.items() if k != "owner"} | {"kind": "example"}), encoding="utf-8")
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
        assert [j["scope"] for j in c.get("/api/jobs").json()["jobs"]] == ["public"]


def test_signed_urls_replace_the_header_for_media_only(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        url = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]["video_url"]
    path, _, query = url.partition("?")
    assert path == f"/api/jobs/{job_id}/lectures/1/video" and query.startswith("exp=")
    with e.client() as anon:  # 헤더 없이도 서명 주소는 된다 (<video> 는 헤더를 못 보낸다)
        assert anon.get(url).status_code == 200
        assert anon.get(url, headers={"Range": "bytes=0-1"}).status_code == 206
        assert anon.get(path).status_code == 401
        sig = query.split("sig=")[1]
        for bad in (f"{path}?exp={query.split('&')[0][4:]}&sig={'0' * 64}", f"{path}?{query}&x=1", f"{path}?exp=1&sig={sig}",
                    f"/api/jobs/{job_id}/lectures/2/video?{query}", f"/api/jobs/{job_id}?{query}", f"/api/jobs/{job_id}/scenes?{query}"):
            assert anon.get(bad).status_code in (401, 404), bad
        assert anon.post(url).status_code in (401, 405)
        e.now[0] += 3601  # 만료
        r = anon.get(url)
        assert r.status_code == 401 and r.json()["error"] == "login_required"


def test_signed_video_url_has_no_version_query_and_is_signed_again_after_overwrite(tmp_path):
    """서명 주소에는 ?v= 를 넣지 않는다 (valid 는 exp·sig 두 개만). 버전은 따로 오고, 덮어쓴 뒤 새로 받은 주소는 새 서명이다."""
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        before = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
        path, _, query = before["video_url"].partition("?")
        assert path == f"/api/jobs/{job_id}/lectures/1/video" and set(dict(parse_qsl(query))) == {"exp", "sig"}
        assert e.signer.valid(path, query) and re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", before["video_version"])
        mp4 = e.manager.store.lecture_file(e.root / job_id, 1)
        mp4.write_bytes(mp4.read_bytes() + b"new")
        e.now[0] += 5  # 덮어쓴 뒤 화면이 다시 받는 응답
        after = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]
    path2, _, query2 = after["video_url"].partition("?")
    assert after["video_version"] != before["video_version"] and after["video_url"] != before["video_url"]
    assert path2 == path and set(dict(parse_qsl(query2))) == {"exp", "sig"} and e.signer.valid(path2, query2)
    with e.client() as anon:
        assert anon.get(after["video_url"]).content == mp4.read_bytes()


def test_signed_url_of_one_job_does_not_open_another(tmp_path):
    e = Env(tmp_path)
    a, b = made_by(e, ALICE), made_by(e, BOB)
    with e.client(ALICE) as c:
        _, _, query = c.get(f"/api/jobs/{a}").json()["result"]["lectures"][0]["video_url"].partition("?")
    with e.client() as anon:
        assert anon.get(f"/api/jobs/{b}/lectures/1/video?{query}").status_code == 401


def test_doc_flow_owner_outline_and_pptx_url(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        job_id, body = review_job(c)
        assert body["state"] == "review" and e.meta(job_id)["owner"] == ALICE
        assert c.get(f"/api/jobs/{job_id}/outline").status_code == 200
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}/outline").status_code == 404
        assert c.put(f"/api/jobs/{job_id}/outline", json={}).status_code == 404
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 404
    with e.client(ALICE) as c:
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        done = wait_state(c, job_id, {"done", "failed"})
        url = done["result"]["pptx"]["url"]
        assert "?exp=" in url
        assert e.manager.wait_idle()
    with e.client() as anon:
        assert anon.get(url).status_code == 200  # 소유자에게 내준 서명 주소


def test_real_endpoints_need_an_admin_login_not_the_admin_header(tmp_path):
    e = Env(tmp_path, web_allow_real=True, web_admin_token="tok-ADMIN-789")
    with e.client(ALICE) as c:
        job_id, _ = review_job(c)
        for r in (c.post(f"/api/jobs/{job_id}/real-estimate", headers={"X-Admin-Token": "tok-ADMIN-789"}),
                  c.post(f"/api/jobs/{job_id}/real-approve", json={"estimate_hash": "0" * 64})):
            assert r.status_code == 403 and r.json()["error"] == "forbidden"
    with e.client(ADMIN) as c:  # 관리자 로그인이면 X-Admin-Token 없이 통과한다 (이 뒤의 동작은 기존 real 테스트가 고정)
        r = c.post(f"/api/jobs/{job_id}/real-estimate")
        assert r.json().get("error") not in {"forbidden", "admin_required", "login_required", "invalid_token", "real_disabled"}
    e2 = Env(tmp_path / "off")  # 진짜 실행이 꺼져 있으면 관리자도 real_disabled
    with e2.client(ADMIN) as c:
        job_id, _ = review_job(c)
        assert c.post(f"/api/jobs/{job_id}/real-estimate").json()["error"] == "real_disabled"


def test_cors_preflight_passes_and_allows_the_auth_header(tmp_path):
    e = Env(tmp_path, cors_origins="https://site.example.com")
    with e.client() as c:
        r = c.options("/api/jobs", headers={"Origin": "https://site.example.com", "Access-Control-Request-Method": "POST",
                                            "Access-Control-Request-Headers": "x-auth-token"})
        assert r.status_code == 200 and "x-auth-token" in r.headers["access-control-allow-headers"].lower()
        r = c.get("/api/jobs", headers={"Origin": "https://site.example.com"})
        assert r.status_code == 401 and r.headers["access-control-allow-origin"] == "https://site.example.com"


def test_error_bodies_never_echo_the_token(tmp_path):
    e = Env(tmp_path)
    tok = KEYS.token(OUTSIDER)
    with TestClient(e.app, headers={HEADER: tok}) as c:
        for r in (c.get("/api/jobs"), c.get("/api/jobs/" + "b" * 32)):
            assert tok not in r.text and OUTSIDER not in r.text


# ---------------------------------------------------------------- 사용자별 하루 상한 (Usage)


def usage_for(tmp_path, owners):
    u = real_run.Usage(tmp_path / "real")
    u.user_chars, u.user_jobs, u.owner_of = 2000, 3, owners.get
    return u


def test_user_chars_limit_is_per_owner_and_on_top_of_the_global_limit(tmp_path):
    u = usage_for(tmp_path, {"j1": ALICE, "j2": ALICE, "j3": BOB})
    day = u.day()
    u.reserve("j1", 1500, 6000, day)
    with pytest.raises(ApiError) as e:
        u.reserve("j2", 600, 6000, day)
    assert e.value.extra == {"exceeded": ["user_chars_exceeded"]}
    u.reserve("j3", 2000, 6000, day)  # 다른 사용자는 따로 센다
    with pytest.raises(ApiError) as e:
        u.reserve("jx", 1, 3500, day, owner=BOB)  # 전체 상한이 먼저 걸린다
    assert e.value.extra == {"exceeded": ["daily_chars_exceeded"]}
    assert u.user_used(ALICE) == 1500 and u.user_used(BOB) == 2000


def test_user_start_limit_counts_starts_not_scene_edits_and_refunds_only_unstarted(tmp_path):
    owners = {f"j{i}": ALICE for i in range(5)}
    u = usage_for(tmp_path, owners)
    day = u.day()
    for i in range(3):
        u.reserve(f"j{i}", 100, 6000, day)
    with pytest.raises(ApiError) as e:
        u.reserve("j3", 100, 6000, day)
    assert e.value.extra == {"exceeded": ["user_jobs_exceeded"]}
    u.reserve("j0:edit:abcd1234", 50, 6000, day)  # 씬 수정은 시작으로 세지 않는다 (글자는 센다)
    assert u.user_starts_count(ALICE) == 3 and u.user_used(ALICE) == 350
    u.release("j2", day)  # 음성 전에 실패: 글자만 환불, 시작 횟수는 그대로
    assert u.user_starts_count(ALICE) == 3 and u.user_used(ALICE) == 250
    u.reserve("j1", 120, 6000, day)  # 아직 예약이 남아 있는 작업의 재예약은 두 번 세지 않는다
    assert u.user_starts_count(ALICE) == 3 and u.user_used(ALICE) == 270


def test_user_start_is_returned_only_when_the_job_never_started(tmp_path):
    u = usage_for(tmp_path, {"j1": ALICE})
    day = u.day()
    u.reserve("j1", 100, 6000, day)
    u.release("j1", day, uncount=True)
    assert u.user_starts_count(ALICE) == 0 and u.user_used(ALICE) == 0


def test_without_limits_the_counter_file_is_byte_identical(tmp_path):
    plain, limited = real_run.Usage(tmp_path / "a"), real_run.Usage(tmp_path / "b")
    plain.owner_of = lambda _j: ALICE  # 상한이 없으면(로그인 꺼짐) 소유자를 조회하지도 기록하지도 않는다
    day = plain.day()
    for u in (plain, limited):
        u.reserve("j1", 100, 6000, day, max_starts=15)
    assert (tmp_path / "a" / f"usage-{day}.json").read_bytes() == (tmp_path / "b" / f"usage-{day}.json").read_bytes()
    assert "owners" not in (tmp_path / "a" / f"usage-{day}.json").read_text()


def test_unowned_jobs_are_not_limited_per_user(tmp_path):
    u = usage_for(tmp_path, {})
    u.reserve("j1", 5000, 6000, u.day())  # 소유자 없는 작업(관리자 전용)은 전체 상한만
    assert u.user_used(ALICE) == 0


def test_auto_mode_upload_is_refused_before_saving_when_the_user_is_at_the_cap(tmp_path, monkeypatch):
    from test_api_real import TOKEN, no_network  # noqa: F401  (가짜 키와 네트워크 차단)

    e = Env(tmp_path, web_allow_real=True, web_admin_token=TOKEN, web_real_auto=True)
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", "v")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "b")
    day = e.app.state.usage.day()
    e.app.state.usage.reserve("pre0000000000000000000000000000aa", 2000, 6000, day, owner=ALICE)
    with e.client(ALICE) as c:
        r = c.post("/api/jobs", files={"file": ("a.pptx", b"x")})
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and r.json()["exceeded"] == ["user_chars_exceeded"]
        assert not e.root.exists() or not list(e.root.iterdir())  # 파일을 저장하기 전에 거절


# ---------------------------------------------------------------- assign_owner


def test_assign_owner_cli(tmp_path, monkeypatch, capsys):
    e = Env(tmp_path)
    job_id = made_by(e)
    monkeypatch.setenv("JOBS_DIR", str(e.root))
    assert assign_owner.main([job_id, "Carol@Example.com"]) == 0
    assert e.meta(job_id)["owner"] == "carol@example.com" and capsys.readouterr().out.strip().splitlines()[-1] == f"{job_id[:8]}: owner carol@example.com"
    assert assign_owner.main([job_id, "public"]) == 0 and e.meta(job_id)["owner"] == "public"
    assert assign_owner.main([job_id, "--clear"]) == 0 and "owner" not in e.meta(job_id)
    assert assign_owner.main([job_id, "not-an-email"]) == 2
    assert assign_owner.main(["0" * 32, "public"]) == 1
    assert assign_owner.main(["short", "public"]) == 2
    assert e.meta(job_id).get("display_name")  # 다른 키는 그대로
