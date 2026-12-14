"""설치 점검(python -m api.doctor). 바깥 접속 없음 (접속 확인은 가짜 probe). 키·토큰 값이 출력에 나오지 않는지도 본다."""

import subprocess
import urllib.error

from api import doctor
from api.settings import ApiSettings
from core.config import Settings

SECRETS = {"anthropic_api_key": "sk-ant-DOCTOR-SECRET-1", "elevenlabs_api_key": "el-DOCTOR-SECRET-2", "openrouter_api_key": "sk-or-DOCTOR-SECRET-3"}


def api_settings(tmp_path, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("real_storage_dir", tmp_path / "real")
    return ApiSettings(_env_file=None, **kw)


def core_settings(**kw):
    return Settings(_env_file=None, **kw)


def levels(checks, name=None):
    return [c.level for c in checks if name is None or c.name == name]


def test_python_version():
    assert levels(doctor.check_python((3, 12))) == [doctor.OK]
    assert levels(doctor.check_python((3, 11))) == [doctor.FAIL]


def test_missing_tools_fail_and_missing_libreoffice_only_warns():
    have = {"node", "npx", "pdftoppm"}
    checks = doctor.check_tools(which=lambda t: f"/usr/bin/{t}" if t in have else None)
    assert levels(checks, "pdfinfo") == [doctor.FAIL]
    assert levels(checks, "node") == [doctor.OK]
    assert "ffmpeg" not in {c.name for c in checks}  # 시스템 FFmpeg 는 쓰지 않는다 (렌더러에 든 것을 쓴다)
    assert levels(checks, "soffice") == [doctor.WARN]
    assert levels(doctor.check_tools(which=lambda t: None, slide_images=False), "soffice") == [doctor.OK]


def test_fonts():
    def run(out):
        return lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")

    assert levels(doctor.check_fonts(run("Noto Sans CJK KR\nNanumGothic\n"))) == [doctor.OK]
    assert levels(doctor.check_fonts(run(""))) == [doctor.WARN]

    def missing(*a, **k):
        raise FileNotFoundError("fc-list")

    assert levels(doctor.check_fonts(missing)) == [doctor.WARN]


def ffmpeg_ok(*a, **k):
    return subprocess.CompletedProcess(a, 0, "ffmpeg version n7.1 Copyright\nconfiguration: ...", "")


def test_renderer_packages_and_prefetched_browser(tmp_path):
    r = tmp_path / "renderer"
    assert levels(doctor.check_renderer(r, run=ffmpeg_ok)) == [doctor.FAIL, doctor.WARN]
    (r / "node_modules" / "remotion").mkdir(parents=True)
    (r / "node_modules" / "@remotion" / "cli").mkdir(parents=True)
    shell = r / "node_modules" / ".remotion" / "chrome-headless-shell" / "linux64" / "chrome-headless-shell-linux64"
    shell.mkdir(parents=True)
    assert doctor.find_browser(r) is None  # 폴더만 있으면 아직 아니다
    (shell / "chrome-headless-shell").write_bytes(b"\x7fELF")
    assert doctor.find_browser(r) == shell / "chrome-headless-shell"
    assert levels(doctor.check_renderer(r, run=ffmpeg_ok)) == [doctor.OK, doctor.OK, doctor.OK]
    broken = doctor.check_renderer(r, run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"))
    assert levels(broken, "렌더러 FFmpeg") == [doctor.FAIL]


def test_configured_browser_executable(tmp_path):
    r = tmp_path / "renderer"
    exe = tmp_path / "chrome"
    assert levels(doctor.check_renderer(r, browser_executable=str(exe), run=ffmpeg_ok), "렌더용 브라우저") == [doctor.FAIL]
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert levels(doctor.check_renderer(r, browser_executable=str(exe), run=ffmpeg_ok), "렌더용 브라우저") == [doctor.OK]


def test_dirs_writable_and_disk_space(tmp_path):
    existing, later = tmp_path / "jobs", tmp_path / "not" / "yet"
    existing.mkdir()
    ok = doctor.check_dirs({"a": existing, "b": later}, disk_usage=lambda p: (0, 0, 50 * 1024**3))
    assert levels(ok) == [doctor.OK, doctor.OK, doctor.OK]
    assert not later.exists()  # 점검은 폴더를 만들지 않는다
    assert list(existing.iterdir()) == []  # 쓰기 확인 파일은 지웠다
    low = doctor.check_dirs({"a": existing}, disk_usage=lambda p: (0, 0, 0.5 * 1024**3))
    assert levels(low, "남은 디스크") == [doctor.FAIL]
    mid = doctor.check_dirs({"a": existing}, disk_usage=lambda p: (0, 0, 3 * 1024**3))
    assert levels(mid, "남은 디스크") == [doctor.WARN]


def test_settings_default_is_mock_and_login_off_warns(tmp_path):
    checks = doctor.check_settings(api_settings(tmp_path), core_settings())
    assert levels(checks, "로그인") == [doctor.WARN]
    assert levels(checks, "실제 AI 실행") == [doctor.OK]
    assert doctor.FAIL not in levels(checks)


def test_settings_prod_with_login_off_is_a_problem_even_in_mock_mode(tmp_path):
    for env in ("prod", " Production "):  # 서버(create_app)와 같은 조건: 시작이 거절되므로 주의가 아니라 문제
        checks = doctor.check_settings(api_settings(tmp_path, env=env), core_settings())
        login = [c for c in checks if c.name == "로그인"]
        assert [c.level for c in login] == [doctor.FAIL] and "시작을 거절" in login[0].detail and "AUTH_REQUIRED=1" in login[0].detail
        assert levels(checks, "실제 AI 실행") == [doctor.OK]  # mock 모드여도
    on = doctor.check_settings(api_settings(tmp_path, env="prod", auth_required=True, supabase_url="https://p.supabase.co",
                                            admin_emails="admin@example.com", allowed_email_domains="corp.example.com"), core_settings())  # fmt: skip
    assert levels(on, "로그인") == [doctor.OK]
    for env in ("dev", "", "staging", "prod-test"):  # 운영이 아니면 예전처럼 주의
        assert levels(doctor.check_settings(api_settings(tmp_path, env=env), core_settings()), "로그인") == [doctor.WARN]


def test_settings_unknown_env_warns_because_it_runs_like_dev(tmp_path):
    for env in ("staging", "prd", " LIVE ", "prod-test"):  # 오타·다른 이름이면 운영 검사(로그인 필수)가 조용히 꺼진다
        checks = doctor.check_settings(api_settings(tmp_path, env=env), core_settings())
        env_checks = [c for c in checks if c.name == "ENV"]
        assert [c.level for c in env_checks] == [doctor.WARN]
        assert f"ENV={env.strip()}" in env_checks[0].detail and "ENV=prod" in env_checks[0].detail and "ENV=dev" in env_checks[0].detail
        assert levels(checks, "로그인") == [doctor.WARN] and doctor.FAIL not in levels(checks)  # dev 처럼 동작 (시작 거절 없음)
    on = doctor.check_settings(api_settings(tmp_path, env="staging", auth_required=True, supabase_url="https://p.supabase.co",
                                            admin_emails="admin@example.com", allowed_email_domains="corp.example.com"), core_settings())  # fmt: skip
    assert levels(on, "ENV") == [doctor.WARN] and levels(on, "로그인") == [doctor.OK]  # 로그인이 켜져 있어도 알린다
    for env in ("dev", "", "   ", "DEV", " dev ", "prod", "production", " Production "):  # 빈 값은 dev 로 본다
        assert levels(doctor.check_settings(api_settings(tmp_path, env=env), core_settings()), "ENV") == []


def test_settings_login_on_needs_admin_and_reports_domains(tmp_path):
    bad = doctor.check_settings(api_settings(tmp_path, auth_required=True, supabase_url="https://p.supabase.co"), core_settings())
    assert doctor.FAIL in levels(bad, "로그인") and levels(bad, "AUTH_URL_SECRET") == [doctor.WARN]
    good = doctor.check_settings(api_settings(tmp_path, auth_required=True, supabase_url="https://p.supabase.co", admin_emails="admin@example.com",
                                              allowed_email_domains="corp.example.com", auth_url_secret="s3cret-url-key"), core_settings())  # fmt: skip
    login = [c for c in good if c.name == "로그인"]
    assert [c.level for c in login] == [doctor.OK] and "corp.example.com" in login[0].detail
    broken = doctor.check_settings(api_settings(tmp_path, auth_required=True, supabase_url="https://p.supabase.co", admin_emails="admin@example.com",
                                                allowed_email_domains="*.corp.example.com"), core_settings())  # fmt: skip
    assert levels(broken, "ALLOWED_EMAIL_DOMAINS") == [doctor.FAIL]


def test_settings_real_mode_names_missing_values_but_never_prints_them(tmp_path):
    a = api_settings(tmp_path, web_allow_real=True, web_real_auto=True, web_admin_token="tok-DOCTOR-SECRET-4")
    missing = doctor.check_settings(a, core_settings(anthropic_api_key=SECRETS["anthropic_api_key"]))
    real = [c for c in missing if c.name == "실제 AI 실행"]
    assert real[0].level == doctor.FAIL and "ELEVENLABS_API_KEY" in real[0].detail and "ANTHROPIC_API_KEY" not in real[0].detail
    full = doctor.check_settings(a, core_settings(**SECRETS, elevenlabs_default_voice_id="voice-x"))
    assert levels(full, "실제 AI 실행") == [doctor.OK]
    text = doctor.report(missing + full)
    for s in [*SECRETS.values(), "tok-DOCTOR-SECRET-4"]:
        assert s not in text


def test_settings_bad_base_url_fails(tmp_path):
    checks = doctor.check_settings(api_settings(tmp_path), core_settings(anthropic_base_url="gw.example"))
    assert levels(checks, "ANTHROPIC_BASE_URL") == [doctor.FAIL]
    moved = doctor.check_settings(api_settings(tmp_path), core_settings(anthropic_base_url="https://gw.example/anthropic"))
    assert levels(moved, "ANTHROPIC_BASE_URL") == [doctor.OK]


def test_network_uses_probe_only_and_reports_unreachable(tmp_path):
    seen = []

    def probe(url):
        seen.append(url)
        if "elevenlabs" in url:
            raise urllib.error.URLError("no route")
        return "HTTP 404"

    a = api_settings(tmp_path, auth_required=True, supabase_url="https://p.supabase.co")
    checks = doctor.check_network(a, core_settings(openrouter_api_key="k"), probe=probe)
    assert seen == ["https://api.anthropic.com", "https://api.elevenlabs.io", "https://openrouter.ai/api/v1", "https://p.supabase.co/auth/v1/.well-known/jwks.json"]
    assert levels(checks) == [doctor.OK, doctor.FAIL, doctor.OK, doctor.OK]


def test_main_exit_code_follows_failures(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "run_all", lambda api, core, network=False: [doctor.Check(doctor.WARN, "x", "y")])
    assert doctor.main([]) == 0
    monkeypatch.setattr(doctor, "run_all", lambda api, core, network=False: [doctor.Check(doctor.FAIL, "x", "y")])
    assert doctor.main([]) == 1
    assert "문제 1개" in capsys.readouterr().out
