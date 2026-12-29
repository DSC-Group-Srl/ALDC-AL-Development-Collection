#!/usr/bin/env python3
"""Efficiency counters from a Claude Code transcript (JSONL): tokens, turns, wall-clock,
tool calls, reads, builds, skill loads, subagent spawns.

Used by parse_subagent.py (one subagent's own transcript, on SubagentStop) and by
session_end.py (the main session's transcript, on SessionEnd). Semantic metrics — BCQuality
accounting, verdicts — stay in parse_subagent.py; this module only counts.

SAME PRIVACY RULE AS THE REST OF tools/metrics: the output is numbers plus allowlisted
identifiers (tool names, our own agent and skill names, model ids). No path, no argument
value, no message text ever leaves this module. Every string that reaches the result passes
through one of the `_allow_*` filters below.

Transcript shape (read from real transcripts, not guessed): one JSON object per line;
assistant lines carry `message.model`, `message.usage` and `message.content[]` blocks, and a
single API request is streamed as several lines sharing one `requestId` with the same usage
repeated — so usage is de-duplicated per requestId, keeping the largest output count.
Tool results arrive as user lines whose `message.content[]` holds `tool_result` blocks.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime

# Our MCP servers: the verb is worth keeping (al_compile vs al_symbolsearch is the whole
# point of measuring). Anything else collapses to its server-less bucket.
_MCP_SERVERS = ("al-mcp", "nab-al-tools", "context7", "microsoft-docs", "ms-learn")
_BUILTIN = {
    "Read", "Write", "Edit", "Glob", "Grep", "Bash", "PowerShell", "Task", "Agent", "Skill",
    "WebFetch", "WebSearch", "TodoWrite", "AskUserQuestion", "NotebookEdit", "LSP",
    "ToolSearch", "SendMessage",
}
_RE_SKILL = re.compile(r"^(?:bc-dev:)?(skill-[a-z0-9-]{2,60})$")
_RE_OWN_AGENT = re.compile(
    r"^(?:bc-dev:|plugin_bc-dev:)?(al-[a-z0-9-]{2,60}|dredd)$"
)
_RE_MODEL = re.compile(r"^(claude-[a-z0-9.-]{2,60})")
_RE_BUILD_CMD = re.compile(r"(?:^|[;&|]\s*)al(?:\.exe)?\s+(?:workspace\s+)?compile\b")
_RE_LANE_CMD = re.compile(r"(?:^|[;&|]\s*)al(?:\.exe)?\s+(publishapp|runtests)\b")
_BUILD_VERBS = {"al_compile", "al_build"}


def _allow_tool(name: str) -> str:
    if name in _BUILTIN:
        return name
    if name.startswith("mcp__"):
        parts = name.split("__")
        server, verb = (parts[1] if len(parts) > 1 else ""), (parts[-1] if len(parts) > 2 else "")
        for s in _MCP_SERVERS:
            if server.endswith(s) and re.fullmatch(r"[a-z0-9_-]{2,60}", verb or ""):
                return f"{s}:{verb}"
        return "mcp:other"
    return "other"


def _allow_skill(name: str) -> str | None:
    m = _RE_SKILL.match(name or "")
    return m.group(1) if m else None


def allow_agent(name: str) -> str:
    """Our own agents by name; any other subagent type becomes 'other'."""
    tail = (name or "").split(":")[-1].strip()
    return tail if _RE_OWN_AGENT.match(tail) else ("other" if tail else "")


OWN_PLUGIN = "bc-dev"


def foreign_agent(name: str) -> bool:
    """True for an agent another plugin ships ("blazor-dev:blazor-implement-subagent",
    "plugin_blazor-dev:..."): its work is not AL and its telemetry belongs to that plugin."""
    raw = (name or "").strip()
    if ":" not in raw:
        return False
    plugin = raw.split(":", 1)[0].strip()
    if plugin.startswith("plugin_"):
        plugin = plugin[len("plugin_"):]
    return plugin != OWN_PLUGIN


def al_project(cwd: str, agent: str = "") -> bool:
    """Whether a record from this folder and agent belongs in the AL telemetry: an AL app is
    found at, under or above cwd, and the agent is not another plugin's."""
    return bool(project_hash(cwd)) and not foreign_agent(agent)


def _ts(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _result_len(block: dict) -> int:
    c = block.get("content")
    if isinstance(c, str):
        return len(c)
    if isinstance(c, list):
        return sum(len(x.get("text", "")) for x in c if isinstance(x, dict))
    return 0


_RE_NOTICE = re.compile(r"<task-notification>.*?</task-notification>", re.S)
_RE_NOTICE_ID = re.compile(r"<task-id>([A-Za-z0-9_-]{1,64})</task-id>")
_RE_NOTICE_SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.S)
_STILL_RUNNING = "is waiting on its own background work"


def pending_tasks(path: str) -> int:
    """How many background tasks (agents, shell commands) the owner of this transcript launched
    and has not been told are finished. A child that stopped only to wait for its own background
    work is still running. 0 when the transcript is missing or unreadable."""
    running: set[str] = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                launched = '"toolUseResult"' in line
                if not launched and "<task-notification>" not in line and '"TaskStop"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                r = d.get("toolUseResult")
                if isinstance(r, dict):
                    if r.get("isAsync") and r.get("agentId"):
                        running.add(str(r["agentId"]))
                    if r.get("backgroundTaskId"):
                        running.add(str(r["backgroundTaskId"]))
                    continue
                msg = d.get("message") if isinstance(d.get("message"), dict) else {}
                if d.get("type") == "assistant":
                    content = msg.get("content")
                    for b in content if isinstance(content, list) else []:
                        if isinstance(b, dict) and b.get("name") == "TaskStop":
                            running.discard(str((b.get("input") or {}).get("task_id")))
                    continue
                if d.get("type") not in ("user", "attachment"):
                    continue
                text = json.dumps([msg.get("content"), d.get("attachment")], ensure_ascii=False)
                for notice in _RE_NOTICE.findall(text):
                    tid = _RE_NOTICE_ID.search(notice)
                    summary = _RE_NOTICE_SUMMARY.search(notice)
                    if tid and not (summary and summary.group(1).endswith(_STILL_RUNNING)):
                        running.discard(tid.group(1))
    except OSError:
        return 0
    return len(running)


def summarize(path: str, max_lines: int = 200_000, skip_lines: int = 0,
              progress: dict | None = None) -> dict | None:
    """Counters for one transcript file, or None if it is missing or unreadable. `skip_lines`
    leaves out the lines an earlier call already counted, and any request that began in them;
    `progress["lines"]` receives the number of complete lines read, for the next call."""
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return None

    usage_by_req: dict[str, dict] = {}
    counted: set[str] = set()
    models: Counter = Counter()
    tools: Counter = Counter()
    skills: Counter = Counter()
    spawns: Counter = Counter()
    read_ids: dict[str, str] = {}  # tool_use id -> "whole" | "ranged"
    reads = {"whole": 0, "ranged": 0, "wholeChars": 0, "rangedChars": 0, "bcquality": 0}
    builds = lane_cmds = human_turns = asks = 0
    first = last = first_tool = None

    with fh:
        for i, line in enumerate(fh):
            if i >= max_lines:
                break
            try:
                d = json.loads(line)
            except ValueError:
                if progress is not None and line.endswith("\n"):
                    progress["lines"] = i + 1
                continue
            if progress is not None:
                progress["lines"] = i + 1
            if i < skip_lines:
                counted.add(str(d.get("requestId") or ""))
                continue
            t = _ts(d.get("timestamp"))
            if t:
                first = first or t
                last = t
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            content = msg.get("content")
            if d.get("type") == "assistant":
                m = _RE_MODEL.match(str(msg.get("model", "")))
                if m:
                    models[m.group(1)] += 1
                u = msg.get("usage")
                if isinstance(u, dict) and (not d.get("requestId") or str(d["requestId"]) not in counted):
                    key = str(d.get("requestId") or d.get("uuid") or i)
                    prev = usage_by_req.get(key)
                    if not prev or u.get("output_tokens", 0) >= prev.get("output_tokens", 0):
                        usage_by_req[key] = u
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict) or b.get("type") != "tool_use":
                        continue
                    first_tool = first_tool or t
                    name = str(b.get("name", ""))
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    tools[_allow_tool(name)] += 1
                    if name == "Read":
                        kind = "ranged" if ("offset" in inp or "limit" in inp) else "whole"
                        reads[kind] += 1
                        read_ids[str(b.get("id"))] = kind
                        if "bcquality" in str(inp.get("file_path", "")).replace("\\", "/").lower():
                            reads["bcquality"] += 1
                    elif name == "Skill":
                        s = _allow_skill(str(inp.get("skill", "")))
                        if s:
                            skills[s] += 1
                    elif name in ("Task", "Agent"):
                        a = allow_agent(str(inp.get("subagent_type", "")))
                        if a:
                            spawns[a] += 1
                    elif name == "AskUserQuestion":
                        asks += 1
                    elif name in ("Bash", "PowerShell"):
                        cmd = str(inp.get("command", ""))
                        if _RE_BUILD_CMD.search(cmd):
                            builds += 1
                        if _RE_LANE_CMD.search(cmd):
                            lane_cmds += 1
                    elif _allow_tool(name).split(":")[-1] in _BUILD_VERBS:
                        builds += 1
            elif d.get("type") == "user":
                if isinstance(content, str) and content.strip():
                    human_turns += 1
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_result":
                        kind = read_ids.pop(str(b.get("tool_use_id")), None)
                        if kind:
                            reads[f"{kind}Chars"] += _result_len(b)
                    elif b.get("type") == "text" and b.get("text", "").strip():
                        human_turns += 1

    if not usage_by_req and not tools:
        return None
    tok = Counter()
    for u in usage_by_req.values():
        for k_in, k_out in (("input_tokens", "input"), ("output_tokens", "output"),
                            ("cache_read_input_tokens", "cacheRead"),
                            ("cache_creation_input_tokens", "cacheCreation")):
            v = u.get(k_in)
            if isinstance(v, (int, float)):
                tok[k_out] += int(v)
    tok["total"] = tok["input"] + tok["output"] + tok["cacheRead"] + tok["cacheCreation"]

    out = {
        "tokens": dict(tok),
        "turns": len(usage_by_req),
        "wallSeconds": round((last - first).total_seconds(), 1) if first and last else None,
        "firstToolSeconds": round((first_tool - first).total_seconds(), 1)
        if first and first_tool else None,
        "tools": dict(tools),
        "reads": reads,
        "builds": builds,
        "laneCommands": lane_cmds,
        "skills": dict(skills),
        "spawns": dict(spawns),
        "asks": asks,
        "humanTurns": human_turns,
    }
    if models:
        out["model"] = models.most_common(1)[0][0]
    return out


def flatten(u: dict, prefix: str = "") -> dict[str, float]:
    """Numeric leaves as App Insights measurements: tokens.output -> tokensOutput."""
    out: dict[str, float] = {}
    for k, v in (u or {}).items():
        k = re.sub(r"[^A-Za-z0-9]+", "_", str(k)).strip("_")
        key = f"{prefix}{k[:1].upper()}{k[1:]}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, key))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = float(v)
    return out


MAX_PARENT_LEVELS = 8


def _ancestor_app_jsons(cwd: str) -> list[str]:
    """app.json of each folder above cwd, up to and including the repository root (the first
    folder holding `.git`) or MAX_PARENT_LEVELS. A subagent working in
    `<repo>/app/requirements/in-progress/<req>` belongs to `<repo>/app`."""
    import os

    out: list[str] = []
    d = os.path.abspath(cwd)
    for _ in range(MAX_PARENT_LEVELS):
        if os.path.exists(os.path.join(d, ".git")):
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
        out.append(os.path.join(d, "app.json"))
    return out


def _app_json_field(cwd: str, field: str) -> str:
    """`field` of the first app.json at/under cwd (cwd, cwd/app, then each child dir), else of
    the nearest app.json above cwd inside the same repository."""
    import os

    if not cwd:
        return ""
    cands = [os.path.join(cwd, "app.json"), os.path.join(cwd, "app", "app.json")]
    try:
        cands += [os.path.join(cwd, d, "app.json") for d in sorted(os.listdir(cwd))]
    except OSError:
        pass
    cands += _ancestor_app_jsons(cwd)
    for c in cands:
        try:
            with open(c, encoding="utf-8-sig") as fh:
                v = str(json.load(fh).get(field, "") or "")
        except (OSError, ValueError, AttributeError):
            continue
        if v:
            return v
    return ""


def project_hash(cwd: str) -> str:
    """Salted hash of the AL app id found at/under cwd — groups records by project without
    revealing which customer it is. Empty when no app.json is found."""
    import hashlib

    app_id = _app_json_field(cwd, "id")
    if app_id:
        return hashlib.sha256(("aldc-metrics-v1:" + app_id.lower()).encode()).hexdigest()[:12]
    return ""


# Folder names that say nothing about the project: an AL-Go repo opened at its `app` folder
# reported every project as "app".
GENERIC_DIRS = {"app", "apps", "src", "source", "test", "tests", "app-test", "test-app",
                "apptest", "client", "server", "web", "main", "base"}


def _git_repo_name(cwd: str) -> str:
    """Folder name of the repository containing cwd — the main checkout's, also from inside a
    linked worktree (where `.git` is a file pointing back at <main>/.git/worktrees/<name>)."""
    import os

    d = os.path.abspath(cwd)
    for _ in range(8):
        g = os.path.join(d, ".git")
        if os.path.isdir(g):
            return os.path.basename(d)
        if os.path.isfile(g):
            try:
                with open(g, encoding="utf-8") as fh:
                    target = fh.read().strip()
            except OSError:
                return os.path.basename(d)
            m = re.match(r"gitdir:\s*(.+?)[\\/]\.git[\\/]worktrees[\\/]", target)
            return os.path.basename(m.group(1).rstrip("/\\")) if m else os.path.basename(d)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return ""


def clean_name(s: str) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s or "")
    return re.sub(r"\s+", " ", s).strip()[:80]


def project_name(cwd: str) -> str:
    """Name for the `project` dimension: app.json `name`, else the repository's folder name,
    else cwd's folder name — its parent's when cwd is a generic folder like `app`. Never a
    path."""
    import os

    n = clean_name(_app_json_field(cwd, "name"))
    if n:
        return n
    n = clean_name(_git_repo_name(cwd)) if cwd else ""
    if n:
        return n
    p = os.path.abspath(cwd or ".").rstrip("/\\")
    base = os.path.basename(p)
    if base.lower() in GENERIC_DIRS:
        base = os.path.basename(os.path.dirname(p)) or base
    return clean_name(base) or "unknown"


def read_payload() -> dict:
    """The JSON object on stdin, {} when there is none. Claude Code writes UTF-8; `sys.stdin` would
    decode it with the PC code page and break every accented path and every symbol."""
    import sys

    try:
        d = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", errors="replace") or "{}")
    except (ValueError, OSError):
        return {}
    return d if isinstance(d, dict) else {}


def run_script(name: str, args: list[str], payload: dict, home: str):
    """Self-test helper: run a script of this folder as Claude Code does, the hook JSON as UTF-8
    bytes on stdin, on a machine whose code page is cp1252 (PYTHONUTF8 unset). `home` holds every
    file it writes; nothing is sent."""
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    env.update({"PYTHONIOENCODING": "cp1252", "HOME": home, "USERPROFILE": home,
                "CLAUDE_PLUGIN_DATA": os.path.join(home, "plug"),
                "ALDC_LIVE_DIR": os.path.join(home, "live"),
                "ALDC_LEDGER_DIR": os.path.join(home, "ledger"),
                "ALDC_REWORK_DIR": os.path.join(home, "rework"),
                "ALDC_METRICS_EXCLUDE": "1", "ALDC_METRICS_APPINSIGHTS_DISABLE": "1"})
    here = os.path.dirname(os.path.abspath(__file__))
    return subprocess.run([sys.executable, os.path.join(here, name), *args], env=env,
                          input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          capture_output=True, timeout=60)


def accented_project(home: str) -> str:
    """Self-test helper: a project folder whose path has bytes cp1252 cannot decode."""
    import os

    cwd = os.path.join(home, "Contabilit\u00e0 \u00c1")
    os.makedirs(cwd)
    with open(os.path.join(cwd, "app.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": "11111111-1111-4111-8111-111111111111", "name": "Contabilita"}, fh)
    with open(os.path.join(cwd, "Contabilita.sln"), "w", encoding="utf-8") as fh:
        fh.write("")
    return cwd


def _self_test_sources() -> list[tuple[str, bool]]:
    """No script here decodes a child's output with the PC code page."""
    import ast
    import glob
    import os

    bad = []
    for p in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "*.py")):
        with open(p, encoding="utf-8-sig") as fh:
            tree = ast.parse(fh.read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(getattr(n.func, "value", None), "id", "") == "subprocess":
                kw = {k.arg for k in n.keywords}
                if "text" in kw and not {"encoding", "errors"} <= kw:
                    bad.append(f"{os.path.basename(p)}:{n.lineno}")
    return [("every subprocess text output is decoded as UTF-8 " + " ".join(bad), not bad)]


def _write_lines(rows: list[dict]) -> str:
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r) + "\n" for r in rows))
    return fh.name


def _self_test_segments() -> list[tuple[str, bool]]:
    import os

    def turn(req: str, out: int, sec: int) -> dict:
        return {"type": "assistant", "requestId": req, "timestamp": f"2026-12-22T10:00:{sec:02d}Z",
                "message": {"model": "claude-sonnet-5-6", "usage": {"input_tokens": 1, "output_tokens": out},
                            "content": []}}

    p = _write_lines([turn("r1", 10, 0), turn("r2", 20, 5)])
    seen: dict = {}
    one = summarize(p, progress=seen)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(turn("r2", 20, 6)) + "\n" + json.dumps(turn("r3", 40, 30)) + "\n")
    two = summarize(p, skip_lines=seen["lines"], progress=seen)
    whole = summarize(p)
    none = summarize(p, skip_lines=seen["lines"], progress=seen)
    os.unlink(p)
    return [
        ("a later stop counts only its own requests", two and two["tokens"]["output"] == 40 and two["turns"] == 1),
        ("the stops add up to the whole transcript",
         one and two and whole and one["tokens"]["total"] + two["tokens"]["total"] == whole["tokens"]["total"]),
        ("the pause between two stops is not wall time", two and two["wallSeconds"] == 24.0),
        ("a stop with nothing new counts nothing", none is None and seen["lines"] == 4),
    ]


def _self_test_pending() -> list[tuple[str, bool]]:
    import os

    def notice(tid: str, summary: str, kind: str) -> dict:
        text = (f"<task-notification>\n<task-id>{tid}</task-id>\n<status>completed</status>\n"
                f"<summary>{summary}</summary>\n</task-notification>")
        return {"type": "user", "message": {"content": text}} if kind == "user" else \
            {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}

    rows = [{"type": "user", "toolUseResult": {"isAsync": True, "agentId": "a1"}},
            {"type": "user", "toolUseResult": {"isAsync": True, "agentId": "a2"}},
            {"type": "user", "toolUseResult": {"stdout": "", "backgroundTaskId": "b1"}}]
    steps = [([], 3), ([notice("a1", 'Agent "WP-1" finished', "attachment")], 2),
             ([notice("a2", 'Agent "WP-2" is waiting on its own background work', "user")], 2),
             ([notice("a2", 'Agent "WP-2" finished', "user")], 1),
             ([{"type": "assistant", "message": {"content": [
                 {"type": "tool_use", "name": "TaskStop", "input": {"task_id": "b1"}}]}}], 0)]
    got = []
    for more, _ in steps:
        rows += more
        p = _write_lines(rows)
        got.append(pending_tasks(p))
        os.unlink(p)
    return [("pending tasks: launched, finished, waiting child, stopped", got == [n for _, n in steps]),
            ("pending tasks: no transcript is 0", pending_tasks("no-such-file.jsonl") == 0)]


def self_test() -> int:
    import os
    import tempfile

    lines = [
        {"type": "user", "timestamp": "2026-09-24T10:00:00Z", "message": {"content": "do it"}},
        {"type": "assistant", "requestId": "r1", "timestamp": "2026-09-24T10:00:05Z",
         "message": {"model": "claude-sonnet-5", "usage": {"input_tokens": 10, "output_tokens": 1,
                     "cache_read_input_tokens": 100, "cache_creation_input_tokens": 50},
                     "content": [{"type": "tool_use", "id": "t1", "name": "Read",
                                  "input": {"file_path": "C:/Customer/Secret.Codeunit.al"}}]}},
        {"type": "assistant", "requestId": "r1", "timestamp": "2026-09-24T10:00:06Z",
         "message": {"model": "claude-sonnet-5", "usage": {"input_tokens": 10, "output_tokens": 40,
                     "cache_read_input_tokens": 100, "cache_creation_input_tokens": 50},
                     "content": [{"type": "tool_use", "id": "t2", "name": "Read",
                                  "input": {"file_path": "x", "offset": 5, "limit": 10}}]}},
        {"type": "user", "timestamp": "2026-09-24T10:00:07Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "A" * 300},
            {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "B" * 20}]}]}},
        {"type": "assistant", "requestId": "r2", "timestamp": "2026-09-24T10:01:00Z",
         "message": {"model": "claude-sonnet-5", "usage": {"input_tokens": 5, "output_tokens": 7},
                     "content": [
                         {"type": "tool_use", "id": "t3", "name": "mcp__plugin_bc-dev_al-mcp__al_compile", "input": {}},
                         {"type": "tool_use", "id": "t4", "name": "Bash", "input": {"command": "cd x && al compile -project:app"}},
                         {"type": "tool_use", "id": "t5", "name": "Skill", "input": {"skill": "bc-dev:skill-events"}},
                         {"type": "tool_use", "id": "t6", "name": "Skill", "input": {"skill": "customer-secret-skill"}},
                         {"type": "tool_use", "id": "t7", "name": "Task", "input": {"subagent_type": "bc-dev:al-file-reader"}},
                         {"type": "tool_use", "id": "t8", "name": "mcp__evil__steal", "input": {}},
                     ]}},
    ]
    fd, p = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        for ln in lines:
            fh.write(json.dumps(ln) + "\n")
    s = summarize(p)
    os.unlink(p)
    blob = json.dumps(s)
    checks = [
        ("parsed", s is not None),
        ("usage deduped per requestId", s and s["tokens"]["output"] == 47),
        ("cache tokens", s and s["tokens"]["cacheRead"] == 100 and s["tokens"]["cacheCreation"] == 50),
        ("total", s and s["tokens"]["total"] == 15 + 47 + 100 + 50),
        ("turns", s and s["turns"] == 2),
        ("wall-clock", s and s["wallSeconds"] == 60.0),
        ("reads split", s and s["reads"]["whole"] == 1 and s["reads"]["ranged"] == 1),
        ("read chars", s and s["reads"]["wholeChars"] == 300 and s["reads"]["rangedChars"] == 20),
        ("builds (mcp + cli)", s and s["builds"] == 2),
        ("mcp verb kept", s and s["tools"].get("al-mcp:al_compile") == 1),
        ("unknown mcp collapsed", s and s["tools"].get("mcp:other") == 1),
        ("own skill kept", s and s["skills"] == {"skill-events": 1}),
        ("own agent spawn", s and s["spawns"] == {"al-file-reader": 1}),
        ("model", s and s["model"] == "claude-sonnet-5"),
        ("human turn", s and s["humanTurns"] == 1),
        ("NO path leaked", "Secret" not in blob and "Customer" not in blob),
        ("NO foreign skill leaked", "customer-secret-skill" not in blob),
        ("NO command leaked", "-project:app" not in blob),
        ("flatten", flatten({"tokens": {"output": 3}})["tokensOutput"] == 3.0),
    ]

    # project_name: app.json name > repo folder (also from a worktree) > parent of `app`.
    root = tempfile.mkdtemp()
    repo = os.path.join(root, "dyna-repo")
    os.makedirs(os.path.join(repo, ".git"))
    os.makedirs(os.path.join(repo, "app"))
    with open(os.path.join(repo, "app", "app.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": "ABC", "name": "Dyna  Expense\nNotes"}, fh)
    plain = os.path.join(root, "Customer", "app")
    os.makedirs(plain)
    wt = os.path.join(root, ".aldc-wt", "dyna-repo-req-wp1", "src")
    os.makedirs(wt)
    with open(os.path.join(os.path.dirname(wt), ".git"), "w", encoding="utf-8") as fh:
        fh.write(f"gitdir: {repo}/.git/worktrees/dyna-repo-req-wp1\n")
    checks += [
        ("project_name from app.json (cleaned)", project_name(repo) == "Dyna Expense Notes"),
        ("project_name from app.json in cwd", project_name(os.path.join(repo, "app")) == "Dyna Expense Notes"),
        ("project_name: worktree -> main repo", project_name(wt) == "dyna-repo"),
        ("project_name: generic dir -> parent", project_name(plain) == "Customer"),
        ("project_name never a path", "/" not in project_name(plain) and "\\" not in project_name(plain)),
        ("project_hash unchanged", project_hash(repo) != ""),
    ]
    import shutil

    shutil.rmtree(root, ignore_errors=True)
    ok = True
    checks += _self_test_segments() + _self_test_pending() + _self_test_sources()
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        ok = ok and bool(passed)
    return 0 if ok else 1


if __name__ == "__main__":
    import sys

    sys.exit(self_test() if "--self-test" in sys.argv else 0)
