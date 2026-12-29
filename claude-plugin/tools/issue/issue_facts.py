#!/usr/bin/env python3
"""Where a launch says which Business Central Issue it belongs to. Used by run_guard.sh; the same
file in bc-dev and blazor-dev.

    issue_facts.py < <PreToolUse payload>
    -> brief=<n|none|-> named=<n|none|-> branch=<n|none|-> held=<n|none|-> shared=<n|none|->

    brief   a `BC Issue: <n|none>` line or sentence in the brief. The colon is required and the
            words must open the line or sentence, so "do not touch BC Issue 4711" says nothing;
            a reference such as 2026-118 is not a number. Two different numbers say nothing.
    named   the `**BC Issue:**` header of the spec the brief names. Two that disagree say nothing.
    branch  the same header of the spec of the checked-out branch, when the brief names no spec
            and the specs of that branch agree (emit.spec_facts).
    held    what this session already answered, read where emit.py writes it: on Windows the HOME
            of Git Bash can be another folder than the user profile python uses.
    shared  blazor-dev only: what bc-dev recorded for the same session.

Reads only. Self-test: python tools/issue/issue_facts.py --self-test
"""

from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "metrics"), os.path.join(HERE, "..", "spec-guard")]

import emit  # noqa: E402
import ident  # noqa: E402
import spec_guard  # noqa: E402

RE_BRIEF = re.compile(
    r"(?:^|[.;,:!?(]\s*)[ \t>*_`#•-]*BC Issue(?:\*\*)?:(?:\*\*)?[ \t]*`?([1-9][0-9]{0,9}|none)\b(?![-/.][0-9])",
    re.I | re.M)
RE_ANSWER = re.compile(r"[1-9][0-9]{0,9}|none")


def agreed(values) -> str:
    """The one value they all give, "" when there is none or they differ."""
    found = set(values)
    return found.pop() if len(found) == 1 else ""


def brief_issue(prompt: str) -> str:
    found = {m.group(1).lower() for m in RE_BRIEF.finditer(prompt)}
    return agreed(found - {"none"}) if found - {"none"} else agreed(found)


def spec_issues(prompt: str, cwd: str) -> tuple[str, str]:
    """(named, branch)."""
    named = {p for _, p in spec_guard.named_specs(prompt, cwd) if p}
    if named:
        return agreed(emit._read_spec(p).get("issue", "") for p in named), ""
    branch = (emit._git(["branch", "--show-current"], cwd) or "").strip()
    facts = emit.spec_facts(cwd, branch=branch) if branch else None
    return "", (facts or {}).get("issue", "")


def answer_in(folder: str, session: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        return ""
    try:
        with open(os.path.join(folder, f"{session}.issue"), encoding="utf-8", errors="replace") as fh:
            v = fh.read(32).strip().lower()
    except OSError:
        return ""
    return v if RE_ANSWER.fullmatch(v) else ""


def facts(event: dict) -> dict[str, str]:
    params = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    prompt = f"{params.get('description') or ''}\n{params.get('prompt') or ''}"
    cwd = str(event.get("cwd") or "")
    cwd = cwd if os.path.isdir(cwd) else os.getcwd()
    session = str(event.get("session_id") or "") or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    named, branch = spec_issues(prompt, cwd)
    own = ident._live_dir()
    bc = os.environ.get("ALDC_LIVE_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude", "aldc-plugin-data", "live")
    same = os.path.normcase(os.path.abspath(own)) == os.path.normcase(os.path.abspath(bc))
    return {"brief": brief_issue(prompt), "named": named, "branch": branch,
            "held": answer_in(own, session), "shared": "" if same else answer_in(bc, session)}


def self_test() -> int:
    cases = [
        ("Fix it. BC Issue: 4821", "4821"), ("BC Issue: 4821 (IL-2026-118)", "4821"),
        ("Run it.\n**BC Issue:** `4821`", "4821"), ("- BC Issue: 4821.", "4821"),
        ("Fix the total (BC Issue: 4821)", "4821"), ("**BC Issue:** none", "none"),
        ("Do not touch BC Issue 4711, it is another task", ""), ("Leave BC Issue: 4711 alone", ""),
        ("BC Issue: 2026-118", ""), ("BC Issue: 3.5", ""), ("BC Issue: ask the customer", ""),
        ("BC Issue: 1\nBC Issue: 2", ""), ("BC Issue: 7\nBC Issue: 7", "7"),
    ]
    checks = [(repr(text), brief_issue(text) == want) for text, want in cases]
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
    return 0 if all(p for _, p in checks) else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--self-test"]:
        return self_test()
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", errors="replace"))
    except ValueError:
        return 1
    if not isinstance(event, dict):
        return 1
    print(" ".join(f"{k}={v or '-'}" for k, v in facts(event).items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
