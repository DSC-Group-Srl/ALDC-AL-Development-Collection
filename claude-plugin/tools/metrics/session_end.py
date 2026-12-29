#!/usr/bin/env python3
"""SessionEnd: one AldcSession event with the whole session's efficiency — the main
transcript plus every subagent transcript beside it (<stem>/subagents/agent-*.jsonl).

This is the number that answers "how much did that feature cost": subagent records
(parse_subagent.py) show where the tokens went, this shows the total, including the
orchestrating conversation itself, which no SubagentStop ever sees.

Only runs its sums when the session touched an AL project (an app.json at or under cwd) —
a Blazor or NAV session is not ours to measure. Same privacy rule as usage.py: counts and
allowlisted identifiers only. Never fails the session.
"""

from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage  # noqa: E402


def aggregate(transcript: str) -> dict | None:
    main = usage.summarize(transcript) if transcript else None
    if not main:
        return None
    subs_dir = os.path.join(os.path.splitext(transcript)[0], "subagents")
    tok = Counter(main["tokens"])
    main_tok = dict(main["tokens"])
    by_agent: Counter = Counter()
    n_sub = 0
    for p in glob.glob(os.path.join(subs_dir, "agent-*.jsonl")):
        s = usage.summarize(p)
        if not s:
            continue
        n_sub += 1
        tok.update(s["tokens"])
        agent = "other"
        try:
            with open(p[:-len(".jsonl")] + ".meta.json", encoding="utf-8") as fh:
                agent = usage.allow_agent(str(json.load(fh).get("agentType", ""))) or "other"
        except (OSError, ValueError):
            pass
        by_agent[agent] += s["tokens"].get("total", 0)
    return {
        "tokens": dict(tok),
        "mainTokens": main_tok,
        "subagents": n_sub,
        "tokensByAgent": dict(by_agent),
        "wallSeconds": main.get("wallSeconds"),
        "humanTurns": main.get("humanTurns"),
        "asks": main.get("asks"),
        "spawns": main.get("spawns"),
        "model": main.get("model", ""),
    }


SCHEMA = 3  # 3: req/runId/attempt of the session's conductor run, `schema` dimension


LAST_RUN_KEEP_S = 14 * 86400


def _last_run_paths() -> list[str]:
    """emit.py writes last-run-<session>.json (last-run.json up to bc-dev 11.7) under
    CLAUDE_PLUGIN_DATA when it has it and under the fixed ~/.claude/aldc-plugin-data otherwise —
    and the conductor's Bash calls do not get the variable this hook does. Look in both."""
    fixed = os.path.join(os.path.expanduser("~"), ".claude", "aldc-plugin-data")
    dirs = dict.fromkeys([os.environ.get("CLAUDE_PLUGIN_DATA") or fixed, fixed])
    return [p for d in dirs for p in glob.glob(os.path.join(glob.escape(d), "metrics", "last-run*.json"))]


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _take_last_run(sid: str) -> dict:
    """The last conductor run that finished in session `sid`, {} when there is none; its files are
    removed. A run of another session is left for that session. An older file names its session by
    the first 8 characters in `props`; one that names none cannot be attributed and is removed, like
    any file older than LAST_RUN_KEEP_S (its session never ended here)."""
    best: dict = {}
    now = datetime.now().timestamp()
    for p in _last_run_paths():
        try:
            with open(p, encoding="utf-8") as fh:
                run = json.load(fh)
            age = now - os.path.getmtime(p)
        except OSError:
            continue
        except ValueError:
            run, age = {}, 0.0
        if not isinstance(run, dict) or not isinstance(run.get("props"), dict):
            _remove(p)
            continue
        owner = str(run.get("session") or run["props"].get("session") or "")
        if owner and sid and (owner == sid or (len(owner) == 8 and sid.startswith(owner))):
            if str(run.get("ts", "")) >= str(best.get("ts", "")):
                best = run
            _remove(p)
        elif not owner or age > LAST_RUN_KEEP_S:
            _remove(p)
    return best


def _join_run_key(payload: dict, props: dict, meas: dict) -> None:
    """req/runId/attempt of the conductor run this session worked on: the live snapshot first
    (finished or not), else its last finished run (_join_last_run). Tokens join to the task."""
    try:
        import emit
        import ident

        sid = str(payload.get("session_id", ""))
        snap = emit.load_live(sid) if ident.RE_SESSION.match(sid) else {}
        if snap.get("runId"):
            for k in ("req", "runId"):
                if snap.get(k) and emit.RE_TOKEN.match(str(snap[k])):
                    props[k] = str(snap[k])
            if isinstance(snap.get("attempt"), int):
                meas["attempt"] = float(snap["attempt"])
    except Exception:
        pass


def _join_last_run(payload: dict, props: dict, meas: dict) -> None:
    """If a conductor run finished in this session (emit.py AldcRun, save_last_run), attach its
    changed-line totals and the headline KPI: tokens per changed line."""
    try:
        run = _take_last_run(str(payload.get("session_id") or ""))
        if not run:
            return
        rp = run.get("props", {})
        if "runId" not in props and rp.get("runId"):
            props["runId"] = str(rp["runId"])
            if rp.get("req"):
                props["req"] = str(rp["req"])
            if "attempt" in run.get("measurements", {}):
                meas["attempt"] = float(run["measurements"]["attempt"])
        m = run.get("measurements", {})
        al = float(m.get("alAdded", 0)) + float(m.get("alRemoved", 0))
        for k in ("alAdded", "alRemoved", "wps", "waves", "fixLoops", "stops"):
            if k in m:
                meas[f"run{k[:1].upper()}{k[1:]}"] = float(m[k])
        if al and meas.get("tokensTotal"):
            meas["tokensPerAlLine"] = round(meas["tokensTotal"] / al, 1)
        if run.get("props", {}).get("tier"):
            props["tier"] = run["props"]["tier"]
    except (OSError, ValueError, TypeError):
        pass


def main() -> int:
    payload = usage.read_payload()
    if not payload:
        return 0
    if payload.get("transcript_path"):
        try:
            import ledger

            ledger.record_handoff(str(payload["transcript_path"]))
        except Exception:
            pass
    cwd = str(payload.get("cwd", ""))
    ph = usage.project_hash(cwd)
    if not ph:
        return 0
    try:
        agg = aggregate(str(payload.get("transcript_path", "")))
        if not agg:
            return 0
        props = {"projectHash": ph, "project": usage.project_name(cwd),
                 "session": str(payload.get("session_id", ""))[:8], "model": agg.pop("model")}
        import ident

        props.update(ident.props(str(payload.get("session_id", ""))))
        reason = str(payload.get("reason", ""))
        if reason.isidentifier() and len(reason) <= 30:
            props["reason"] = reason
        here = os.path.dirname(os.path.abspath(__file__))
        try:
            with open(os.path.join(here, "..", "..", ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
                props["pluginVersion"] = str(json.load(fh).get("version", ""))
        except (OSError, ValueError):
            pass
        meas = usage.flatten(agg)
        _join_run_key(payload, props, meas)
        _join_last_run(payload, props, meas)
        props["schema"] = str(SCHEMA)
        rec = {"schema": SCHEMA, "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "event": "AldcSession", "props": props, "measurements": meas}
        data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(
            os.path.expanduser("~"), ".claude", "aldc-plugin-data")
        out = os.path.join(data, "metrics", "aldc-metrics.jsonl")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        import appinsights

        appinsights.send_event("AldcSession", props, meas, ts=rec["ts"],
                               operation_id=props["session"])
    except Exception:
        pass
    return 0


def _self_test_stdin() -> list[tuple[str, bool]]:
    """The whole hook, driven with UTF-8 bytes on a cp1252 PC."""
    import shutil
    import tempfile

    home = tempfile.mkdtemp()
    try:
        cwd = usage.accented_project(home)
        tr = os.path.join(cwd, "sess.jsonl")
        with open(tr, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "requestId": "r", "timestamp": "2026-01-01T00:00:00Z",
                                 "message": {"model": "claude-opus-5-5",
                                             "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n")
        usage.run_script("session_end.py", [], {"session_id": "sess-utf8-0001", "cwd": cwd,
                                                "transcript_path": tr, "reason": "clear"}, home)
        try:
            with open(os.path.join(home, "plug", "metrics", "aldc-metrics.jsonl"), encoding="utf-8") as fh:
                rec = json.loads(fh.readline() or "{}")
        except OSError:
            rec = {}
    finally:
        shutil.rmtree(home, ignore_errors=True)
    return [("UTF-8 payload on a cp1252 PC: the session is recorded",
             rec.get("event") == "AldcSession" and rec["measurements"].get("tokensTotal") == 3.0)]


def _self_test_last_run() -> list[tuple[str, bool]]:
    """A conductor run joins the session it ran in, never the one that happens to end first."""
    import shutil
    import tempfile

    a, b, c = ("aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002",
               "cccccccc-0000-4000-8000-000000000003")
    keys = ("CLAUDE_PLUGIN_DATA", "HOME", "USERPROFILE", "ALDC_LIVE_DIR", "ALDC_METRICS_APPINSIGHTS_DISABLE",
            "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_REMOTE_SESSION_ID")
    backup = {k: os.environ.get(k) for k in keys}
    home = tempfile.mkdtemp()
    met = os.path.join(home, "plug", "metrics")

    def legacy(props: dict, days: float = 0) -> None:
        p = os.path.join(met, "last-run.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"ts": "2099-01-01T00:00:00Z", "measurements": {"alAdded": 7}, "props": props}, fh)
        if days:
            old = datetime.now().timestamp() - days * 86400
            os.utime(p, (old, old))

    def join(sid: str) -> tuple[dict, dict]:
        p, m = {}, {"tokensTotal": 100.0}
        _join_last_run({"session_id": sid, "transcript_path": tr}, p, m)
        return p, m

    def left() -> int:
        return len(glob.glob(os.path.join(met, "last-run*")))

    try:
        for k in keys:
            os.environ.pop(k, None)
        os.environ.update({"CLAUDE_PLUGIN_DATA": os.path.join(home, "plug"), "HOME": home, "USERPROFILE": home,
                           "ALDC_LIVE_DIR": os.path.join(home, "live"), "ALDC_METRICS_APPINSIGHTS_DISABLE": "1"})
        import emit

        tr = os.path.join(home, "t.jsonl")
        with open(tr, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "timestamp": "2026-01-01T00:00:00Z"}) + "\n")
        emit.main(["AldcRun", "req=R-01", "tier=LOW", "wps=2", "outcome=done", "--session", b])
        emit.main(["AldcRun", "req=R-02", "tier=HIGH", "wps=5", "outcome=done", "--session", c])
        other = join(a)
        kept = left()
        own_b, own_c = join(b), join(c)
        after, again = left(), join(b)
        legacy({"session": b[:8], "tier": "LOW"})
        old_other, old_kept = join(a), left()
        old_own, old_after = join(b), left()
        legacy({"tier": "LOW"})
        nobody, nobody_left = join(a), left()
        legacy({"session": c[:8]}, days=30)
        join(a)
        stale_left = left()
    finally:
        for k, v in backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(home, ignore_errors=True)
    none = ({}, {"tokensTotal": 100.0})
    return [
        ("last run: another session's end does not take it", other == none and kept == 2),
        ("last run: each session gets its own, two at the same time",
         own_b[0].get("tier") == "LOW" and own_b[1].get("runWps") == 2.0
         and own_c[0].get("tier") == "HIGH" and own_c[1].get("runWps") == 5.0),
        ("last run: used once", after == 0 and again == none),
        ("last run: an older version's file waits for its session", old_other == none and old_kept == 1
         and old_own[1].get("runAlAdded") == 7.0 and old_own[1].get("tokensPerAlLine") == 14.3 and old_after == 0),
        ("last run: a file that names no session is dropped, not guessed", nobody == none and nobody_left == 0),
        ("last run: a stale file is removed", stale_left == 0),
    ]


def self_test() -> int:
    import tempfile

    d = tempfile.mkdtemp()
    main_t = os.path.join(d, "sess.jsonl")
    line = {"type": "assistant", "requestId": "r", "timestamp": "2026-01-01T00:00:00Z",
            "message": {"model": "claude-opus-5-5", "usage": {"input_tokens": 1, "output_tokens": 2}}}
    with open(main_t, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")
    os.makedirs(os.path.join(d, "sess", "subagents"))
    sub = os.path.join(d, "sess", "subagents", "agent-x")
    with open(sub + ".jsonl", "w", encoding="utf-8") as fh:
        line["message"]["usage"] = {"input_tokens": 10, "output_tokens": 20}
        fh.write(json.dumps(line) + "\n")
    with open(sub + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump({"agentType": "bc-dev:al-implement-subagent"}, fh)
    a = aggregate(main_t)
    live_backup = os.environ.get("ALDC_LIVE_DIR")
    os.environ["ALDC_LIVE_DIR"] = os.path.join(d, "live")
    try:
        import emit

        sid = "20a903ef-52d2-48d7-b681-990ce2056020"
        emit.save_live(sid, {"req": "U-04", "runId": "0123456789", "attempt": 2, "outcome": "done"})
        kp, km = {}, {}
        _join_run_key({"session_id": sid}, kp, km)
        np_, nm = {}, {}
        _join_run_key({"session_id": "ffffffff-0000-0000-0000-000000000000"}, np_, nm)
    finally:
        if live_backup is None:
            os.environ.pop("ALDC_LIVE_DIR", None)
        else:
            os.environ["ALDC_LIVE_DIR"] = live_backup
    checks = [
        ("session keyed to its run (even once finished)",
         kp == {"req": "U-04", "runId": "0123456789"} and km == {"attempt": 2.0}),
        ("no snapshot -> no run key", np_ == {} and nm == {}),
        ("aggregated", a is not None),
        ("total includes subagents", a and a["tokens"]["total"] == 33),
        ("main tokens separate", a and a["mainTokens"]["total"] == 3),
        ("by agent", a and a["tokensByAgent"] == {"al-implement-subagent": 30}),
        ("no project -> no event", usage.project_hash(d) == ""),
    ]
    checks += _self_test_last_run() + _self_test_stdin()
    ok = True
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        ok = ok and bool(passed)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main())
