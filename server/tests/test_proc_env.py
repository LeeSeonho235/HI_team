"""외부 프로그램(LibreOffice·pdftoppm·pdftotext·npx remotion·fc-list)에 넘기는 환경변수: 비밀 값은 빼고, 실행에 필요한 값은 그대로.
가짜 값만 쓴다 (실제 키·외부 호출 없음). 자식이 받은 환경은 이름만 확인하고 값은 출력하지 않는다."""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import api.doctor as doctor
import media.page_reader as PR
import media.slide_render as SR
import media.source_parse as SP
from core import proc

DUMMY = "test-dummy-not-a-key"
SECRETS = [
    "ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "OPENROUTER_API_KEY",
    "ANTHROPIC_BASE_URL", "OPENROUTER_BASE_URL",  # 서비스 설정 묶음은 통째로 뺀다
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY",
    "WEB_ADMIN_TOKEN", "AUTH_URL_SECRET", "AUTH_REQUIRED", "DATABASE_URL",
    "PGPASSWORD", "GPG_PASSPHRASE", "AWS_SECRET_ACCESS_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "SSH_AUTH_SOCK",
    "NODE_AUTH_TOKEN", "npm_config__auth", "npm_config__authtoken", "my_lower_api_key",
    "SMTP_PASS", "MYSQL_PWD", "SENTRY_DSN", "SLACK_WEBHOOK_URL",
]  # fmt: skip
KEEP = {  # 실행에 필요해 그대로 넘겨야 하는 값 (PATH·HOME 은 지금 값 그대로 본다)
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "TZ": "Asia/Seoul",
    "FONTCONFIG_PATH": "/etc/fonts",
    "XDG_CACHE_HOME": "/tmp/xdg-cache-test",
    "LD_LIBRARY_PATH": "/opt/test-lib",
    "NODE_OPTIONS": "--max-old-space-size=4096",
    "NODE_TLS_REJECT_UNAUTHORIZED": "1",  # 단어 가운데의 AUTH 는 비밀이 아니다
    "npm_config_cache": "/tmp/npm-cache-test",
    "HTTPS_PROXY": "http://proxy.example:3128",
    "NO_PROXY": "localhost",
    "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt",
}
# 자식이 받은 환경변수 이름 전부와, KEEP·PATH·HOME·표식의 값만 JSON 으로 출력한다 (비밀 값은 출력하지 않는다)
_CHILD = (
    "import json, os, sys; names = set(json.loads(sys.argv[1]));"
    "print(json.dumps({'names': sorted(os.environ), 'keep': {k: os.environ.get(k) for k in names}}))"
)
_WANT = [*KEEP, "PATH", "HOME", proc.TAG_ENV]


@pytest.fixture
def secret_env(monkeypatch, tmp_path):
    for k in SECRETS:
        monkeypatch.setenv(k, DUMMY)
    for k, v in KEEP.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", os.environ.get("HOME") or str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(tmp_path))


def assert_clean(env: dict | None) -> None:
    assert env is not None, "env 를 넘기지 않으면 서버 환경이 통째로 넘어간다"
    assert [k for k in SECRETS if k in env] == []
    assert {k: env.get(k) for k in KEEP} == KEEP
    assert env.get("PATH") == os.environ["PATH"] and env.get("HOME") == os.environ["HOME"]


# ---------------------------------------------------------------- 이름 규칙


@pytest.mark.parametrize(
    "name",
    ["ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "SUPABASE_URL", "supabase_anon_key",
     "WEB_ADMIN_TOKEN", "AUTH_URL_SECRET", "AUTH_URL_TTL_SEC", "DATABASE_URL", "database_url", "PGPASSWORD", "DB_PASSWD",
     "GPG_PASSPHRASE", "GOOGLE_APPLICATION_CREDENTIALS", "SSH_AUTH_SOCK", "npm_config__auth",
     "npm_config_//registry.npmjs.org/:_authToken", "GPG_KEY", "MAX_THINKING_TOKENS",
     "SMTP_PASS", "db_pass", "MYSQL_PWD", "db_pwd", "SENTRY_DSN", "sentry_dsn", "SLACK_WEBHOOK_URL", "discord_webhook"],
)  # fmt: skip
def test_secret_names(name):
    assert proc.is_secret_env(name)


@pytest.mark.parametrize(
    "name",
    ["PATH", "HOME", "USER", "LANG", "LC_ALL", "LANGUAGE", "TZ", "TMPDIR", "TMP", "TEMP", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
     "FONTCONFIG_FILE", "FONTCONFIG_PATH", "LD_LIBRARY_PATH", "NODE_OPTIONS", "NODE_EXTRA_CA_CERTS", "NODE_TLS_REJECT_UNAUTHORIZED",
     "npm_config_cache", "HTTPS_PROXY", "http_proxy", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "SAL_USE_VCLPLUGIN",
     "RENDER_BROWSER_EXECUTABLE", "RENDER_CHROME_MODE", "RENDER_TIMEOUT_SEC", proc.TAG_ENV,
     "PWD", "OLDPWD", "SSH_ASKPASS", "GIT_ASKPASS"],  # _PASS·_PWD 는 앞에 _ 가 있을 때만 비밀
)  # fmt: skip
def test_runtime_names_are_kept(name):
    assert not proc.is_secret_env(name)


def test_child_env_keeps_pwd_and_oldpwd(secret_env, monkeypatch, tmp_path):
    monkeypatch.setenv("PWD", str(tmp_path))
    monkeypatch.setenv("OLDPWD", str(tmp_path.parent))
    env = proc.child_env()
    assert env["PWD"] == str(tmp_path) and env["OLDPWD"] == str(tmp_path.parent)
    assert "MYSQL_PWD" not in env and "SMTP_PASS" not in env


def test_child_env_drops_secrets_keeps_runtime_vars_and_leaves_os_environ_alone(secret_env):
    env = proc.child_env({"EXTRA_FOR_CHILD": "1"})
    assert_clean(env)
    assert env["TMPDIR"] == os.environ["TMPDIR"] and env["EXTRA_FOR_CHILD"] == "1"
    assert all(os.environ.get(k) == DUMMY for k in SECRETS)  # 서버 자신의 환경은 그대로
    assert "EXTRA_FOR_CHILD" not in os.environ


# ---------------------------------------------------------------- run_limited (Remotion 렌더·ffmpeg 가 지나는 길)


def _child_report(tmp_path) -> dict:
    """sh 아래의 python(손자: npx 아래 Chrome·ffmpeg 자리)이 받은 환경."""
    cmd = ["sh", "-c", '"$0" -c "$1" "$2"; true', sys.executable, _CHILD, json.dumps(_WANT)]
    r = proc.run_limited(cmd, cwd=tmp_path, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _assert_child_clean(report: dict) -> None:
    names = set(report["names"])
    assert [k for k in SECRETS if k in names] == []
    keep = report["keep"]
    assert {k: keep[k] for k in KEEP} == KEEP
    assert keep["PATH"] == os.environ["PATH"] and keep["HOME"] == os.environ["HOME"]
    assert keep[proc.TAG_ENV]  # 자손 정리용 표식은 거른 뒤에 붙어 있다


def test_run_limited_grandchild_gets_no_secrets(secret_env, tmp_path):
    _assert_child_clean(_child_report(tmp_path))


def test_run_limited_cancellable_path_gets_no_secrets(secret_env, tmp_path):
    token = "e" * 32
    proc.open_group(token)
    proc.bind(token)  # 작업 스레드(api/jobs.py)처럼: _run_cancellable 로 간다
    try:
        _assert_child_clean(_child_report(tmp_path))
    finally:
        proc.bind(None)
        proc.close_group(token)


# ---------------------------------------------------------------- 사용자 파일을 여는 호출 (LibreOffice·pdftoppm·pdftotext)


class Spy:
    """subprocess.run 대신 받는다: 프로그램 이름 -> 넘긴 env. 결과는 각 프로그램의 성공처럼 꾸민다."""

    def __init__(self):
        self.envs: dict[str, dict | None] = {}

    def __call__(self, cmd, **kw):
        name = os.path.basename(cmd[0])
        self.envs[name] = kw.get("env")
        if name == "soffice":  # --outdir 에 deck.pdf
            (Path(cmd[cmd.index("--outdir") + 1]) / "deck.pdf").write_bytes(b"%PDF-1.4")
        elif name == "pdftoppm":  # slide_render: <prefix>.png, page_reader: <prefix>-1.jpg
            Path(cmd[-1] + (".png" if "-singlefile" in cmd else "-1.jpg")).write_bytes(b"img")
        out = {"pdfinfo": "Pages: 1\n", "pdftotext": "본문"}.get(name, "")
        if kw.get("text"):
            return subprocess.CompletedProcess(cmd, 0, out, "")
        return subprocess.CompletedProcess(cmd, 0, out.encode(), b"")


def test_slide_render_soffice_pdfinfo_pdftoppm_get_no_secrets(secret_env, tmp_path, monkeypatch):
    spy = Spy()
    monkeypatch.setattr(SR.subprocess, "run", spy)
    monkeypatch.setattr(SR.shutil, "which", lambda name: f"/usr/bin/{name}")
    pptx = tmp_path / "deck.pptx"
    pptx.write_bytes(b"pptx")
    res = SR.render_slide_pngs(pptx, tmp_path / "out", [1], 1)
    assert res.images == {1: "media/slide_01.png"} and res.reason is None
    assert set(spy.envs) == {"soffice", "pdfinfo", "pdftoppm"}
    for env in spy.envs.values():
        assert_clean(env)


def test_page_reader_pdfinfo_pdftoppm_get_no_secrets(secret_env, tmp_path, monkeypatch):
    spy = Spy()
    monkeypatch.setattr(PR.subprocess, "run", spy)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    assert PR._page_count(pdf) == 1
    out = tmp_path / "pages"
    out.mkdir()
    assert PR._render(pdf, 1, 1, out) == [str(out / "p-1.jpg")]
    assert set(spy.envs) == {"pdfinfo", "pdftoppm"}
    for env in spy.envs.values():
        assert_clean(env)


def test_source_parse_pdfinfo_pdftotext_get_no_secrets(secret_env, tmp_path, monkeypatch):
    spy = Spy()
    monkeypatch.setattr(SP.subprocess, "run", spy)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    assert SP.pdf_pages(pdf, 5) == (["본문"], 1)
    assert set(spy.envs) == {"pdfinfo", "pdftotext"}
    for env in spy.envs.values():
        assert_clean(env)


# ---------------------------------------------------------------- 설치 점검 (fc-list, npx remotion ffmpeg)


def test_doctor_fc_list_and_renderer_ffmpeg_get_no_secrets(secret_env, tmp_path):
    seen = []

    def run(cmd, **kw):
        seen.append((cmd[0], kw.get("env")))
        return subprocess.CompletedProcess(cmd, 0, "ffmpeg version test" if cmd[0] == "npx" else "Noto Sans CJK KR\n", "")

    assert [c.level for c in doctor.check_fonts(run)] == [doctor.OK]
    r = tmp_path / "renderer"
    (r / "node_modules" / "remotion").mkdir(parents=True)
    (r / "node_modules" / "@remotion" / "cli").mkdir(parents=True)
    doctor.check_renderer(r, run=run)
    assert [name for name, _ in seen] == ["fc-list", "npx"]
    for _, env in seen:
        assert_clean(env)


# ---------------------------------------------------------------- 새로 추가한 subprocess 호출이 env= 를 빠뜨리지 않게 (코드를 훑는다)

SERVER_DIR = Path(__file__).resolve().parents[1]
# quality/·scripts/ 는 서버가 부르지 않는 개발용 도구다. 일부러 child_env 를 쓰지 않는 곳과 이유는 core/proc.py 주석
SKIP_TOP_DIRS = {"tests", "quality", "scripts", ".venv"}
SPAWN_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}


def calls_without_env(source: str) -> list[int]:
    """subprocess 로 프로그램을 띄우면서 env= 를 넘기지 않는 줄 번호. `import subprocess as sp`, `from subprocess import run` 도 본다.
    **kwargs 로만 넘기면 env 가 들어 있는지 알 수 없어 빠진 것으로 본다."""
    tree = ast.parse(source)
    modules, funcs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name == "subprocess"}
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            funcs |= {a.asname or a.name for a in node.names if a.name in SPAWN_FUNCS}
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        spawns = (isinstance(f, ast.Attribute) and f.attr in SPAWN_FUNCS and isinstance(f.value, ast.Name) and f.value.id in modules) or (
            isinstance(f, ast.Name) and f.id in funcs
        )
        if spawns and not any(k.arg == "env" for k in node.keywords):
            bad.append(node.lineno)
    return sorted(bad)


def test_calls_without_env_finds_missing_env():
    src = "\n".join([
        "import subprocess",
        "import subprocess as sp",
        "from subprocess import run, Popen as P",
        "subprocess.run(['a'], env=child_env())",  # 4: 됨
        "subprocess.run(['a'], capture_output=True)",  # 5
        "sp.Popen(['a'], cwd='.')",  # 6
        "run(['a'], **kw)",  # 7: env 가 있는지 알 수 없다
        "P(['a'], env={})",  # 8: 됨
        "subprocess.check_output(['a'])",  # 9
        "subprocess.CompletedProcess(['a'], 0)",  # 10: 실행이 아니다
        "x = subprocess.run",  # 11: 부르지 않는다
    ])  # fmt: skip
    assert calls_without_env(src) == [5, 6, 7, 9]


def test_server_code_passes_env_to_every_subprocess_call():
    files = sorted(p for p in SERVER_DIR.rglob("*.py") if p.relative_to(SERVER_DIR).parts[0] not in SKIP_TOP_DIRS)
    scanned = {p.relative_to(SERVER_DIR).as_posix() for p in files}
    # 훑는 범위가 맞는지: 외부 프로그램을 부르는 파일이 들어 있고, 개발용 도구는 빠져 있다
    assert {"core/proc.py", "media/slide_render.py", "media/page_reader.py", "media/source_parse.py", "api/doctor.py"} <= scanned
    assert not any(s.startswith(("quality/", "scripts/", "tests/")) for s in scanned)
    bad = [f"{p.relative_to(SERVER_DIR).as_posix()}:{n}" for p in files for n in calls_without_env(p.read_text(encoding="utf-8"))]
    assert bad == [], "env=child_env() 를 넘기세요 (core/proc.py). 일부러 빼야 하면 이유를 core/proc.py 주석에 적습니다"
