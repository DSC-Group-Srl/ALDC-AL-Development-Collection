"""Tests for git-passwd-check.ps1 on throwaway Git folders. Never asks for consent, never touches the real Git."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT = Path(__file__).with_name("git-passwd-check.ps1")
SHELLS = [s for s in ("powershell", "pwsh") if shutil.which(s)]
OTHER_USER = "altro:*:1:1:U-X\\altro,S-1-5-21-1-2-3-4:/c/Users/altro:/usr/bin/bash"
LINE = re.compile(r"^[^:]+:\*:\d+:1049089:U-[^:]+\\[^:]+,S-1-5-21-[-\d]+:/[a-z]/[^:]*:/usr/bin/bash$")


def git_root(base, name, nsswitch="passwd: files db\n", passwd=None):
    root = base / name
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "nsswitch.conf").write_text(nsswitch, newline="")
    if passwd is not None:
        (root / "etc" / "passwd").write_text(passwd, newline="")
    return root


def run(shell, root, stamp, trusted=None, **env):
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-GitRoot", str(root), "-StampPath", str(stamp), "-ReportOnly",
         "-TrustedRoots", str(trusted or root)],
        capture_output=True, text=True, timeout=60, env={**os.environ, **env})
    assert result.returncode == 0, result.stderr
    assert not result.stderr.strip(), result.stderr
    return result.stdout.strip()


def content(root):
    file = root / "etc" / "passwd"
    return file.read_bytes().decode("utf-8") if file.exists() else None


def check_missing_file(shell, base):
    root = git_root(base, "it's new")
    message = json.loads(run(shell, root, base / "stamp"))["systemMessage"]
    assert "Git Bash corretto" in message and "pi\u00f9" in message
    assert LINE.match(content(root).rstrip("\n")) and content(root).endswith("\n")
    before = content(root)
    assert run(shell, root, base / "stamp") == "" and content(root) == before


def check_other_users_are_kept(shell, base):
    root = git_root(base, "append", passwd=OTHER_USER)
    run(shell, root, base / "stamp")
    lines = content(root).splitlines()
    assert lines[0] == OTHER_USER and len(lines) == 2 and LINE.match(lines[1])


def check_skipped(shell, base):
    root = git_root(base, "db", nsswitch="passwd: db\n")
    assert run(shell, root, base / "stamp") == "" and content(root) is None
    root = git_root(base, "skip")
    for env in ({"DSC_GIT_PASSWD_DISABLE": "1"}, {"USERDNSDOMAIN": ""}, {"USERDNSDOMAIN": "ALTRO.LOCAL"},
                {"USERNAME": "a:b"}, {"USERNAME": "a,b"}, {"USERDOMAIN": "a\nb"}):
        assert run(shell, root, base / "stamp", **env) == "" and content(root) is None, env


def check_values_are_never_code(shell, base):
    planted = base / "planted"
    for number, quote in enumerate("\'\u2018\u2019\u201a\u201b"):
        name = f"x{quote};ni planted;{quote}y"
        root = git_root(base, f"{number} {name}")
        run(shell, root, base / "stamp", USERNAME=name)
        assert content(root).startswith(name + ":*:"), quote
        assert not planted.exists() and not Path("planted").exists(), quote


def check_linked_folder_is_refused(shell, base):
    real = git_root(base, "real")
    link = base / "link"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    run(shell, link, base / "stamp")
    assert content(real) is None


def check_consent_only_for_machine_git(shell, base):
    root = git_root(base, "other", passwd=OTHER_USER + "\n")
    file = root / "etc" / "passwd"
    file.chmod(stat.S_IREAD)
    try:
        assert run(shell, root, base / "ask", trusted=base / "elsewhere") == ""
        assert not (base / "ask").exists()
    finally:
        file.chmod(stat.S_IWRITE)


def check_consent_is_asked_once(shell, base):
    root = git_root(base, "readonly", passwd=OTHER_USER + "\n")
    file = root / "etc" / "passwd"
    file.chmod(stat.S_IREAD)
    try:
        with ThreadPoolExecutor(2) as pool:
            outputs = list(pool.map(lambda _: run(shell, root, base / "ask"), range(2)))
        assert sorted(outputs) == ["", "elevate"], outputs
        two_days_ago = os.path.getmtime(base / "ask") - 48 * 3600
        os.utime(base / "ask", (two_days_ago, two_days_ago))
        assert run(shell, root, base / "ask") == "elevate"
        assert content(root) == OTHER_USER + "\n"
    finally:
        file.chmod(stat.S_IWRITE)


def check_script_is_ascii(_shell, _base):
    SCRIPT.read_bytes().decode("ascii")


def execute(case):
    shell, check = case
    with tempfile.TemporaryDirectory() as folder:
        try:
            check(shell, Path(folder))
            return f"ok   {shell}: {check.__name__}", True
        except Exception as error:
            return f"FAIL {shell}: {check.__name__}: {error!r}", False


def main():
    if os.name != "nt" or not os.environ.get("USERDNSDOMAIN"):
        print("skipped: needs Windows and a domain user")
        return 0
    checks = [check_missing_file, check_other_users_are_kept, check_skipped, check_values_are_never_code,
              check_linked_folder_is_refused, check_consent_only_for_machine_git, check_consent_is_asked_once, check_script_is_ascii]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(execute, [(s, c) for s in SHELLS for c in checks]))
    for text, _ in results:
        print(text)
    return 0 if all(passed for _, passed in results) else 1


if __name__ == "__main__":
    sys.exit(main())
