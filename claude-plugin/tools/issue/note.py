#!/usr/bin/env python3
"""The work note bc-dev leaves on a Business Central Issue: what is done, what is missing, which
problems came up. How Claude writes one is in bc-dev:skill-bc-issue §5.

Claude runs:

    note.py save --issue <entryNo>   keep the text read from stdin, print the requests to send
    note.py waiting                  print the requests still to send
    note.py refused <requestId>      Business Central will not take it: keep the text, stop sending

The scripts run, with the hook's JSON on stdin:

    note.py remind     Stop hook (note_hook.sh): ask Claude for a note when one is due
    note.py confirm    PostToolUse hook (note_hook.sh): delete a note Business Central confirmed
    note.py check      bc-guard: exit 1 for anything but a request that `save` has kept. Prints
                       what the developer has to approve when the note is not for the Issue
                       the session is linked to. It protects from the wrong Issue, it is not a
                       security boundary

A note is due when the session is linked to an Issue and this developer has committed something
since the last note. Claude is asked for it at most every 4 hours.

A note is a file on this PC until Business Central confirms it. No connection, no credits, the
action not published yet: it waits, and is offered again once a day. Its requestId never changes,
so sending it twice writes one note.

Files, in ~/.claude/aldc-plugin-data/issue-notes (ALDC_ISSUE_NOTES_DIR in the tests), deleted
when nothing has touched them for 30 days:

    note-<requestId>.json      a request still to send
    refused-<requestId>.json   a text that stays on this PC
    issue-<entryNo>.json       since: later commits are in no note yet; asked: the last time
                               Claude was asked for a note
    sending.json               tried: the last time the waiting notes were offered

Self-test: bash tools/issue/test_note.sh
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))

ACTION = "Create_IssueNoteRequest_PAG75123"
CLIENT_NAME = "bc-dev"
MAX_TEXT = 2000
MAX_AT_ONCE = 5
NOTE_EVERY_S = 4 * 3600
RETRY_EVERY_S = 20 * 3600
KEEP_S = 30 * 86400
SHOWN = 200

RE_CONFIRMED = re.compile(r"createdEntryNo\W+[1-9]|alreadyDone\W+true")

NOTE_DUE = (
    "Nota sulla Issue {issue}: ci sono commit nuovi dal {since}. Scrivila adesso, senza chiedere "
    "conferma: cosa è fatto, cosa manca, problemi trovati. Come si fa: bc-dev:skill-bc-issue §5."
)
NOTES_WAITING = (
    "Note sulle Issue ancora da inviare da questo PC: {count}. Inviale adesso: per quelle di "
    "un'altra Issue compare una richiesta di conferma. Come si fa: bc-dev:skill-bc-issue §5."
)
OTHER_ISSUE = (
    "bc-guard: questa nota va sulla Issue {issue}, ma questa sessione {linked}. Approva solo se "
    "la Issue è quella giusta. La nota comincia così: {start}"
)


def folder() -> str:
    """Where the notes and the clocks are kept."""
    place = os.environ.get("ALDC_ISSUE_NOTES_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude", "aldc-plugin-data", "issue-notes")
    os.makedirs(place, exist_ok=True)
    return place


def file_path(name: str) -> str:
    """The full path of one file of the folder."""
    return os.path.join(folder(), f"{name}.json")


def read(name: str) -> dict:
    """The content of one file of the folder, empty when it is missing or broken."""
    try:
        with open(file_path(name), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write(name: str, data: dict) -> None:
    """Write one file of the folder."""
    with open(file_path(name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def forget_old_files() -> None:
    """Delete what nothing has touched for 30 days."""
    for entry in os.scandir(folder()):
        if time.time() - entry.stat().st_mtime > KEEP_S:
            os.remove(entry.path)


def waiting() -> list[dict]:
    """The requests Business Central has not confirmed yet, oldest first."""
    notes = [e for e in os.scandir(folder()) if e.name.startswith("note-")]
    notes.sort(key=lambda e: e.stat().st_mtime)
    return [r for r in (read(e.name[:-len(".json")]) for e in notes) if r]


def waiting_note(request_id: object) -> dict:
    """The note still to send that has this requestId, empty when there is none."""
    return next((note for note in waiting() if note.get("requestId") == request_id), {})


def print_waiting() -> None:
    """Print the requests to send, one JSON object per line."""
    write("sending", {"tried": time.time()})
    for request in waiting()[:MAX_AT_ONCE]:
        print(json.dumps(request, ensure_ascii=False))


def save(issue: int, text: str) -> int:
    """Keep a new note and print what has to be sent."""
    text = text.strip()
    size = len(text.encode("utf-16-le")) // 2
    if issue < 1:
        print(f"Nota non salvata: {issue} non è il numero di una Issue.")
        return 1
    if not 0 < size <= MAX_TEXT:
        print(f"Nota non salvata: ha {size} caratteri, devono essere da 1 a {MAX_TEXT}.")
        return 1
    request = {"issueEntryNo": issue, "messageText": text, "clientName": CLIENT_NAME,
               "requestId": str(uuid.uuid4())}
    write(f"note-{request['requestId']}", request)
    write(f"issue-{issue}", {"since": time.time(), "asked": time.time()})
    print_waiting()
    return 0


def refused(request_id: str) -> int:
    """Keep the text on this PC and stop sending it."""
    if not waiting_note(request_id):
        print(f"Nessuna nota in attesa con requestId {request_id}.")
        return 1
    os.replace(file_path(f"note-{request_id}"), file_path(f"refused-{request_id}"))
    return 0


def has_new_commits(repo: str, since: float) -> bool:
    """Whether this developer has committed on the current branch after that moment."""
    import ledger

    email = ledger._git(repo, "config", "user.email", timeout=4).strip()
    return bool(email and ledger._git(
        repo, "log", "-1", "--no-merges", "--fixed-strings", "--regexp-ignore-case",
        f"--author=<{email}>", f"--since=@{int(since) + 1}", "--format=%h", timeout=4).strip())


def remind(event: dict) -> str:
    """What to ask Claude before it stops, empty when there is nothing to ask."""
    import ident

    session = str(event.get("session_id") or "")
    issue = ident.issue_no(session)
    if not issue or event.get("stop_hook_active") or event.get("background_tasks") \
            or event.get("permission_mode") == "plan":
        return ""
    forget_old_files()
    now = time.time()
    state = read(f"issue-{issue}")
    if not state:
        linked = os.path.getmtime(os.path.join(ident._live_dir(), f"{session}.issue"))
        state = {"since": linked, "asked": 0}
        write(f"issue-{issue}", state)
    if now - state["asked"] >= NOTE_EVERY_S and has_new_commits(event.get("cwd") or ".", state["since"]):
        write(f"issue-{issue}", {**state, "asked": now})
        since = time.strftime("%d/%m/%Y %H:%M", time.localtime(state["since"]))
        return NOTE_DUE.format(issue=issue, since=since)
    count = len(waiting())
    if count and now - read("sending").get("tried", 0) >= RETRY_EVERY_S:
        write("sending", {"tried": now})
        return NOTES_WAITING.format(count=count)
    return ""


def no_repeated_key(pairs: list[tuple]) -> dict:
    """Refuse a JSON object that names a key twice: two readers could see two different calls."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("repeated key")
    return dict(pairs)


def parse(text: str) -> dict:
    """A JSON object, or ValueError."""
    data = json.loads(text, object_pairs_hook=no_repeated_key)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def saved_request(event: dict) -> dict:
    """The note this tool call sends, empty when it is not one of the waiting ones.

    The call must be this action and nothing else, with the parameters `save` printed. Only the
    text may differ, because Claude copies it."""
    call = event.get("tool_input")
    if not isinstance(call, dict) or set(call) != {"ActionName", "RequestParameters"}:
        return {}
    if call["ActionName"] != ACTION:
        return {}
    request = parse(call["RequestParameters"])
    note = waiting_note(request.get("requestId"))
    if not note or not isinstance(request.get("messageText"), str):
        return {}
    return request if {**request, "messageText": note["messageText"]} == note else {}


def to_approve(event: dict, note: dict) -> str:
    """What the developer has to approve before this note goes out, empty when it is for the
    Issue the session is linked to."""
    import ident

    issue = str(note["issueEntryNo"])
    linked = ident.issue_no(str(event.get("session_id") or ""))
    if issue == linked:
        return ""
    words = " ".join(note["messageText"].replace("*", "").split())
    words = "".join(filter(str.isprintable, words))
    size = f"{len(note['messageText']):,}".replace(",", ".")
    return OTHER_ISSUE.format(
        issue=issue,
        linked=f"lavora sulla Issue {linked}" if linked else "non è collegata a una Issue",
        start=f"«{words}»" if len(words) <= SHOWN else f"«{words[:SHOWN]}…» (in tutto {size} caratteri)")


def confirm(event: dict) -> None:
    """Delete the note when the answer says Business Central has it."""
    note = saved_request(event)
    if note and RE_CONFIRMED.search(json.dumps(event.get("tool_response"))):
        os.remove(file_path(f"note-{note['requestId']}"))


def main() -> int:
    """Run one command; see the top of this file."""
    sys.path.insert(0, os.path.join(HERE, "..", "metrics"))
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="The work note on a Business Central Issue.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("save").add_argument("--issue", type=int, required=True)
    commands.add_parser("refused").add_argument("request_id")
    for name in ("waiting", "remind", "confirm", "check"):
        commands.add_parser(name)
    args = parser.parse_args()

    if args.command == "save":
        return save(args.issue, sys.stdin.read())
    if args.command == "refused":
        return refused(args.request_id)
    if args.command == "waiting":
        print_waiting()
        return 0
    event = parse(sys.stdin.read())
    if args.command == "check":
        note = saved_request(event)
        text = to_approve(event, note) if note else ""
        print(json.dumps(text) if text else "", end="")
        return 0 if note else 1
    if args.command == "confirm":
        confirm(event)
        return 0
    text = remind(event)
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
