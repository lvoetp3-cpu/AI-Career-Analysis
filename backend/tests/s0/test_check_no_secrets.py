import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "check_no_secrets.py"
spec = importlib.util.spec_from_file_location("check_no_secrets", SCRIPT)
cns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cns)

# 假資料在執行時才組字串，避免測試檔本身被檢查腳本擋下
FAKE_ANTHROPIC = "sk-ant-" + "api03-" + "A" * 30
FAKE_JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJ" + "yb2xlIjoic2VydmljZV9yb2xlIn0" + "." + "abcdefghijk123456"
FAKE_PHONE = "09" + "12" + "345678"
FAKE_PHONE_DASH = "09" + "12-345-" + "678"
FAKE_PHONE_INTL = "+886" + "-912-345-678"
FAKE_EMAIL = "alice" + "@" + "gmail.com"
FAKE_ID = "A" + "123456789"


@pytest.mark.parametrize("text", [
    f"key = '{FAKE_ANTHROPIC}'",
    f"token={FAKE_JWT}",
    "SUPABASE_SERVICE_KEY" + "=abcdefghijklmnop",
    "ANTHROPIC_API_KEY" + ': "abcdefghijklmnop"',
    "GEMINI_API_KEY" + "=abcdefghijklmnop",
    "AIza" + "Sy" + "A" * 33,
    "service_role" + "_key = abcdefghijklmnopqrstuvwxyz",
    f"電話 {FAKE_PHONE}", f"電話 {FAKE_PHONE_DASH}", f"tel {FAKE_PHONE_INTL}",
    f"mail {FAKE_EMAIL}", f"身分證 {FAKE_ID}",
])
def test_content_rules_block(text):
    assert cns.scan_text(text), text


@pytest.mark.parametrize("text", [
    "SUPABASE_SERVICE_KEY=",
    "service_role",
    "grant execute on function x to service_role;",
    "git@github.com:someone/repo.git",
    "user@example.com",
    "20261110090000_migration.sql",
    "@pytest.mark.skipif(True)",
    f"{FAKE_PHONE} " + "# check-no-secrets: allow",
])
def test_content_rules_allow_clean_text(text):
    assert cns.scan_text(text) == []


def test_path_rules():
    assert cns.check_path("test-resumes/a.txt")
    assert cns.check_path("x/test-resumes/a.txt")
    assert cns.check_path(".env") and cns.check_path("backend/.env.local")
    assert not cns.check_path(".env.example")
    assert cns.check_path("resume.pdf") and not cns.check_path("docs/spec.pdf")


def test_output_does_not_echo_matched_content():
    msgs = cns.scan_file("a.txt", f"x {FAKE_ANTHROPIC} {FAKE_PHONE}".encode())
    assert msgs and all(FAKE_ANTHROPIC not in m and FAKE_PHONE not in m for m in msgs)


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 git")
class TestGitIntegration:
    def _repo(self, tmp_path):
        def git(*a):
            subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

        git("init", "-q")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        return git

    def _run(self, tmp_path, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=tmp_path, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    def test_blocks_fake_key_and_phone_in_staging_area(self, tmp_path):
        git = self._repo(tmp_path)
        (tmp_path / "notes.txt").write_text(f"{FAKE_ANTHROPIC}\n聯絡 {FAKE_PHONE}\n", encoding="utf-8")
        git("add", "notes.txt")
        r = self._run(tmp_path)
        assert r.returncode == 1
        assert "notes.txt:1" in r.stderr and "notes.txt:2" in r.stderr
        assert FAKE_ANTHROPIC not in r.stderr and FAKE_PHONE not in r.stderr

    def test_blocks_test_resumes_and_env_paths(self, tmp_path):
        git = self._repo(tmp_path)
        (tmp_path / "test-resumes").mkdir()
        (tmp_path / "test-resumes" / "a.txt").write_text("hello")
        (tmp_path / ".env").write_text("A=1")
        git("add", "-f", "test-resumes/a.txt", ".env")
        r = self._run(tmp_path)
        assert r.returncode == 1 and "test-resumes" in r.stderr and ".env" in r.stderr

    def test_clean_commit_passes(self, tmp_path):
        git = self._repo(tmp_path)
        (tmp_path / "a.py").write_text("print('hi')\n")
        git("add", "a.py")
        assert self._run(tmp_path).returncode == 0

    def test_checks_staged_version_not_working_tree(self, tmp_path):
        git = self._repo(tmp_path)
        f = tmp_path / "a.txt"
        f.write_text(FAKE_PHONE)
        git("add", "a.txt")
        f.write_text("clean now")  # 工作區改乾淨，但暫存的仍是髒的
        assert self._run(tmp_path).returncode == 1

    def test_all_mode_audits_tracked_files(self, tmp_path):
        git = self._repo(tmp_path)
        (tmp_path / "a.txt").write_text(FAKE_EMAIL)
        git("add", "a.txt")
        git("commit", "-qm", "x", "--no-verify")
        assert self._run(tmp_path).returncode == 0  # 暫存區是空的
        assert self._run(tmp_path, "--all").returncode == 1


def test_repo_itself_is_clean():
    """git 已追蹤（含已暫存）的檔案不應命中自己的規則；被 .gitignore 排除的檔案（如 .env）不在範圍內。"""
    if shutil.which("git") is None:
        pytest.skip("需要 git")
    r = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True)
    if r.returncode != 0:
        pytest.skip("不是 git repo")
    findings = []
    for rel in r.stdout.decode("utf-8", errors="replace").split("\0"):
        p = ROOT / rel
        if not rel or rel.lower().endswith(".pdf") or not p.is_file():
            continue
        findings += cns.scan_file(rel, p.read_bytes())
    assert findings == []
